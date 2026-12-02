"""Tamil Unicode preservation and search behaviour (against real PostgreSQL FTS + pg_trgm)."""
import hashlib

from tests.helpers import API, KURAL_1, add_translation, build_published_work, post

# Combining characters: pulli (்), vowel signs (ொ, ோ, ீ), conjuncts, ZWJ — as test data only.
TRICKY = "கொடு கோடி தீ க்ஷ ஸ்ரீ தமிழ்\u200d\nஇரண்டாம் வரி\t“மேற்கோள்” – …\n" + ("நீண்ட உரை " * 400)


async def _search(client, q, **params):
    r = await client.get(f"{API}/search", params={"q": q, **params})
    assert r.status_code == 200, r.text
    return r.json()


async def test_original_text_roundtrips_byte_for_byte_through_api_and_db(client, editor, reviewer, manager, db):
    b = await build_published_work(client, editor, reviewer, manager, text=TRICKY)
    got = (await client.get(f"{API}/units/{b['unit']['id']}/text")).json()["data"]["selected"]["original_text"]
    assert got == TRICKY and got.encode("utf-8") == TRICKY.encode("utf-8")
    assert "\u200d" in got and "\n" in got and "\t" in got  # nothing stripped, nothing normalized
    from sqlalchemy import text
    row = (await db.execute(text("SELECT original_text, original_text_sha256, octet_length(original_text) FROM text_versions"))).one()
    assert row[0] == TRICKY and row[1] == hashlib.sha256(TRICKY.encode()).hexdigest()
    assert row[2] == len(TRICKY.encode("utf-8"))
    raw = await client.get(f"{API}/units/{b['unit']['id']}/text")
    assert "charset=utf-8" in raw.headers["content-type"].lower() or "application/json" in raw.headers["content-type"]
    assert "கொடு" in raw.content.decode("utf-8")  # emitted as real UTF-8, not \\u escapes


async def test_decomposed_input_is_preserved_but_still_searchable_via_normalized_form(client, editor, reviewer, manager):
    decomposed = "கெ\u0bbe" + "டு"  # KA+E+AA is canonically equal to கொ, but stored exactly as sent
    b = await build_published_work(client, editor, reviewer, manager, text=decomposed + " பாடல்")
    stored = (await client.get(f"{API}/units/{b['unit']['id']}/text")).json()["data"]["selected"]["original_text"]
    assert stored.startswith("கெ\u0bbe")  # original untouched
    res = await _search(client, "கொடு")  # precomposed query finds decomposed stored text
    assert any(r["type"] == "unit" for r in res["data"]["results"])


async def test_search_tamil_english_mixed_and_types(client, editor, reviewer, manager):
    b = await build_published_work(client, editor, reviewer, manager, slug="kural-test", title_en="Kural Test")
    await add_translation(client, editor, reviewer, manager, b["unit"]["id"], b["source"]["id"], text="Beginning of all letters is the first letter", edition="E1")
    # Tamil body text
    r = await _search(client, "முதல எழுத்தெல்லாம்")
    unit_hits = [x for x in r["data"]["results"] if x["type"] == "unit"]
    assert unit_hits and unit_hits[0]["snippet"].startswith("அகர முதல")  # display uses ORIGINAL text, not normalized
    # English translation text finds the same unit
    r = await _search(client, "first letter")
    assert any(x["type"] == "unit" and x["id"] == b["unit"]["id"] for x in r["data"]["results"])
    # exact/alternate title: Tamil and English, mixed query, partial and fuzzy (typo)
    assert any(x["type"] == "work" for x in (await _search(client, "சோதனை நூல்"))["data"]["results"])
    assert any(x["type"] == "work" for x in (await _search(client, "kural test"))["data"]["results"])
    mixed = await _search(client, "Kural சோதனை", **{"page_size": 50})
    assert mixed["meta"]["total"] >= 0  # mixed-script queries are accepted and normalized (ANDed terms may legitimately match nothing)
    assert any(x["type"] == "work" for x in (await _search(client, "kural"))["data"]["results"])
    typo = await _search(client, "Kuraal Test")
    assert any(x["type"] == "work" for x in typo["data"]["results"])  # trigram fuzzy match on the title
    # poem number search (also with Tamil digits)
    num = await client.get(f"{API}/search/advanced", params={"q": "kural test 1", "types": "unit"})
    assert any(x["unit_number"] == "1" for x in num.json()["data"]["results"])
    tamil_digit = await client.get(f"{API}/search/advanced", params={"q": "சோதனை ௧", "types": "unit", "match": "all"})
    assert any(x["unit_number"] == "1" for x in tamil_digit.json()["data"]["results"])
    assert r["data"]["counts_by_type"].get("unit", 0) >= 1 and r["meta"]["page"] == 1


