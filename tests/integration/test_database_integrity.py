import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from tests.conftest import make_user
from tests.helpers import API, KURAL_1, build_published_work, post


async def test_original_text_immutable_trigger_but_other_columns_editable(client, editor, db):
    w = await post(client, "/admin/literature", editor, {"slug": "imm", "title_ta": "நூல்"})
    u = await post(client, "/admin/units", editor, {"work_id": w["id"], "unit_number": "1"})
    tv = await post(client, "/admin/text-versions", editor, {"unit_id": u["id"], "original_text": KURAL_1})
    await db.execute(text("UPDATE text_versions SET normalized_text='n', version_name='v' WHERE id=:i"), {"i": tv["id"]})
    await db.commit()
    with pytest.raises((IntegrityError, DBAPIError)) as e:
        await db.execute(text("UPDATE text_versions SET original_text='tampered' WHERE id=:i"), {"i": tv["id"]})
    assert "immutable" in str(e.value)
    await db.rollback()
    assert (await db.execute(text("SELECT original_text FROM text_versions WHERE id=:i"), {"i": tv["id"]})).scalar_one() == KURAL_1


async def test_audit_log_is_append_only_at_database_level(client, editor, db):
    await post(client, "/admin/literature", editor, {"slug": "aud", "title_ta": "நூல்"})
    n = (await db.execute(text("SELECT count(*) FROM audit_logs"))).scalar_one()
    assert n > 0
    for stmt in ("UPDATE audit_logs SET action='x'", "DELETE FROM audit_logs"):
        with pytest.raises((IntegrityError, DBAPIError)) as e:
            await db.execute(text(stmt))
        assert "append-only" in str(e.value)
        await db.rollback()
    assert (await db.execute(text("SELECT count(*) FROM audit_logs"))).scalar_one() == n


async def test_check_and_unique_constraints(client, editor, db):
    w = await post(client, "/admin/literature", editor, {"slug": "cons", "title_ta": "நூல்"})
    bad_sql = [
        "UPDATE literary_works SET publication_status='live' WHERE slug='cons'",
        "UPDATE literary_works SET content_status='whatever' WHERE slug='cons'",
        "INSERT INTO text_versions (id,unit_id,original_text,original_text_sha256,version_type,publication_status,verification_status,content_origin,version_number,is_primary,created_at,updated_at) "
        f"VALUES (gen_random_uuid(),'{uuid.uuid4()}','x','h','original_transcription','draft','needs_review','editorial',1,false,now(),now())",  # FK
    ]
    for stmt in bad_sql:
        with pytest.raises(IntegrityError):
            await db.execute(text(stmt))
        await db.rollback()
    u = await post(client, "/admin/units", editor, {"work_id": w["id"], "unit_number": "7"})
    with pytest.raises(IntegrityError):  # blank original text
        await db.execute(text("INSERT INTO text_versions (id,unit_id,original_text,original_text_sha256,version_type,publication_status,verification_status,content_origin,version_number,is_primary,created_at,updated_at) "
                              f"VALUES (gen_random_uuid(),'{u['id']}','   ','h','original_transcription','draft','needs_review','editorial',1,false,now(),now())"))
    await db.rollback()
    with pytest.raises(IntegrityError):  # unknown author only allowed for role unknown_author
        await db.execute(text(f"INSERT INTO work_authors (id,work_id,role,attribution_status) VALUES (gen_random_uuid(),'{w['id']}','poet','unknown')"))
    await db.rollback()


async def test_deleting_referenced_records_is_restricted_cleanly(client, editor, manager, reviewer):
    b = await build_published_work(client, editor, reviewer, manager)
    r = await client.delete(f"{API}/admin/sources/{b['source']['id']}", headers=editor)
    assert r.status_code == 200  # soft delete keeps provenance rows intact
    cat = (await client.get(f"{API}/categories")).json()["data"][0]
    in_use = next(c for c in (await client.get(f"{API}/categories")).json()["data"] if c["slug"] == "pathinenkilkanakku")
    r = await client.delete(f"{API}/admin/categories/{in_use['id']}", headers=manager)
    assert r.status_code == 409 and r.json()["error"]["code"] == "IN_USE"


async def test_transaction_rollback_leaves_no_partial_state(client, editor, db):
    from app.modules.literature.models import LiteraryWork
    from sqlalchemy import select, func
    db.add(LiteraryWork(slug="rb", title_ta="x"))
    await db.flush()
    await db.rollback()
    assert (await db.execute(select(func.count()).select_from(LiteraryWork).where(LiteraryWork.slug == "rb"))).scalar_one() == 0


async def test_relationships_cascade_correctly(client, editor, db):
    w = await post(client, "/admin/literature", editor, {"slug": "casc", "title_ta": "நூல்"})
    s = await post(client, "/admin/sections", editor, {"work_id": w["id"], "title_ta": "ப"})
    u = await post(client, "/admin/units", editor, {"work_id": w["id"], "section_id": s["id"], "unit_number": "1"})
    await post(client, "/admin/text-versions", editor, {"unit_id": u["id"], "original_text": "உரை"})
    await db.execute(text("DELETE FROM literary_works WHERE slug='casc'"))
    await db.commit()
    for t in ("literary_sections", "literary_units", "text_versions"):
        assert (await db.execute(text(f"SELECT count(*) FROM {t}"))).scalar_one() == 0
