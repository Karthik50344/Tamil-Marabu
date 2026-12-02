import uuid

from tests.helpers import API, KURAL_1, add_translation, build_published_work, make_source, post


async def test_seeded_reference_data_is_public_but_seeded_works_are_not(client):
    cats = (await client.get(f"{API}/categories")).json()
    assert cats["success"] and len(cats["data"]) == 8
    assert {c["slug"] for c in cats["data"]} >= {"sangam-literature", "five-great-epics"}
    lit = (await client.get(f"{API}/literature")).json()
    assert lit["data"] == [] and lit["meta"]["total"] == 0 and lit["meta"]["total_pages"] == 0  # seeded drafts are invisible
    assert (await client.get(f"{API}/literature/thirukkural")).status_code == 404
    periods = (await client.get(f"{API}/periods")).json()["data"]
    assert all(p["start_year"] is None and p["dating_certainty"] == "uncertain" for p in periods)  # no invented dates


async def test_draft_content_never_public_until_approved_and_published(client, editor, reviewer, manager):
    cat = (await client.get(f"{API}/categories")).json()["data"][0]
    work = await post(client, "/admin/literature", editor, {"slug": "wf-work", "title_ta": "நூல்", "title_en": "WF Work", "category_ids": [cat["id"]]})
    assert (await client.get(f"{API}/literature/wf-work")).status_code == 404
    # cannot publish a draft, nor approve something that was never submitted
    assert (await client.post(f"{API}/admin/content/literary_work/{work['id']}/publish", headers=manager)).status_code == 409
    assert (await client.post(f"{API}/admin/content/literary_work/{work['id']}/approve", headers=reviewer, json={})).status_code == 409
    await post(client, f"/admin/content/literary_work/{work['id']}/submit-review", editor, {}, 200)
    assert (await client.get(f"{API}/literature/wf-work")).status_code == 404  # under review: still hidden
    await post(client, f"/admin/content/literary_work/{work['id']}/approve", reviewer, {"notes": "good"}, 200)
    assert (await client.get(f"{API}/literature/wf-work")).status_code == 404  # approved but not published
    # a work with no source/citation is not an error for works, so publishing succeeds
    await post(client, f"/admin/content/literary_work/{work['id']}/publish", manager, None, 200)
    r = await client.get(f"{API}/literature/wf-work")
    assert r.status_code == 200 and r.json()["data"]["slug"] == "wf-work"
    listing = (await client.get(f"{API}/literature")).json()
    assert [w["slug"] for w in listing["data"]] == ["wf-work"]


async def test_four_eyes_creator_cannot_approve_own_work(client, superadmin):
    cat = (await client.get(f"{API}/categories")).json()["data"][0]
    w = await post(client, "/admin/literature", superadmin, {"slug": "own", "title_ta": "நூல்", "category_ids": [cat["id"]]})
    await post(client, f"/admin/content/literary_work/{w['id']}/submit-review", superadmin, {}, 200)
    r = await client.post(f"{API}/admin/content/literary_work/{w['id']}/approve", headers=superadmin, json={})
    assert r.status_code == 409 and r.json()["error"]["code"] == "FOUR_EYES_REQUIRED"


async def test_rejection_returns_to_draft_with_notes_and_history(client, editor, reviewer):
    w = await post(client, "/admin/literature", editor, {"slug": "rej", "title_ta": "நூல்"})
    await post(client, f"/admin/content/literary_work/{w['id']}/submit-review", editor, {}, 200)
    assert (await client.post(f"{API}/admin/content/literary_work/{w['id']}/reject", headers=reviewer, json={})).status_code == 422  # notes required
    rej = await post(client, f"/admin/content/literary_work/{w['id']}/reject", reviewer, {"notes": "needs a source"}, 200)
    assert rej["publication_status"] == "draft"
    tasks = (await client.get(f"{API}/admin/review/tasks?status=rejected", headers=reviewer)).json()["data"]
    assert tasks and tasks[0]["review_notes"] == "needs a source"
    revs = (await client.get(f"{API}/admin/content/literary_work/{w['id']}/revisions", headers=reviewer)).json()["data"]
    assert [r["change_summary"] for r in revs][0] == "Submitted for review" and revs[-1]["change_summary"] == "Created"


