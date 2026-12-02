import uuid
from datetime import datetime, timedelta, UTC

from tests.conftest import auth
from tests.helpers import API, build_published_work, post


async def test_personal_endpoints_require_authentication(client):
    for method, path in [("get", "/bookmarks"), ("post", "/bookmarks"), ("get", "/reading-history"), ("get", "/reading-progress"),
                         ("put", "/reading-progress"), ("get", "/notes"), ("post", "/notes"), ("delete", f"/notes/{uuid.uuid4()}"),
                         ("delete", f"/bookmarks/{uuid.uuid4()}")]:
        r = await getattr(client, method)(f"{API}{path}")
        assert r.status_code == 401, (method, path)


async def test_bookmarks_unique_scoped_and_only_for_published_content(client, editor, reviewer, manager, reader):
    b = await build_published_work(client, editor, reviewer, manager)
    body = {"unit_id": b["unit"]["id"], "label": "favourite"}
    r = await client.post(f"{API}/bookmarks", headers=reader, json=body)
    assert r.status_code == 201 and r.json()["data"]["work_id"] == b["work"]["id"]  # work derived from the unit
    dup = await client.post(f"{API}/bookmarks", headers=reader, json=body)
    assert dup.status_code == 409 and dup.json()["error"]["code"] == "DUPLICATE_BOOKMARK"
    w = await client.post(f"{API}/bookmarks", headers=reader, json={"work_id": b["work"]["id"]})
    assert w.status_code == 201
    assert (await client.post(f"{API}/bookmarks", headers=reader, json={"work_id": b["work"]["id"]})).status_code == 409
    assert (await client.post(f"{API}/bookmarks", headers=reader, json={})).status_code == 422
    assert (await client.post(f"{API}/bookmarks", headers=reader, json={"unit_id": str(uuid.uuid4())})).status_code == 404
    other = await auth(client, "other@example.com")
    assert (await client.get(f"{API}/bookmarks", headers=other)).json()["data"] == []  # isolation
    assert (await client.post(f"{API}/bookmarks", headers=other, json=body)).status_code == 201  # same target, different user: fine
    mine = (await client.get(f"{API}/bookmarks", headers=reader)).json()
    assert mine["meta"]["total"] == 2
    assert (await client.delete(f"{API}/bookmarks/{mine['data'][0]['id']}", headers=other)).status_code == 404  # not theirs
    assert (await client.delete(f"{API}/bookmarks/{mine['data'][0]['id']}", headers=reader)).status_code == 200


async def test_notes_are_private_and_owner_only(client, editor, reviewer, manager, reader):
    b = await build_published_work(client, editor, reviewer, manager)
    n = (await client.post(f"{API}/notes", headers=reader, json={"work_id": b["work"]["id"], "unit_id": b["unit"]["id"], "body": "என் குறிப்பு"})).json()["data"]
    other = await auth(client, "snoop@example.com")
    assert (await client.put(f"{API}/notes/{n['id']}", headers=other, json={"body": "hijack"})).status_code == 404
    assert (await client.delete(f"{API}/notes/{n['id']}", headers=other)).status_code == 404
    assert (await client.get(f"{API}/notes", headers=other)).json()["data"] == []
    upd = await client.put(f"{API}/notes/{n['id']}", headers=reader, json={"body": "திருத்தம்"})
    assert upd.json()["data"]["body"] == "திருத்தம்"
    assert (await client.post(f"{API}/notes", headers=reader, json={"work_id": b["work"]["id"], "body": ""})).status_code == 422
    assert (await client.post(f"{API}/notes", headers=reader, json={"work_id": b["work"]["id"], "body": "x" * 10001})).status_code == 422
    assert (await client.get(f"{API}/notes?unit_id={b['unit']['id']}", headers=reader)).json()["meta"]["total"] == 1
    assert (await client.delete(f"{API}/notes/{n['id']}", headers=reader)).status_code == 200


async def test_reading_progress_upsert_history_and_last_write_wins(client, editor, reviewer, manager, reader):
    b = await build_published_work(client, editor, reviewer, manager)
    now = datetime.now(UTC)
    body = {"work_id": b["work"]["id"], "last_unit_id": b["unit"]["id"], "progress_percent": "12.5", "client_updated_at": now.isoformat()}
    r1 = await client.put(f"{API}/reading-progress", headers=reader, json=body)
    assert r1.status_code == 200 and r1.json()["data"]["applied"] is True and float(r1.json()["data"]["progress_percent"]) == 12.5
    stale = await client.put(f"{API}/reading-progress", headers=reader, json={**body, "progress_percent": "1", "client_updated_at": (now - timedelta(hours=1)).isoformat()})
    assert stale.json()["data"]["applied"] is False and float(stale.json()["data"]["progress_percent"]) == 12.5
    newer = await client.put(f"{API}/reading-progress", headers=reader, json={**body, "progress_percent": "40", "completed": False,
                                                                           "client_updated_at": (now + timedelta(minutes=5)).isoformat()})
    assert float(newer.json()["data"]["progress_percent"]) == 40
    lst = (await client.get(f"{API}/reading-progress", headers=reader)).json()
    assert lst["meta"]["total"] == 1  # one row per (user, work)
    assert (await client.get(f"{API}/reading-history", headers=reader)).json()["meta"]["total"] == 1
    assert (await client.put(f"{API}/reading-progress", headers=reader, json={**body, "progress_percent": "101"})).status_code == 422
    assert (await client.put(f"{API}/reading-progress", headers=reader, json={"work_id": str(uuid.uuid4())})).status_code == 404
    other = await auth(client, "p2@example.com")
    assert (await client.get(f"{API}/reading-progress", headers=other)).json()["data"] == []


async def test_personal_items_carry_titles_and_slugs_for_opening(client, editor, reviewer, manager, reader):
    b = await build_published_work(client, editor, reviewer, manager)
    await client.post(f"{API}/bookmarks", headers=reader, json={"unit_id": b["unit"]["id"]})
    await client.post(f"{API}/bookmarks", headers=reader, json={"work_id": b["work"]["id"]})
    await client.post(f"{API}/notes", headers=reader, json={"work_id": b["work"]["id"], "unit_id": b["unit"]["id"], "body": "n"})
    await client.put(f"{API}/reading-progress", headers=reader, json={"work_id": b["work"]["id"], "last_unit_id": b["unit"]["id"], "progress_percent": "5"})
    bm = (await client.get(f"{API}/bookmarks", headers=reader)).json()["data"]
    assert {x["work_slug"] for x in bm} == {"test-work"} and any(x["unit_number"] == "1" for x in bm)
    assert (await client.get(f"{API}/notes", headers=reader)).json()["data"][0]["work_title_ta"] == "சோதனை நூல்"
    assert (await client.get(f"{API}/reading-progress", headers=reader)).json()["data"][0]["work_slug"] == "test-work"
    assert (await client.get(f"{API}/reading-history", headers=reader)).json()["data"][0]["unit_number"] == "1"
    # once the work is withdrawn, titles are no longer exposed (privacy of unpublished content)
    await post(client, f"/admin/content/literary_work/{b['work']['id']}/archive", manager, {}, 200)
    bm = (await client.get(f"{API}/bookmarks", headers=reader)).json()["data"]
    assert all(x["work_slug"] is None for x in bm)
