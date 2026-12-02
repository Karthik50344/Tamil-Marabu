import copy

from tests.conftest import auth
from tests.helpers import API, KURAL_1, build_published_work, post

DOC = {
    "schema_version": "1.0",
    "source_editions": [{"key": "s1", "title": "Import Fixture Edition", "publication_year": 1900, "permission_status": "public_domain"}],
    "authors": [{"slug": "imp-author", "name_ta": "ஆசிரியர்", "name_en": "Imp Author"}],
    "works": [{
        "slug": "imported-work", "title_ta": "இறக்குமதி நூல்", "title_en": "Imported Work", "category_slugs": ["pathinenkilkanakku"],
        "authors": [{"author_slug": "imp-author", "role": "author", "attribution_status": "attributed"}],
        "sections": [{"key": "sec1", "sequence": 1, "title_ta": "பகுதி", "structure_type": "chapter"}],
        "units": [{"key": "u1", "section_key": "sec1", "sequence": 1, "unit_number": "1", "unit_type": "couplet",
                   "text_versions": [{"original_text": KURAL_1, "source_key": "s1", "is_primary": True, "edition_name": "Fixture"}],
                   "translations": [{"target_language": "en", "text": "fixture translation", "permission_status": "unknown"}],
                   "glossary": [{"word": "எழுத்து", "meaning_en": "letter", "contextual_meaning_en": "script"}]}],
    }],
}


async def _import(client, headers, doc, allow=False):
    r = await client.post(f"{API}/admin/imports", headers=headers, json={"document": doc, "filename": "f.json", "allow_updates": allow})
    assert r.status_code == 201, r.text
    return r.json()["data"]


async def test_import_validation_report_then_commit_creates_drafts_only(client, manager, superadmin):
    job = await _import(client, manager, DOC)
    rep = job["report"]
    assert job["status"] == "validated" and rep["valid"] and rep["summary"]["units"] == 1 and rep["summary"]["text_versions"] == 1
    assert any(w["code"] == "RIGHTS_UNCLEARED" for w in rep["warnings"])  # uncleared translation flagged
    assert (await client.get(f"{API}/literature/imported-work")).status_code == 404  # nothing written before approval
    # four-eyes: uploader may not approve their own import
    assert (await client.post(f"{API}/admin/imports/{job['id']}/commit", headers=manager)).status_code == 409
    c = await client.post(f"{API}/admin/imports/{job['id']}/commit", headers=superadmin)
    assert c.status_code == 200 and c.json()["data"]["report"]["committed"]["text_versions"] == 1
    assert (await client.post(f"{API}/admin/imports/{job['id']}/commit", headers=superadmin)).status_code == 409  # not repeatable
    w = (await client.get(f"{API}/admin/literature?q=imported", headers=manager)).json()["data"][0]
    assert w["publication_status"] == "draft" and w["verification_status"] == "needs_review" and w["content_origin"] == "imported"
    tv = (await client.get(f"{API}/admin/text-versions", headers=manager)).json()["data"][0]
    assert tv["original_text"] == KURAL_1 and tv["publication_status"] == "draft"  # Tamil preserved verbatim
    revs = (await client.get(f"{API}/admin/content/text_version/{tv['id']}/revisions", headers=superadmin)).json()["data"]
    assert revs[0]["change_summary"] == "Imported"
    hist = (await client.get(f"{API}/admin/imports", headers=manager)).json()["data"]
    assert hist[0]["status"] == "committed" and hist[0]["approved_by_id"]
    logs = (await client.get(f"{API}/admin/audit-logs?action=import.commit", headers=superadmin)).json()
    assert logs["meta"]["total"] == 1


async def test_import_rejects_bad_references_duplicates_and_schema(client, manager):
    bad = copy.deepcopy(DOC)
    bad["works"][0]["category_slugs"] = ["nope"]
    bad["works"][0]["units"][0]["section_key"] = "missing"
    bad["works"][0]["units"][0]["text_versions"][0]["source_key"] = "ghost"
    codes = {e["code"] for e in (await _import(client, manager, bad))["report"]["errors"]}
    assert {"UNKNOWN_CATEGORY", "UNKNOWN_SECTION", "UNKNOWN_SOURCE"} <= codes
    schema_bad = await _import(client, manager, {"schema_version": "9.9", "works": []})
    assert schema_bad["status"] == "invalid" and schema_bad["report"]["errors"][0]["code"] == "SCHEMA"
    typo = copy.deepcopy(DOC)
    typo["works"][0]["units"][0]["unit_typ"] = "verse"
    assert (await _import(client, manager, typo))["status"] == "invalid"  # unknown fields rejected
    dup = copy.deepcopy(DOC)
    dup["works"].append(copy.deepcopy(dup["works"][0]))
    assert any(e["code"] == "DUPLICATE_KEY" for e in (await _import(client, manager, dup))["report"]["errors"])
    invalid = await _import(client, manager, bad)
    r = await client.post(f"{API}/admin/imports/{invalid['id']}/commit", headers=manager)
    assert r.status_code == 409  # invalid imports cannot be committed