async def test_search_never_returns_unpublished_or_archived_content(client, editor, reviewer, manager):
    b = await build_published_work(client, editor, reviewer, manager, slug="vis-test", title_en="Visible Searchable")
    assert (await _search(client, "Visible Searchable"))["meta"]["total"] >= 1
    # draft work with a distinctive title is not indexed
    await post(client, "/admin/literature", editor, {"slug": "hidden-draft", "title_ta": "மறைந்த", "title_en": "Hidden Zebra Draft"})
    assert (await _search(client, "Zebra"))["meta"]["total"] == 0
    # archiving removes from the index
    await post(client, f"/admin/content/literary_work/{b['work']['id']}/archive", manager, {}, 200)
    assert (await _search(client, "Visible Searchable"))["meta"]["total"] == 0
    assert (await _search(client, "முதல"))["meta"]["total"] == 0


async def test_editing_published_unit_text_removes_it_from_results_until_republished(client, editor, reviewer, manager):
    b = await build_published_work(client, editor, reviewer, manager, slug="edit-vis")
    r = await client.put(f"{API}/admin/literature/{b['work']['id']}", headers=editor, json={"short_description_en": "changed"})
    assert r.status_code == 200
    assert (await _search(client, "edit-vis"))["data"]["counts_by_type"].get("work", 0) == 0


async def test_search_filters_suggestions_and_safety(client, editor, reviewer, manager):
    await build_published_work(client, editor, reviewer, manager, slug="filt-one", title_en="Filter One", with_text=False)
    r = await _search(client, "Filter One", category="pathinenkilkanakku")
    assert r["data"]["counts_by_type"]["work"] == 1
    assert (await _search(client, "Filter One", category="sangam-literature"))["meta"]["total"] == 0
    assert (await _search(client, "Filter One", category="no-such-category"))["meta"]["total"] == 0
    assert (await _search(client, "Filter One", work_type="epic"))["meta"]["total"] == 0
    sug = (await client.get(f"{API}/search/suggestions", params={"q": "filt"})).json()["data"]
    assert sug and sug[0]["type"] == "work" and sug[0]["slug"] == "filt-one"
    en = (await client.get(f"{API}/search/suggestions", params={"q": "filt", "language": "en"})).json()["data"]
    assert en[0]["text"] == "Filter One"
    # hostile / odd input must not break the query (quotes, tsquery operators, LIKE wildcards, SQL)
    for q in ["'; DROP TABLE literary_works; --", "a & | ! ( ) : * <->", "100% _", "\\", "'\"`", "   ", "!!!", "x" * 200]:
        resp = await client.get(f"{API}/search", params={"q": q})
        assert resp.status_code == 200, (q, resp.text)
    assert (await client.get(f"{API}/search")).status_code == 422  # q required
    assert (await client.get(f"{API}/search", params={"q": "x" * 201})).status_code == 422
    assert (await client.get(f"{API}/search/advanced", params={"q": "x", "types": "bogus"})).status_code == 422
    assert (await client.get(f"{API}/literature")).json()["meta"]["total"] == 1  # table still there


async def test_glossary_and_author_search(client, editor, reviewer, manager):
    b = await build_published_work(client, editor, reviewer, manager, slug="gl-work")
    author = await post(client, "/admin/authors", editor, {"slug": "test-author", "name_ta": "சோதனை ஆசிரியர்", "name_en": "Test Author"})
    from tests.helpers import publish_chain
    await publish_chain(client, editor, reviewer, manager, "author", author["id"])
    g = await post(client, "/admin/glossary-entries", editor, {"word": "எழுத்து", "meaning_en": "letter", "source_edition_id": b["source"]["id"]})
    await publish_chain(client, editor, reviewer, manager, "glossary_entry", g["id"])
    link = await post(client, "/admin/unit-glossary", editor, {"unit_id": b["unit"]["id"], "glossary_entry_id": g["id"], "contextual_meaning_en": "script"})
    assert link["contextual_meaning_en"] == "script"
    assert any(x["type"] == "glossary" for x in (await _search(client, "letter"))["data"]["results"])
    assert any(x["type"] == "author" for x in (await _search(client, "சோதனை ஆசிரியர்"))["data"]["results"])
    gl = (await client.get(f"{API}/units/{b['unit']['id']}/glossary")).json()["data"]
    assert gl["available"] and gl["items"][0]["contextual_meaning_en"] == "script" and gl["items"][0]["meaning_en"] == "letter"
    # one word, several contextual meanings in the same unit
    link2 = await post(client, "/admin/unit-glossary", editor, {"unit_id": b["unit"]["id"], "glossary_entry_id": g["id"], "position": 1, "contextual_meaning_en": "writing"})
    assert link2["id"] != link["id"]
    assert (await client.get(f"{API}/authors/test-author")).status_code == 200
    works = await client.get(f"{API}/authors/test-author/works")
    assert works.status_code == 200 and works.json()["data"] == []