async def test_editing_published_content_returns_it_to_draft_and_hides_it(client, editor, reviewer, manager):
    built = await build_published_work(client, editor, reviewer, manager)
    assert (await client.get(f"{API}/literature/test-work")).status_code == 200
    r = await client.put(f"{API}/admin/literature/{built['work']['id']}", headers=editor, json={"title_en": "Edited Title"})
    assert r.status_code == 200 and r.json()["data"]["publication_status"] == "draft"
    assert (await client.get(f"{API}/literature/test-work")).status_code == 404
    revs = (await client.get(f"{API}/admin/content/literary_work/{built['work']['id']}/revisions", headers=reviewer)).json()["data"]
    edit = next(r for r in revs if r["change_summary"] == "Edited")
    assert edit["changes"]["title_en"] == {"old": "Test Work", "new": "Edited Title"}


async def test_archive_hides_content_and_restore_returns_draft(client, editor, reviewer, manager):
    b = await build_published_work(client, editor, reviewer, manager)
    await post(client, f"/admin/content/literary_work/{b['work']['id']}/archive", manager, {"note": "withdrawn"}, 200)
    assert (await client.get(f"{API}/literature/test-work")).status_code == 404
    assert (await client.get(f"{API}/units/{b['unit']['id']}")).status_code == 404  # children of a hidden work are hidden too
    assert (await client.delete(f"{API}/admin/literature/{b['work']['id']}", headers=manager)).status_code == 200  # archived -> deletable (soft)
    assert (await client.get(f"{API}/admin/literature?include_deleted=true", headers=manager)).json()["data"][0]["deleted_at"]


async def test_publication_blocked_without_provenance_or_rights(client, editor, reviewer, manager):
    b = await build_published_work(client, editor, reviewer, manager, with_text=False)
    # text version with no source/citation
    tv = await post(client, "/admin/text-versions", editor, {"unit_id": b["unit"]["id"], "original_text": KURAL_1})
    await post(client, f"/admin/content/text_version/{tv['id']}/submit-review", editor, {}, 200)
    await post(client, f"/admin/content/text_version/{tv['id']}/approve", reviewer, {}, 200)
    r = await client.post(f"{API}/admin/content/text_version/{tv['id']}/publish", headers=manager)
    assert r.status_code == 409 and r.json()["error"]["code"] == "PUBLICATION_BLOCKED"
    assert any("source" in d.lower() for d in r.json()["error"]["details"])
    # translation with unknown copyright permission
    src = b["source"]
    tr = await post(client, "/admin/translations", editor, {"unit_id": b["unit"]["id"], "target_language": "en", "text": "x",
                                                           "source_edition_id": src["id"]})
    await post(client, f"/admin/content/translation/{tr['id']}/submit-review", editor, {}, 200)
    await post(client, f"/admin/content/translation/{tr['id']}/approve", reviewer, {}, 200)
    r = await client.post(f"{API}/admin/content/translation/{tr['id']}/publish", headers=manager)
    assert r.status_code == 409 and any("permission" in d.lower() for d in r.json()["error"]["details"])
    # a source whose permission is not granted blocks everything that cites it
    bad_src = await make_source(client, editor, permission="not_granted", title="Restricted edition")
    tv2 = await post(client, "/admin/text-versions", editor, {"unit_id": b["unit"]["id"], "original_text": "வேறு உரை", "version_number": 2,
                                                             "source_edition_id": bad_src["id"], "edition_name": "R"})
    await post(client, f"/admin/content/text_version/{tv2['id']}/submit-review", editor, {}, 200)
    await post(client, f"/admin/content/text_version/{tv2['id']}/approve", reviewer, {}, 200)
    assert (await client.post(f"{API}/admin/content/text_version/{tv2['id']}/publish", headers=manager)).status_code == 409


async def test_demo_content_cannot_be_approved_or_published(client, editor, reviewer, manager, db):
    from sqlalchemy import text
    from sqlalchemy.exc import IntegrityError
    import pytest
    w = await post(client, "/admin/literature", editor, {"slug": "demo-x", "title_ta": "டெமோ", "content_origin": "demo"})
    await post(client, f"/admin/content/literary_work/{w['id']}/submit-review", editor, {}, 200)
    r = await client.post(f"{API}/admin/content/literary_work/{w['id']}/approve", headers=reviewer, json={})
    assert r.status_code == 409 and r.json()["error"]["code"] == "PUBLICATION_BLOCKED"
    # even a direct database write cannot publish it (CHECK constraint)
    with pytest.raises(IntegrityError):
        await db.execute(text("UPDATE literary_works SET publication_status='published' WHERE slug='demo-x'"))
    await db.rollback()
    assert (await client.get(f"{API}/literature/demo-x")).status_code == 404


