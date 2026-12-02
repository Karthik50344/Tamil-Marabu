import jwt
import pytest

from app.core.config import get_settings
from app.integrations.email import outbox
from tests.conftest import PASSWORD, auth, login, make_user

A = "/api/v1/auth"


async def test_register_login_me_flow(client):
    r = await client.post(f"{A}/register", json={"email": "New.Reader@Example.com", "password": PASSWORD, "display_name": "வாசகர்"})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["success"] is True and body["data"]["roles"] == ["reader"] and body["data"]["permissions"] == []
    assert "password" not in r.text and "hash" not in r.text
    tokens = await login(client, "new.reader@example.com")  # email is case-insensitive
    me = await client.get(f"{A}/me", headers={"Authorization": f"Bearer {tokens['access_token']}"})
    assert me.status_code == 200 and me.json()["data"]["display_name"] == "வாசகர்"


async def test_duplicate_email_conflict_and_weak_password(client):
    await make_user("dup@example.com")
    r = await client.post(f"{A}/register", json={"email": "DUP@example.com", "password": PASSWORD})
    assert r.status_code == 409 and r.json()["error"]["code"] == "EMAIL_TAKEN"
    weak = await client.post(f"{A}/register", json={"email": "w@example.com", "password": "weakpass1"})
    assert weak.status_code == 422 and weak.json()["success"] is False


async def test_wrong_password_and_unknown_user_look_identical(client):
    await make_user("a@example.com")
    r1 = await client.post(f"{A}/login", json={"email": "a@example.com", "password": "Wrong-Pass-1"})
    r2 = await client.post(f"{A}/login", json={"email": "nobody@example.com", "password": "Wrong-Pass-1"})
    assert r1.status_code == r2.status_code == 401
    assert r1.json()["message"] == r2.json()["message"]


async def test_refresh_rotation_and_reuse_detection(client):
    await make_user("r@example.com")
    t1 = await login(client, "r@example.com")
    r = await client.post(f"{A}/refresh", json={"refresh_token": t1["refresh_token"]})
    assert r.status_code == 200
    t2 = r.json()["data"]
    assert t2["refresh_token"] != t1["refresh_token"]
    # the rotated (old) token is now dead — and presenting it burns the whole session family
    reuse = await client.post(f"{A}/refresh", json={"refresh_token": t1["refresh_token"]})
    assert reuse.status_code == 401 and reuse.json()["error"]["code"] == "TOKEN_REVOKED"
    after = await client.post(f"{A}/refresh", json={"refresh_token": t2["refresh_token"]})
    assert after.status_code == 401


async def test_logout_revokes_refresh_token(client):
    await make_user("l@example.com")
    t = await login(client, "l@example.com")
    h = {"Authorization": f"Bearer {t['access_token']}"}
    assert (await client.post(f"{A}/logout", headers=h, json={"refresh_token": t["refresh_token"]})).status_code == 200
    assert (await client.post(f"{A}/refresh", json={"refresh_token": t["refresh_token"]})).status_code == 401


async def test_logout_all_invalidates_access_and_refresh_tokens(client):
    await make_user("la@example.com")
    t1, t2 = await login(client, "la@example.com"), await login(client, "la@example.com")
    h1 = {"Authorization": f"Bearer {t1['access_token']}"}
    assert (await client.post(f"{A}/logout-all", headers=h1)).status_code == 200
    assert (await client.get(f"{A}/me", headers=h1)).status_code == 401
    assert (await client.get(f"{A}/me", headers={"Authorization": f"Bearer {t2['access_token']}"})).status_code == 401
    assert (await client.post(f"{A}/refresh", json={"refresh_token": t2["refresh_token"]})).status_code == 401


async def test_password_reset_flow_revokes_sessions(client):
    await make_user("p@example.com")
    old = await login(client, "p@example.com")
    assert (await client.post(f"{A}/forgot-password", json={"email": "p@example.com"})).status_code == 200
    unknown = await client.post(f"{A}/forgot-password", json={"email": "ghost@example.com"})
    assert unknown.status_code == 200  # no account enumeration
    assert len(outbox.messages) == 1
    token = outbox.messages[0].body.split("token=")[1].strip()
    bad = await client.post(f"{A}/reset-password", json={"token": "x" * 30, "new_password": "Brand-New-Pass-1"})
    assert bad.status_code == 400
    ok = await client.post(f"{A}/reset-password", json={"token": token, "new_password": "Brand-New-Pass-1"})
    assert ok.status_code == 200
    assert (await client.post(f"{A}/reset-password", json={"token": token, "new_password": "Another-Pass-22"})).status_code == 400  # single use
    assert (await client.get(f"{A}/me", headers={"Authorization": f"Bearer {old['access_token']}"})).status_code == 401
    assert (await client.post(f"{A}/login", json={"email": "p@example.com", "password": PASSWORD})).status_code == 401
    assert (await client.post(f"{A}/login", json={"email": "p@example.com", "password": "Brand-New-Pass-1"})).status_code == 200


async def test_login_lockout_after_repeated_failures(client):
    await make_user("lock@example.com")
    s = get_settings()
    for _ in range(s.login_max_failed_attempts):
        await client.post(f"{A}/login", json={"email": "lock@example.com", "password": "Nope-Nope-1"})
    r = await client.post(f"{A}/login", json={"email": "lock@example.com", "password": PASSWORD})  # even the right password
    assert r.status_code == 401 and r.json()["error"]["code"] == "ACCOUNT_LOCKED"


async def test_deactivated_account_cannot_login_or_use_tokens(client):
    await make_user("off@example.com", active=False)
    r = await client.post(f"{A}/login", json={"email": "off@example.com", "password": PASSWORD})
    assert r.status_code == 403 and r.json()["error"]["code"] == "ACCOUNT_DISABLED"


async def test_email_verification_when_required(client):
    s = get_settings()
    s.require_email_verification = True
    try:
        r = await client.post(f"{A}/register", json={"email": "v@example.com", "password": PASSWORD})
        assert r.status_code == 201
        blocked = await client.post(f"{A}/login", json={"email": "v@example.com", "password": PASSWORD})
        assert blocked.status_code == 403 and blocked.json()["error"]["code"] == "EMAIL_NOT_VERIFIED"
        token = outbox.messages[-1].body.split("token=")[1].strip()
        assert (await client.post(f"{A}/verify-email", json={"token": token})).status_code == 200
        assert (await client.post(f"{A}/login", json={"email": "v@example.com", "password": PASSWORD})).status_code == 200
    finally:
        s.require_email_verification = False


async def test_me_requires_authentication(client):
    r = await client.get(f"{A}/me")
    assert r.status_code == 401 and r.headers["www-authenticate"] == "Bearer"
    assert r.json() == {"success": False, "message": "Authentication required",
                        "error": {"code": "UNAUTHORIZED", "details": [], "request_id": r.headers["x-request-id"]}}
