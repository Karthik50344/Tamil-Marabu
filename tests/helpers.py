"""Content-building helpers that drive the real admin API (so workflow rules are exercised)."""
import httpx

API = "/api/v1"
KURAL_1 = "அகர முதல எழுத்தெல்லாம் ஆதி\nபகவன் முதற்றே உலகு"  # test sample only


async def post(client: httpx.AsyncClient, path: str, headers: dict, json: dict | None = None, expect: int = 201):
    r = await client.post(f"{API}{path}", headers=headers, json=json or {})
    assert r.status_code == expect, f"{path}: {r.status_code} {r.text}"
    return r.json()["data"]


async def make_source(client, headers, permission="public_domain", title="Test Edition (fixture)"):
    return await post(client, "/admin/sources", headers, {"title": title, "publisher": "Fixture Press", "publication_year": 1950,
                                                         "permission_status": permission})


async def publish_chain(client, editor, reviewer, manager, entity: str, item_id: str):
    """editor submits -> reviewer approves -> manager publishes (satisfies the four-eyes rule)."""
    await post(client, f"/admin/content/{entity}/{item_id}/submit-review", editor, {"note": "ready"}, 200)
    await post(client, f"/admin/content/{entity}/{item_id}/approve", reviewer, {"notes": "ok"}, 200)
    return await post(client, f"/admin/content/{entity}/{item_id}/publish", manager, None, 200)


async def build_published_work(client, editor, reviewer, manager, *, slug="test-work", title_en="Test Work", with_text=True,
                               text=KURAL_1, number="1"):
    """Creates work -> unit -> source -> text version (+ English translation) and publishes everything."""
    cats = (await client.get(f"{API}/categories")).json()["data"]
    cat = next(c for c in cats if c["slug"] == "pathinenkilkanakku")
    work = await post(client, "/admin/literature", editor, {"slug": slug, "title_ta": "சோதனை நூல்", "title_en": title_en,
                      "category_ids": [cat["id"]], "work_type": "didactic_work"})
    src = await make_source(client, editor)
    await post(client, "/admin/citations", editor, {"source_edition_id": src["id"], "entity_type": "literary_work", "entity_id": work["id"],
                                                   "page_number": "1"})
    await publish_chain(client, editor, reviewer, manager, "literary_work", work["id"])
    unit = await post(client, "/admin/units", editor, {"work_id": work["id"], "unit_number": number, "sequence": 1, "unit_type": "couplet"})
    await publish_chain(client, editor, reviewer, manager, "literary_unit", unit["id"])
    out = {"work": work, "unit": unit, "source": src}
    if with_text:
        tv = await post(client, "/admin/text-versions", editor, {"unit_id": unit["id"], "original_text": text, "is_primary": True,
                                                                 "edition_name": "Fixture", "source_edition_id": src["id"]})
        await publish_chain(client, editor, reviewer, manager, "text_version", tv["id"])
        out["text_version"] = tv
    return out


async def add_translation(client, editor, reviewer, manager, unit_id, src_id, *, text="Fixture translation", translator="A. Translator",
                          permission="permission_granted", language="en", edition="Ed1"):
    t = await post(client, "/admin/translations", editor, {"unit_id": unit_id, "target_language": language, "text": text,
                   "translator_name": translator, "edition_name": edition, "source_edition_id": src_id, "permission_status": permission})
    await publish_chain(client, editor, reviewer, manager, "translation", t["id"])
    return t
