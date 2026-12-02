"""Cookie-based admin web session: HttpOnly refresh cookie + CSRF double-submit + Origin check."""
from tests.conftest import PASSWORD, make_user

S = "/api/v1/admin/auth/session"
ORIGIN = "http://localhost:3000"


async def _csrf(client) -> str:
    r = await client.get(f"{S}/csrf")
    assert r.status_code == 200
    assert "no-store" in r.headers["cache-control"]
    return r.json()["data"]["csrf_token"]


def _h(token: str, origin: str | None = ORIGIN) -> dict:
    h = {"X-CSRF-Token": token}
    if origin:
        h["Origin"] = origin
    return h


async def _login(client, email="adm@example.com", role="super_admin"):
    await make_user(email, role)
    t = await _csrf(client)
    return t, await client.post(f"{S}/login", json={"email": email, "password": PASSWORD}, headers=_h(t))


async def test_login_sets_httponly_scoped_cookie_and_never_returns_refresh_token_in_body(client):
    _, r = await _login(client)
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert "refresh_token" not in r.text and data["access_token"] and "super_admin" in data["user"]["roles"]
    cookie = next(c for c in r.headers.get_list("set-cookie") if c.startswith("tm_admin_refresh="))
    low = cookie.lower()
    assert "httponly" in low and "samesite=strict" in low and f"path={S}".lower() in low
    # access token from the body works against a protected admin endpoint
    ok = await client.get("/api/v1/admin/dashboard", headers={"Authorization": f"Bearer {data['access_token']}"})
    assert ok.status_code == 200


async def test_refresh_rotates_cookie_and_returns_new_access_token(client):
    t, r = await _login(client, "rot@example.com")
    old = client.cookies.get("tm_admin_refresh", path=S)
    rr = await client.post(f"{S}/refresh", headers=_h(t))
    assert rr.status_code == 200, rr.text
    assert rr.json()["data"]["access_token"] and "refresh_token" not in rr.text
    assert client.cookies.get("tm_admin_refresh", path=S) != old


async def test_csrf_and_origin_are_required(client):
    t, _ = await _login(client, "csrf@example.com")
    assert (await client.post(f"{S}/refresh")).status_code == 403                                   # no header, no origin
    assert (await client.post(f"{S}/refresh", headers={"Origin": ORIGIN})).status_code == 403       # no CSRF header
    bad = await client.post(f"{S}/refresh", headers=_h(t, "https://evil.example"))
    assert bad.status_code == 403 and bad.json()["error"]["code"] == "CSRF_FAILED"                  # foreign origin
    assert (await client.post(f"{S}/refresh", headers=_h("forged.value"))).status_code == 403       # mismatching token
    assert (await client.post(f"{S}/refresh", headers=_h(t, None))).status_code == 403              # origin missing


async def test_reader_cannot_open_admin_session(client):
    _, r = await _login(client, "reader@example.com", role="reader")
    assert r.status_code == 403 and r.json()["error"]["code"] == "ADMIN_ACCESS_REQUIRED"
    assert client.cookies.get("tm_admin_refresh", path=S) is None


async def test_wrong_password_is_401_and_sets_no_session(client):
    await make_user("bad@example.com", "super_admin")
    t = await _csrf(client)
    r = await client.post(f"{S}/login", json={"email": "bad@example.com", "password": "Wrong-Pass-1"}, headers=_h(t))
    assert r.status_code == 401 and "tm_admin_refresh" not in r.headers.get("set-cookie", "")


async def test_logout_revokes_session_without_valid_access_token_and_clears_cookie(client):
    t, _ = await _login(client, "out@example.com")
    stolen = client.cookies.get("tm_admin_refresh", path=S)
    lo = await client.post(f"{S}/logout", headers=_h(t))
    assert lo.status_code == 200
    assert any("tm_admin_refresh=" in c and ("max-age=0" in c.lower() or "expires=" in c.lower()) for c in lo.headers.get_list("set-cookie"))
    # replaying the old cookie value must fail: the family is revoked
    client.cookies.set("tm_admin_refresh", stolen, path=S)
    t2 = await _csrf(client)  # logout also clears the CSRF cookie, so a fresh token is needed
    after = await client.post(f"{S}/refresh", headers=_h(t2))
    assert after.status_code == 401


async def test_logout_is_idempotent_and_refresh_without_cookie_is_401(client):
    t = await _csrf(client)
    assert (await client.post(f"{S}/logout", headers=_h(t))).status_code == 200
    t2 = await _csrf(client)
    assert (await client.post(f"{S}/refresh", headers=_h(t2))).status_code == 401


async def test_cors_allows_credentials_and_csrf_header_for_allowed_origin_only(client):
    ok = await client.options(f"{S}/refresh", headers={"Origin": ORIGIN, "Access-Control-Request-Method": "POST",
                                                      "Access-Control-Request-Headers": "x-csrf-token,content-type"})
    assert ok.status_code == 200 and ok.headers["access-control-allow-credentials"] == "true"
    assert "x-csrf-token" in ok.headers["access-control-allow-headers"].lower()
    bad = await client.options(f"{S}/refresh", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"})
    assert "access-control-allow-origin" not in bad.headers