async def test_import_never_overwrites_existing_content(client, manager, superadmin, editor, reviewer):
    b = await build_published_work(client, manager, reviewer, superadmin, slug="existing", title_en="Existing")
    doc = {"schema_version": "1.0", "source_editions": [], "authors": [], "works": [{
        "slug": "existing", "title_ta": "மாற்று", "units": [{"key": "u", "unit_number": "1", "text_versions": [
            {"original_text": "வேறு உரை", "edition_name": "Fixture", "version_number": 1}]}]}]}
    assert (await _import(client, manager, doc))["status"] == "invalid"  # work exists, updates not allowed
    rep = (await _import(client, manager, doc, allow=True))["report"]
    assert [e["code"] for e in rep["errors"]] == ["WOULD_OVERWRITE_ORIGINAL"]
    # adding a genuinely new version of the same unit is fine and leaves the verified original untouched
    doc["works"][0]["units"][0]["text_versions"][0].update(version_number=2, version_type="corrected_edition")
    job = await _import(client, manager, doc, allow=True)
    assert job["status"] == "validated"
    assert (await client.post(f"{API}/admin/imports/{job['id']}/commit", headers=superadmin)).status_code == 200
    original = (await client.get(f"{API}/units/{b['unit']['id']}/text")).json()["data"]["selected"]["original_text"]
    assert original == KURAL_1
    work = (await client.get(f"{API}/literature/existing")).json()["data"]
    assert work["title_ta"] == "சோதனை நூல்"  # existing metadata untouched
    versions = (await client.get(f"{API}/admin/text-versions?unit_id={b['unit']['id']}", headers=manager)).json()["data"]
    assert len(versions) == 2


async def test_commit_is_transactional(client, manager, superadmin, monkeypatch):
    job = await _import(client, manager, DOC)
    from app.modules.content_io import service
    orig = service._revision
    calls = {"n": 0}
    def boom(*a, **k):
        calls["n"] += 1
        if calls["n"] == 3:
            raise RuntimeError("simulated failure mid-import")
        return orig(*a, **k)
    monkeypatch.setattr(service, "_revision", boom)
    import httpx
    from app.main import app
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app, raise_app_exceptions=False), base_url="http://test") as c:
        r = await c.post(f"{API}/admin/imports/{job['id']}/commit", headers=superadmin)
    assert r.status_code == 500
    assert (await client.get(f"{API}/admin/literature?q=imported-work", headers=manager)).json()["meta"]["total"] == 0  # nothing partially written
    assert (await client.get(f"{API}/admin/authors", headers=manager)).json()["meta"]["total"] == 0
    assert (await client.get(f"{API}/admin/imports/{job['id']}", headers=manager)).json()["data"]["status"] == "validated"


async def test_export_roundtrip_published_only_utf8_no_private_data(client, editor, reviewer, manager, reader):
    b = await build_published_work(client, editor, reviewer, manager, slug="exp-work")
    await post(client, "/admin/literature", editor, {"slug": "exp-draft", "title_ta": "வரைவு"})
    await client.post(f"{API}/bookmarks", headers=reader, json={"work_id": b["work"]["id"]})
    await client.post(f"{API}/notes", headers=reader, json={"work_id": b["work"]["id"], "body": "private-note-text"})
    r = await client.get(f"{API}/admin/export?work=exp-work&work=exp-draft", headers=manager)
    assert r.status_code == 200
    doc = r.json()["data"]
    assert doc["schema_version"] == "1.0" and [w["slug"] for w in doc["works"]] == ["exp-work"]  # draft excluded by default
    unit = doc["works"][0]["units"][0]
    assert unit["text_versions"][0]["original_text"] == KURAL_1 and unit["text_versions"][0]["source_key"]
    assert doc["source_editions"][0]["permission_status"] == "public_domain" and doc["works"][0]["id"] == b["work"]["id"]
    assert "private-note-text" not in r.text and "reader@example.com" not in r.text and "password" not in r.text.lower()
    assert "அகர முதல" in r.content.decode("utf-8")
    with_drafts = (await client.get(f"{API}/admin/export?work=exp-draft&include_unpublished=true", headers=manager)).json()["data"]
    assert [w["slug"] for w in with_drafts["works"]] == ["exp-draft"]
    assert (await client.get(f"{API}/admin/export?work=exp-work", headers=editor)).status_code == 403
    assert (await client.get(f"{API}/admin/export", headers=manager)).status_code == 404
    log = (await client.get(f"{API}/admin/audit-logs?action=export.content", headers=await auth(client, "adm@example.com", "administrator"))).json()
    assert log["meta"]["total"] >= 1
