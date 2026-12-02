"""Records real API responses (used as contract fixtures by the Flutter app's tests). Skipped unless DUMP_FIXTURES is set."""
import json
import os
from pathlib import Path

import pytest

from tests.helpers import API, add_translation, build_published_work, post, publish_chain
from tests.conftest import auth

pytestmark = pytest.mark.skipif(not os.environ.get("DUMP_FIXTURES"), reason="fixture dump only")
OUT = Path(os.environ.get("DUMP_FIXTURES", "/tmp/contract"))


def save(name: str, resp):
    OUT.mkdir(parents=True, exist_ok=True)
    assert resp.status_code in (200, 201), (name, resp.text)
    (OUT / f"{name}.json").write_text(json.dumps(resp.json(), ensure_ascii=False, indent=1), encoding="utf-8")
    return resp.json()["data"]


async def test_dump(client, editor, reviewer, manager, reader, superadmin):
    b = await build_published_work(client, editor, reviewer, manager, slug="kural-fixture", title_en="Fixture Work")
    uid, wid = b["unit"]["id"], b["work"]["id"]
    await add_translation(client, editor, reviewer, manager, uid, b["source"]["id"], text="Fixture translation", translator="A. Translator")
    ex = await post(client, "/admin/explanations", editor, {"unit_id": uid, "language": "ta", "level": "simple", "text": "எளிய விளக்கம் (fixture)", "author_name": "Editor", "source_edition_id": b["source"]["id"], "permission_status": "permission_granted"})
    await publish_chain(client, editor, reviewer, manager, "explanation", ex["id"])
    cm = await post(client, "/admin/commentaries", editor, {"unit_id": uid, "language": "ta", "title": "உரை", "text": "உரை உள்ளடக்கம் (fixture)", "commentator_name": "C", "source_edition_id": b["source"]["id"], "permission_status": "public_domain"})
    await publish_chain(client, editor, reviewer, manager, "commentary", cm["id"])
    g = await post(client, "/admin/glossary-entries", editor, {"word": "எழுத்து", "meaning_en": "letter", "meaning_ta_simple": "எழுத்து", "source_edition_id": b["source"]["id"]})
    await publish_chain(client, editor, reviewer, manager, "glossary_entry", g["id"])
    await post(client, "/admin/unit-glossary", editor, {"unit_id": uid, "glossary_entry_id": g["id"], "contextual_meaning_en": "script"})
    au = await post(client, "/admin/authors", editor, {"slug": "poet-fixture", "name_ta": "கவிஞர்", "name_en": "Poet", "biography_en": "Bio (fixture)"})
    await publish_chain(client, editor, reviewer, manager, "author", au["id"])
    await client.put(f"{API}/admin/literature/{wid}", headers=editor, json={"authors": [{"author_id": au["id"], "role": "poet", "attribution_status": "attributed"}, {"role": "unknown_author"}], "content_status": "partial"})
    await publish_chain(client, editor, reviewer, manager, "literary_work", wid)
    sec = await post(client, "/admin/sections", editor, {"work_id": wid, "title_ta": "இயல்", "title_en": "Chapter", "sequence": 1, "structure_type": "chapter"})
    await publish_chain(client, editor, reviewer, manager, "literary_section", sec["id"])
    u2 = await post(client, "/admin/units", editor, {"work_id": wid, "section_id": sec["id"], "unit_number": "2", "sequence": 1})
    await publish_chain(client, editor, reviewer, manager, "literary_unit", u2["id"])
    cols = (await client.get(f"{API}/collections")).json()["data"]
    await client.put(f"{API}/admin/collections/{cols[0]['id']}/works", headers=manager, json={"works": [{"work_id": wid, "sequence": 1}]})
    from datetime import datetime
    from zoneinfo import ZoneInfo
    today = datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat()
    dp = await post(client, "/admin/daily-poems", manager, {"unit_id": uid, "scheduled_date": today})
    await client.put(f"{API}/admin/daily-poems/{dp['id']}/status", headers=manager, json={"publication_status": "published"})
    await client.put(f"{API}/admin/literature/{wid}", headers=editor, json={"is_featured": True}) if False else None

    G = lambda p, **k: client.get(f"{API}{p}", **k)
    save("home", await G("/home?lang=en"))
    save("discover", await G("/discover"))
    save("categories", await G("/categories"))
    save("periods", await G("/periods"))
    save("genres", await G("/genres"))
    save("collections", await G("/collections"))
    save("collection_detail", await G(f"/collections/{cols[0]['slug']}"))
    save("works", await G("/literature?lang=en"))
    save("work_detail", await G("/literature/kural-fixture"))
    save("contents", await G("/literature/kural-fixture/contents"))
    save("section_contents", await G(f"/sections/{sec['id']}/contents"))
    save("section", await G(f"/sections/{sec['id']}"))
    save("unit_detail", await G(f"/units/{uid}"))
    save("unit_text", await G(f"/units/{uid}/text"))
    save("unit_translations", await G(f"/units/{uid}/translations"))
    save("unit_explanations", await G(f"/units/{uid}/explanations"))
    save("unit_commentaries", await G(f"/units/{uid}/commentaries"))
    save("unit_glossary", await G(f"/units/{uid}/glossary"))
    save("unit_sources", await G(f"/units/{uid}/sources"))
    save("authors", await G("/authors"))
    save("author_detail", await G("/authors/poet-fixture"))
    save("author_works", await G("/authors/poet-fixture/works"))
    save("search", await G("/search", params={"q": "முதல"}))
    save("search_advanced", await G("/search/advanced", params={"q": "fixture", "types": "work"}))
    save("suggestions", await G("/search/suggestions", params={"q": "kural"}))
    save("daily_poem", await G("/home/daily-poem"))
    # auth + personal
    await client.post(f"{API}/auth/register", json={"email": "fx@example.com", "password": "Correct-Horse-9", "display_name": "Fx"})
    save("login", await client.post(f"{API}/auth/login", json={"email": "fx@example.com", "password": "Correct-Horse-9"}))
    tok = (await client.post(f"{API}/auth/login", json={"email": "fx@example.com", "password": "Correct-Horse-9"})).json()["data"]["access_token"]
    h = {"Authorization": f"Bearer {tok}"}
    save("me", await client.get(f"{API}/auth/me", headers=h))
    await client.post(f"{API}/bookmarks", headers=h, json={"unit_id": uid, "label": "fav"})
    await client.post(f"{API}/notes", headers=h, json={"work_id": wid, "unit_id": uid, "body": "குறிப்பு"})
    await client.put(f"{API}/reading-progress", headers=h, json={"work_id": wid, "last_unit_id": uid, "progress_percent": "12.5"})
    save("bookmarks", await client.get(f"{API}/bookmarks", headers=h))
    save("notes", await client.get(f"{API}/notes", headers=h))
    save("progress", await client.get(f"{API}/reading-progress", headers=h))
    save("history", await client.get(f"{API}/reading-history", headers=h))
    r = await client.get(f"{API}/units/00000000-0000-0000-0000-000000000000")
    OUT.joinpath("error_404.json").write_text(json.dumps(r.json(), ensure_ascii=False, indent=1), encoding="utf-8")
    r = await client.post(f"{API}/auth/login", json={"email": "fx@example.com", "password": "bad-password-1"})
    OUT.joinpath("error_401.json").write_text(json.dumps(r.json(), ensure_ascii=False, indent=1), encoding="utf-8")
