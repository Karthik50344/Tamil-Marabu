import uuid

from tests.conftest import auth, make_user
from tests.helpers import API, KURAL_1, build_published_work, make_source, post


async def test_admin_endpoints_deny_by_default(client, reader, editor):
    paths = ["/admin/dashboard", "/admin/users", "/admin/roles", "/admin/audit-logs", "/admin/settings", "/admin/imports", "/admin/review/tasks"]
    for p in paths:
        assert (await client.get(f"{API}{p}")).status_code == 401, p
        assert (await client.get(f"{API}{p}", headers=reader)).status_code == 403, p  # readers have no admin permission
    assert (await client.get(f"{API}/admin/users", headers=editor)).status_code == 403  # editors can't list users
    assert (await client.get(f"{API}/admin/literature", headers=editor)).status_code == 200


async def test_category_management_requires_taxonomy_permission_and_validates(client, editor, manager):
    body = {"name_ta": "புதிய", "name_en": "New Category"}
    assert (await client.post(f"{API}/admin/categories", headers=editor, json=body)).status_code == 403
    r = await client.post(f"{API}/admin/categories", headers=manager, json=body)
    assert r.status_code == 201 and r.json()["data"]["slug"] == "new-category"
    dup = await client.post(f"{API}/admin/categories", headers=manager, json={**body, "slug": "new-category"})
    assert dup.status_code == 409  # auto-slug dedupe only applies when no slug is supplied
    again = await client.post(f"{API}/admin/categories", headers=manager, json=body)
    assert again.json()["data"]["slug"] == "new-category-2"
    cid = r.json()["data"]["id"]
    cyc = await client.put(f"{API}/admin/categories/{cid}", headers=manager, json={"parent_id": cid})
    assert cyc.status_code in (409, 422)  # self-parent rejected
    assert (await client.post(f"{API}/admin/categories", headers=manager, json={**body, "parent_id": str(uuid.uuid4())})).status_code == 422
    assert (await client.post(f"{API}/admin/categories", headers=manager, json={"name_ta": "", "name_en": "x"})).status_code == 422
    assert (await client.delete(f"{API}/admin/categories/{cid}", headers=manager)).status_code == 200


async def test_period_dates_validated_and_tamil_only_title_needs_explicit_slug(client, manager, editor):
    bad = await client.post(f"{API}/admin/periods", headers=manager, json={"name_ta": "ப", "name_en": "P", "start_year": 200, "end_year": 100})
    assert bad.status_code == 409  # CHECK start_year <= end_year surfaces as a clean conflict, not a 500
    r = await client.post(f"{API}/admin/literature", headers=editor, json={"title_ta": "தமிழ் மட்டும்"})
    assert r.status_code == 422 and "slug" in str(r.json()["error"]["details"])
    ok = await client.post(f"{API}/admin/literature", headers=editor, json={"title_ta": "தமிழ் மட்டும்", "slug": "tamil-only"})
    assert ok.status_code == 201


async def test_work_relations_authors_and_unknown_references(client, editor, manager):
    cat = (await client.get(f"{API}/categories")).json()["data"][0]
    author = await post(client, "/admin/authors", editor, {"slug": "poet-a", "name_ta": "கவிஞர்"})
    w = await post(client, "/admin/literature", editor, {"slug": "rel", "title_ta": "நூல்", "category_ids": [cat["id"]],
                    "authors": [{"author_id": author["id"], "role": "poet", "attribution_status": "attributed"},
                                {"role": "unknown_author"}]})
    assert w["category_ids"] == [cat["id"]] and {a["role"] for a in w["authors"]} == {"poet", "unknown_author"}
    assert (await client.post(f"{API}/admin/literature", headers=editor, json={"slug": "bad1", "title_ta": "x", "category_ids": [str(uuid.uuid4())]})).status_code == 422
    no_author = await client.post(f"{API}/admin/literature", headers=editor, json={"slug": "bad2", "title_ta": "x", "authors": [{"role": "poet"}]})
    assert no_author.status_code == 409  # CHECK: only unknown_author may omit author_id; clean conflict, not a 500
    upd = await client.put(f"{API}/admin/literature/{w['id']}", headers=editor, json={"category_ids": []})
    assert upd.json()["data"]["category_ids"] == []


