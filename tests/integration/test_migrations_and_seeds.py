import os
import subprocess
import sys
import uuid
from pathlib import Path

import psycopg2
import pytest
from sqlalchemy import text

from tests.conftest import ROOT, TEST_URL, _sync_url


def _alembic(url: str, *args: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "ALEMBIC_DATABASE_URL": url}
    return subprocess.run([sys.executable, "-m", "alembic", *args], cwd=ROOT, env=env, capture_output=True, text=True)


@pytest.fixture
def scratch_db():
    name = f"tm_mig_{uuid.uuid4().hex[:8]}"
    admin = psycopg2.connect(_sync_url(TEST_URL))
    admin.autocommit = True
    admin.cursor().execute(f'CREATE DATABASE "{name}"')
    base = TEST_URL.rsplit("/", 1)[0]
    yield name, f"{base}/{name}"
    admin.cursor().execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
    admin.close()


def test_fresh_database_to_latest_and_models_match_migrations(scratch_db):
    _, url = scratch_db
    assert _alembic(url, "upgrade", "head").returncode == 0
    cur = _alembic(url, "current")
    assert "(head)" in cur.stdout + cur.stderr
    chk = _alembic(url, "check")  # autogenerate finds no drift between models and migration history
    assert chk.returncode == 0, chk.stdout + chk.stderr


def test_previous_schema_upgrades_preserving_data(scratch_db):
    name, url = scratch_db
    assert _alembic(url, "upgrade", "0001").returncode == 0
    conn = psycopg2.connect(_sync_url(url))
    conn.autocommit = True
    cur = conn.cursor()
    cur.execute("INSERT INTO languages (code,name,native_name,is_active) VALUES ('ta','Tamil','தமிழ்',true)")
    cur.execute("INSERT INTO users (id,email,email_normalized,password_hash,is_active,is_email_verified,failed_login_count,created_at,updated_at) "
                "VALUES (gen_random_uuid(),'Old@Example.com','old@example.com','h',true,true,0,now(),now())")
    cur.execute("INSERT INTO literary_works (id,slug,title_ta,work_type,original_language,structure_type,content_status,attribution_status,"
                "publication_status,verification_status,content_origin,created_at,updated_at,alternate_titles) "
                "VALUES (gen_random_uuid(),'old-work','பழைய நூல்','poem_collection','ta','hierarchical','complete','unknown','draft','needs_review','editorial',now(),now(),'{}')")
    assert _alembic(url, "upgrade", "head").returncode == 0
    cur.execute("SELECT token_version FROM users WHERE email_normalized='old@example.com'")
    assert cur.fetchone()[0] == 0  # new column backfilled by its server default
    cur.execute("SELECT title_ta, is_featured, featured_rank FROM literary_works WHERE slug='old-work'")
    assert cur.fetchone() == ("பழைய நூல்", False, 0)
    conn.close()


def test_downgrade_and_reupgrade_roundtrip(scratch_db):
    _, url = scratch_db
    assert _alembic(url, "upgrade", "head").returncode == 0
    assert _alembic(url, "downgrade", "-1").returncode == 0
    assert _alembic(url, "upgrade", "head").returncode == 0
    assert _alembic(url, "downgrade", "base").returncode == 0
    conn = psycopg2.connect(_sync_url(url))
    cur = conn.cursor()
    cur.execute("SELECT count(*) FROM information_schema.tables WHERE table_schema='public' AND table_name <> 'alembic_version'")
    assert cur.fetchone()[0] == 0
    conn.close()


def test_required_extensions_and_search_indexes_exist(scratch_db):
    _, url = scratch_db
    assert _alembic(url, "upgrade", "head").returncode == 0
    conn = psycopg2.connect(_sync_url(url))
    cur = conn.cursor()
    cur.execute("SELECT extname FROM pg_extension")
    assert "pg_trgm" in {r[0] for r in cur.fetchall()}
    cur.execute("SELECT indexname FROM pg_indexes WHERE tablename='search_documents'")
    idx = {r[0] for r in cur.fetchall()}
    assert {"ix_search_documents_tsv", "ix_search_documents_text_trgm", "ix_search_documents_title_trgm"} <= idx
    conn.close()


async def test_seed_is_idempotent_and_contains_no_fabricated_content(db):
    from seeds.seed import seed_reference, run
    first = await seed_reference(db)
    await db.commit()
    again = await seed_reference(db)
    assert all(v == 0 for v in again.values()), again
    counts = {t: (await db.execute(text(f"SELECT count(*) FROM {t}"))).scalar_one() for t in
              ("literature_categories", "literary_collections", "literary_works", "roles", "permissions", "languages", "text_versions",
               "translations", "authors", "content_citations", "source_editions", "literary_units")}
    assert counts["literature_categories"] == 8 and counts["literary_collections"] == 5 and counts["literary_works"] == 46
    assert counts["roles"] == 7 and counts["languages"] == 2
    assert counts["text_versions"] == counts["translations"] == counts["authors"] == counts["content_citations"] == 0 == counts["literary_units"]
    # nothing seeded is publicly visible as literature, and no dates are invented
    assert (await db.execute(text("SELECT count(*) FROM literary_works WHERE publication_status <> 'draft'"))).scalar_one() == 0
    assert (await db.execute(text("SELECT count(*) FROM literary_periods WHERE start_year IS NOT NULL OR end_year IS NOT NULL"))).scalar_one() == 0
    assert (await db.execute(text("SELECT content_status FROM literary_works WHERE slug='valayapathi'"))).scalar_one() == "fragmentary"
    names = {r[0] for r in (await db.execute(text("SELECT title_en FROM literary_works"))).all()}
    assert {"Thirukkural", "Silappathikaram", "Purananuru", "Pattinappalai", "Yasodhara Kaviyam"} <= names


async def test_development_seed_is_demo_only_and_never_publishable(db):
    from sqlalchemy.exc import IntegrityError
    from seeds.development.demo import seed_demo
    assert (await seed_demo(db))["works"] == 1
    await db.commit()
    assert (await seed_demo(db))["works"] == 0  # idempotent
    assert (await db.execute(text("SELECT count(*) FROM text_versions WHERE content_origin <> 'demo'"))).scalar_one() == 0
    with pytest.raises(IntegrityError):
        await db.execute(text("UPDATE literary_works SET publication_status='published' WHERE slug='demo-work'"))
    await db.rollback()


async def test_production_refuses_development_seed(monkeypatch):
    from app.core.config import get_settings
    from seeds import seed
    s = get_settings()
    monkeypatch.setattr(s, "app_env", "production")
    with pytest.raises(SystemExit):
        await seed.run(True)


async def test_create_admin_cli_rules(db, monkeypatch):
    from scripts.create_admin import run
    with pytest.raises(SystemExit, match="Password rejected"):
        await run("a@example.com", "weak", False, False)
    assert await run("root@example.com", "Correct-Horse-9", False, False) == "created"
    with pytest.raises(SystemExit, match="already exists"):
        await run("root@example.com", "Correct-Horse-9", False, False)
    with pytest.raises(SystemExit, match="super admin already exists"):
        await run("second@example.com", "Correct-Horse-9", False, False)
    assert await run("root@example.com", "Rotated-Pass-99", True, False) == "rotated"
    h = (await db.execute(text("SELECT password_hash FROM users WHERE email_normalized='root@example.com'"))).scalar_one()
    assert h.startswith("$argon2id$") and "Rotated" not in h