async def test_reading_api_separates_original_normalized_translations_with_explicit_availability(client, editor, reviewer, manager):
    b = await build_published_work(client, editor, reviewer, manager)
    uid = b["unit"]["id"]
    unit = (await client.get(f"{API}/units/{uid}")).json()["data"]
    assert unit["availability"]["has_original_text"] and unit["availability"]["translation_languages"] == []
    assert unit["breadcrumbs"][0]["slug"] == "test-work"
    # normalized text added as an editorial field next to the untouched original
    await client.put(f"{API}/admin/text-versions/{b['text_version']['id']}", headers=editor, json={"normalized_text": "அகர முதல எழுத்து (normalized)"})
    await post(client, f"/admin/content/text_version/{b['text_version']['id']}/submit-review", editor, {}, 200)
    await post(client, f"/admin/content/text_version/{b['text_version']['id']}/approve", reviewer, {}, 200)
    await post(client, f"/admin/content/text_version/{b['text_version']['id']}/publish", manager, None, 200)
    t = (await client.get(f"{API}/units/{uid}/text")).json()["data"]
    assert t["available"] and t["selected"]["original_text"] == KURAL_1 and t["selected"]["normalized_text"].endswith("(normalized)")
    # explicit request for an unavailable edition is a 404, never a silent substitution
    assert (await client.get(f"{API}/units/{uid}/text?version={uuid.uuid4()}")).status_code == 404
    # no translation yet => explicit availability, not a fallback
    tr = (await client.get(f"{API}/units/{uid}/translations?language=en")).json()["data"]
    assert tr["available"] is False and tr["items"] == []
    await add_translation(client, editor, reviewer, manager, uid, b["source"]["id"], text="First translation", translator="T1", edition="E1")
    await add_translation(client, editor, reviewer, manager, uid, b["source"]["id"], text="Second translation", translator="T2", edition="E2")
    tr = (await client.get(f"{API}/units/{uid}/translations?language=en")).json()["data"]
    assert tr["available"] and {i["text"] for i in tr["items"]} == {"First translation", "Second translation"}  # multiple coexist
    assert (await client.get(f"{API}/units/{uid}/explanations")).json()["data"]["available"] is False
    src = (await client.get(f"{API}/units/{uid}/sources")).json()["data"]
    assert src["available"] and src["items"][0]["source"]["title"].startswith("Test Edition")


async def test_unpublished_text_version_not_served_even_if_unit_is_published(client, editor, reviewer, manager):
    b = await build_published_work(client, editor, reviewer, manager, with_text=False)
    await post(client, "/admin/text-versions", editor, {"unit_id": b["unit"]["id"], "original_text": "draft only", "source_edition_id": b["source"]["id"]})
    t = (await client.get(f"{API}/units/{b['unit']['id']}/text")).json()
    assert t["data"]["available"] is False and t["data"]["selected"] is None


async def test_literature_listing_filters_sorting_pagination_and_validation(client, editor, reviewer, manager):
    for i, (slug, en) in enumerate([("alpha", "Alpha"), ("beta", "Beta"), ("gamma", "Gamma")]):
        await build_published_work(client, editor, reviewer, manager, slug=slug, title_en=en, with_text=False)
    r = await client.get(f"{API}/literature?page_size=2&sort=title")
    d = r.json()
    assert [w["slug"] for w in d["data"]] == ["alpha", "beta"] and d["meta"] == {"page": 1, "page_size": 2, "total": 3, "total_pages": 2}
    assert [w["slug"] for w in (await client.get(f"{API}/literature?page=2&page_size=2&sort=title")).json()["data"]] == ["gamma"]
    assert (await client.get(f"{API}/literature?category=pathinenkilkanakku")).json()["meta"]["total"] == 3
    assert (await client.get(f"{API}/literature?category=sangam-literature")).json()["meta"]["total"] == 0
    assert (await client.get(f"{API}/literature?page_size=1000")).status_code == 422
    assert (await client.get(f"{API}/literature?sort=bogus")).status_code == 422
    en = (await client.get(f"{API}/literature?lang=en&sort=title")).json()["data"][0]
    assert en["title"] == "Alpha" and en["title_language"] == "en" and en["title_ta"] == "சோதனை நூல்"
    ta_only = await post(client, "/admin/literature", editor, {"slug": "tamil-only", "title_ta": "தமிழ் மட்டும்"})
    await post(client, f"/admin/content/literary_work/{ta_only['id']}/submit-review", editor, {}, 200)
    await post(client, f"/admin/content/literary_work/{ta_only['id']}/approve", reviewer, {}, 200)
    await post(client, f"/admin/content/literary_work/{ta_only['id']}/publish", manager, None, 200)
    row = (await client.get(f"{API}/literature?lang=en&sort=newest")).json()["data"][0]
    assert row["title"] == "தமிழ் மட்டும்" and row["title_language"] == "ta"  # reports the fallback instead of hiding it