async def test_structure_flexible_hierarchy_fragments_and_validation(client, editor):
    w = await post(client, "/admin/literature", editor, {"slug": "epic", "title_ta": "காப்பியம்", "work_type": "epic", "structure_type": "cantos"})
    book = await post(client, "/admin/sections", editor, {"work_id": w["id"], "title_ta": "காண்டம்", "structure_type": "book", "sequence": 1})
    canto = await post(client, "/admin/sections", editor, {"work_id": w["id"], "parent_id": book["id"], "title_ta": "காதை", "structure_type": "canto"})
    other = await post(client, "/admin/literature", editor, {"slug": "other", "title_ta": "வேறு"})
    foreign = await client.post(f"{API}/admin/sections", headers=editor, json={"work_id": other["id"], "parent_id": book["id"], "title_ta": "x"})
    assert foreign.status_code == 422  # parent from another work
    loop = await client.put(f"{API}/admin/sections/{book['id']}", headers=editor, json={"parent_id": canto["id"]})
    assert loop.status_code == 422  # cycle
    u = await post(client, "/admin/units", editor, {"work_id": w["id"], "section_id": canto["id"], "unit_number": "1", "unit_type": "canto_verse"})
    frag = await post(client, "/admin/units", editor, {"work_id": w["id"], "unit_type": "fragment", "content_status": "fragmentary", "verification_status": "fragmentary"})
    assert frag["section_id"] is None  # works without conventional structure are supported
    assert (await client.post(f"{API}/admin/units", headers=editor, json={"work_id": w["id"], "section_id": canto["id"], "unit_number": "1"})).status_code == 409
    assert (await client.put(f"{API}/admin/units/{u['id']}", headers=editor, json={"work_id": other["id"]})).status_code == 422


async def test_original_text_is_immutable_via_api_and_corrections_are_new_versions(client, editor):
    b = await _unit(client, editor)
    tv = await post(client, "/admin/text-versions", editor, {"unit_id": b["unit"]["id"], "original_text": KURAL_1})
    assert (await client.put(f"{API}/admin/text-versions/{tv['id']}", headers=editor, json={"original_text": "changed"})).status_code == 422
    assert (await client.get(f"{API}/admin/text-versions/{tv['id']}", headers=editor)).json()["data"]["original_text"] == KURAL_1
    v2 = await post(client, "/admin/text-versions", editor, {"unit_id": b["unit"]["id"], "original_text": KURAL_1 + " (திருத்தம்)", "version_number": 2,
                                                            "version_type": "corrected_edition", "supersedes_id": tv["id"]})
    assert v2["supersedes_id"] == tv["id"] and v2["original_text_sha256"] != tv["original_text_sha256"]
    # same unit/edition/type/version collides
    assert (await client.post(f"{API}/admin/text-versions", headers=editor, json={"unit_id": b["unit"]["id"], "original_text": "x"})).status_code == 409
    p1 = await post(client, "/admin/text-versions", editor, {"unit_id": b["unit"]["id"], "original_text": "ஒன்று", "version_number": 5, "is_primary": True})
    p2 = await post(client, "/admin/text-versions", editor, {"unit_id": b["unit"]["id"], "original_text": "இரண்டு", "version_number": 6, "is_primary": True})
    assert (await client.get(f"{API}/admin/text-versions/{p1['id']}", headers=editor)).json()["data"]["is_primary"] is False  # only one primary
    assert p2["is_primary"] is True


async def _unit(client, editor):
    w = await post(client, "/admin/literature", editor, {"slug": f"w-{uuid.uuid4().hex[:6]}", "title_ta": "நூல்"})
    u = await post(client, "/admin/units", editor, {"work_id": w["id"], "unit_number": "1"})
    return {"work": w, "unit": u}


async def test_admin_actions_are_audited_and_audit_log_is_read_only(client, editor, reviewer, manager, superadmin):
    b = await build_published_work(client, editor, reviewer, manager)
    logs = (await client.get(f"{API}/admin/audit-logs?page_size=100", headers=superadmin)).json()["data"]
    actions = {l["action"] for l in logs}
    assert {"literature.create", "content.submit_review", "content.approve", "content.publish", "text-versions.create"} <= actions
    pub = next(l for l in logs if l["action"] == "content.publish" and l["entity_id"] == b["work"]["id"])
    assert pub["actor_id"] and pub["request_id"] and pub["after"] == {"publication_status": "published"}
    assert (await client.get(f"{API}/admin/audit-logs", headers=editor)).status_code == 403
    for m in ("put", "patch", "delete"):
        r = await getattr(client, m)(f"{API}/admin/audit-logs/{logs[0]['id']}", headers=superadmin)
        assert r.status_code in (404, 405)  # no mutation endpoints exist
    filt = (await client.get(f"{API}/admin/audit-logs?entity_id={b['work']['id']}", headers=superadmin)).json()
    assert filt["meta"]["total"] >= 4
    assert "password" not in str(logs).lower()


async def test_dashboard_users_roles_and_settings(client, superadmin, manager, editor):
    d = (await client.get(f"{API}/admin/dashboard", headers=superadmin)).json()["data"]
    assert "works" in d and d["users"] >= 3 and "audit_entries_24h" in d
    assert "users" not in (await client.get(f"{API}/admin/dashboard", headers=editor)).json()["data"]  # least privilege
    roles = (await client.get(f"{API}/admin/roles", headers=superadmin)).json()["data"]
    assert {r["code"] for r in roles} == {"super_admin", "administrator", "content_manager", "editor", "reviewer", "contributor", "reader"}
    s = await client.put(f"{API}/admin/settings/review.enforce_four_eyes", headers=superadmin, json={"value": False})
    assert s.status_code == 200
    assert (await client.put(f"{API}/admin/settings/review.enforce_four_eyes", headers=superadmin, json={"value": "no"})).status_code == 422
    assert (await client.put(f"{API}/admin/settings/not.a.setting", headers=superadmin, json={"value": 1})).status_code == 422
    assert (await client.put(f"{API}/admin/settings/site.default_language", headers=manager, json={"value": "en"})).status_code == 403


async def test_user_management_and_role_assignment_rules(client, superadmin):
    admin_user = await make_user("administrator@example.com", "administrator")
    from tests.conftest import login
    t = await login(client, "administrator@example.com")
    admin = {"Authorization": f"Bearer {t['access_token']}"}
    created = await client.post(f"{API}/admin/users", headers=admin, json={"email": "contrib@example.com", "password": "Correct-Horse-9", "role_codes": ["contributor"]})
    assert created.status_code == 201 and created.json()["data"]["roles"] == ["contributor"]
    uid = created.json()["data"]["id"]
    # administrators cannot mint privileged accounts or alter privileged ones
    assert (await client.post(f"{API}/admin/users", headers=admin, json={"email": "x@example.com", "password": "Correct-Horse-9", "role_codes": ["super_admin"]})).status_code == 403
    assert (await client.put(f"{API}/admin/users/{uid}/roles", headers=admin, json={"role_codes": ["administrator"]})).status_code == 403
    assert (await client.put(f"{API}/admin/users/{uid}/roles", headers=admin, json={"role_codes": ["editor"]})).status_code == 200
    assert (await client.put(f"{API}/admin/users/{admin_user.id}/roles", headers=admin, json={"role_codes": ["super_admin"]})).status_code == 403  # self-escalation
    assert (await client.put(f"{API}/admin/users/{admin_user.id}/roles", headers=superadmin, json={"role_codes": ["administrator"]})).status_code == 200
    # role changes invalidate the holder's tokens: the admin must re-authenticate
    assert (await client.get(f"{API}/admin/contributors", headers=admin)).status_code == 401
    t = await login(client, "administrator@example.com")
    admin = {"Authorization": f"Bearer {t['access_token']}"}
    assert (await client.get(f"{API}/admin/contributors", headers=admin)).json()["meta"]["total"] >= 1
    # the sole super admin can't be demoted or deactivated
    me = (await client.get(f"{API}/auth/me", headers=superadmin)).json()["data"]
    assert (await client.put(f"{API}/admin/users/{me['id']}", headers=superadmin, json={"is_active": False})).status_code == 409
    assert (await client.put(f"{API}/admin/users/{uid}", headers=admin, json={"is_active": False})).status_code == 200
    r = await client.post(f"{API}/auth/login", json={"email": "contrib@example.com", "password": "Correct-Horse-9"})
    assert r.status_code == 403