async def test_fragmentary_and_disputed_works_are_represented_accurately(client, editor, reviewer, manager):
    w = await post(client, "/admin/literature", editor, {"slug": "frag", "title_ta": "துண்டு", "content_status": "fragmentary",
                   "attribution_status": "disputed", "verification_status": "fragmentary",
                   "authors": [{"role": "unknown_author", "attribution_status": "unknown"}]})
    await post(client, f"/admin/content/literary_work/{w['id']}/submit-review", editor, {}, 200)
    await post(client, f"/admin/content/literary_work/{w['id']}/approve", reviewer, {}, 200)
    await post(client, f"/admin/content/literary_work/{w['id']}/publish", manager, None, 200)
    d = (await client.get(f"{API}/literature/frag")).json()["data"]
    assert d["content_status"] == "fragmentary" and d["attribution_status"] == "disputed" and d["verification_status"] == "fragmentary"
    assert d["authors"][0]["role"] == "unknown_author" and d["authors"][0]["author_id"] is None
    assert (await client.get(f"{API}/literature?content_status=fragmentary")).json()["meta"]["total"] == 1
    assert (await client.get(f"{API}/literature?content_status=complete")).json()["meta"]["total"] == 0


async def test_unit_not_found_and_validation(client):
    assert (await client.get(f"{API}/units/{uuid.uuid4()}")).status_code == 404
    r = await client.get(f"{API}/units/not-a-uuid")
    assert r.status_code == 422 and r.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_public_collections_list_only_published_works(client, editor, reviewer, manager, db):
    from sqlalchemy import text
    first = (await client.get(f"{API}/collections")).json()["data"]
    ett = next(c for c in first if c["slug"] == "ettuthogai")
    assert ett["work_count"] == 0 and ett["works_preview"] == []  # seeded works are drafts: names only, nothing leaks
    assert len(first) == 5
    b = await build_published_work(client, editor, reviewer, manager, slug="in-coll", title_en="In Collection", with_text=False)
    col_id = ett["id"]
    r = await client.put(f"{API}/admin/collections/{col_id}/works", headers=manager, json={"works": [{"work_id": b["work"]["id"], "sequence": 1}]})
    assert r.status_code == 200
    detail = (await client.get(f"{API}/collections/ettuthogai?lang=en")).json()["data"]
    assert detail["work_count"] == 1 and detail["works"][0]["slug"] == "in-coll" and detail["works"][0]["title"] == "In Collection"
    assert (await client.get(f"{API}/collections/nope")).status_code == 404
    await db.execute(text("UPDATE literary_collections SET publication_status='draft' WHERE slug='ettuthogai'"))
    await db.commit()
    assert (await client.get(f"{API}/collections/ettuthogai")).status_code == 404


async def test_availability_has_sources_matches_sources_endpoint(client, editor, reviewer, manager):
    b = await build_published_work(client, editor, reviewer, manager, slug="src-flag")
    unit = (await client.get(f"{API}/units/{b['unit']['id']}")).json()["data"]
    srcs = (await client.get(f"{API}/units/{b['unit']['id']}/sources")).json()["data"]
    assert srcs["available"] is True and unit["availability"]["has_sources"] is True  # consistent
    work = (await client.get(f"{API}/literature/src-flag")).json()["data"]
    assert work["availability"]["has_sources"] is True
    bare = await build_published_work(client, editor, reviewer, manager, slug="no-text", with_text=False)
    # the bare work still has a work-level citation; a unit without any source or content reports none
    u = (await client.get(f"{API}/units/{bare['unit']['id']}")).json()["data"]
    assert u["availability"]["has_sources"] is False and (await client.get(f"{API}/units/{bare['unit']['id']}/sources")).json()["data"]["available"] is False