async def test_role_permission_management_cannot_escalate(client, superadmin, manager):
    r = await client.post(f"{API}/admin/roles", headers=superadmin, json={"code": "translator", "name": "Translator", "permissions": ["translation.create"]})
    assert r.status_code == 201
    assert (await client.put(f"{API}/admin/roles/super_admin/permissions", headers=superadmin, json={"permissions": []})).status_code == 403
    assert (await client.put(f"{API}/admin/roles/translator/permissions", headers=manager, json={"permissions": ["user.manage"]})).status_code == 403  # lacks role.manage
    assert (await client.put(f"{API}/admin/roles/translator/permissions", headers=superadmin, json={"permissions": ["nope.nope"]})).status_code == 422
    assert (await client.delete(f"{API}/admin/roles/editor", headers=superadmin)).status_code == 403  # system role
    assert (await client.delete(f"{API}/admin/roles/translator", headers=superadmin)).status_code == 200


async def test_daily_poem_scheduling_and_public_retrieval(client, editor, reviewer, manager):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    b = await build_published_work(client, editor, reviewer, manager)
    today = datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat()
    assert (await client.get(f"{API}/home/daily-poem")).json()["data"] == {"available": False, "date": today}
    dp = await post(client, "/admin/daily-poems", manager, {"unit_id": b["unit"]["id"], "scheduled_date": today, "editorial_note_en": "Note",
                                                           "text_version_id": b["text_version"]["id"]})
    r = await client.put(f"{API}/admin/daily-poems/{dp['id']}/status", headers=manager, json={"publication_status": "published"})
    assert r.status_code == 200
    d = (await client.get(f"{API}/home/daily-poem")).json()["data"]
    assert d["available"] and d["text"]["original_text"] == KURAL_1 and d["work"]["slug"] == "test-work"
    dp2 = await post(client, "/admin/daily-poems", manager, {"unit_id": b["unit"]["id"], "scheduled_date": today})
    clash = await client.put(f"{API}/admin/daily-poems/{dp2['id']}/status", headers=manager, json={"publication_status": "published"})
    assert clash.status_code == 409 and clash.json()["error"]["code"] == "DAILY_POEM_DATE_TAKEN"
    home = (await client.get(f"{API}/home")).json()["data"]
    assert home["daily_poem"]["available"] and len(home["categories"]) == 8 and home["recently_added"][0]["slug"] == "test-work"
    # a poem whose work is unpublished cannot be (or remain) the daily poem
    await post(client, f"/admin/content/literary_work/{b['work']['id']}/archive", manager, {}, 200)
    assert (await client.get(f"{API}/home/daily-poem")).json()["data"]["available"] is False


async def test_discover_and_home_aggregate_endpoints(client, editor, reviewer, manager):
    await build_published_work(client, editor, reviewer, manager, with_text=False)
    disc = (await client.get(f"{API}/discover")).json()["data"]
    cat = next(c for c in disc["categories"] if c["slug"] == "pathinenkilkanakku")
    assert cat["work_count"] == 1 and {"periods", "genres", "collections"} <= disc.keys()
    assert any(c["slug"] == "ettuthogai" and c["work_count"] == 0 for c in disc["collections"])  # collections seeded, works hidden
    assert (await client.get(f"{API}/home/featured")).json()["data"] == []
    one = (await client.get(f"{API}/categories/five-great-epics")).json()["data"]
    assert one["name_en"] == "Five Great Epics" and (await client.get(f"{API}/categories/nope")).status_code == 404


async def test_cover_upload_validates_type_and_content(client, editor):
    w = await post(client, "/admin/literature", editor, {"slug": "cov", "title_ta": "நூல்"})
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 64
    ok = await client.post(f"{API}/admin/literature/{w['id']}/cover", headers=editor, files={"file": ("c.png", png, "image/png")})
    assert ok.status_code == 200 and ok.json()["data"]["cover_image"].startswith("covers/")
    bad = await client.post(f"{API}/admin/literature/{w['id']}/cover", headers=editor, files={"file": ("c.png", b"<script>alert(1)</script>", "image/png")})
    assert bad.status_code == 400  # content does not match the declared type
    svg = await client.post(f"{API}/admin/literature/{w['id']}/cover", headers=editor, files={"file": ("c.svg", b"<svg/>", "image/svg+xml")})
    assert svg.status_code == 400
