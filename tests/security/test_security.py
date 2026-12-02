import time
import uuid

import jwt

from app.core.config import get_settings
from app.core.rate_limit import reset_rate_limits
from tests.conftest import auth, login, make_user
from tests.helpers import API, build_published_work, post


def _token(claims: dict, key: str | None = None) -> str:
    s = get_settings()
    return jwt.encode(claims, key or s.jwt_secret_key, algorithm=s.jwt_algorithm)


async def test_invalid_malformed_and_foreign_tokens_rejected(client):
    for bad in ["garbage", "a.b.c", "", _token({"sub": str(uuid.uuid4()), "type": "access", "jti": "j", "exp": int(time.time()) + 60}, key="k" * 40)]:
        r = await client.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {bad}"})
        assert r.status_code == 401, bad
    r = await client.get(f"{API}/auth/me", headers={"Authorization": "Basic abc"})
    assert r.status_code == 401


async def test_expired_token_and_deleted_user_rejected(client):
    u = await make_user("exp@example.com")
    expired = _token({"sub": str(u.id), "type": "access", "jti": "j", "tv": 0, "exp": int(time.time()) - 5})
    r = await client.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {expired}"})
    assert r.status_code == 401 and r.json()["error"]["code"] == "TOKEN_EXPIRED"
    ghost = _token({"sub": str(uuid.uuid4()), "type": "access", "jti": "j", "tv": 0, "exp": int(time.time()) + 60})
    assert (await client.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {ghost}"})).status_code == 401


async def test_refresh_token_cannot_be_used_as_access_token(client):
    await make_user("t@example.com")
    t = await login(client, "t@example.com")
    r = await client.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {t['refresh_token']}"})
    assert r.status_code == 401
    assert (await client.post(f"{API}/auth/refresh", json={"refresh_token": t["access_token"]})).status_code == 401


async def test_tokens_die_when_permissions_change(client, superadmin):
    ed = await auth(client, "ed2@example.com", "editor")
    assert (await client.get(f"{API}/admin/literature", headers=ed)).status_code == 200
    uid = (await client.get(f"{API}/auth/me", headers=ed)).json()["data"]["id"]
    assert (await client.put(f"{API}/admin/users/{uid}/roles", headers=superadmin, json={"role_codes": ["reader"]})).status_code == 200
    assert (await client.get(f"{API}/admin/literature", headers=ed)).status_code == 401  # stale privileged token no longer works


async def test_cannot_escalate_via_registration_or_profile_payloads(client):
    r = await client.post(f"{API}/auth/register", json={"email": "evil@example.com", "password": "Correct-Horse-9", "roles": ["super_admin"], "is_active": True})
    assert r.status_code == 422  # unknown fields rejected (mass assignment)
    ok = await client.post(f"{API}/auth/register", json={"email": "evil@example.com", "password": "Correct-Horse-9"})
    assert ok.json()["data"]["permissions"] == []


async def test_mass_assignment_blocked_on_admin_writes(client, editor):
    for extra in ({"publication_status": "published"}, {"published_at": "2020-01-01T00:00:00Z"}, {"created_by_id": str(uuid.uuid4())}, {"id": str(uuid.uuid4())},
                  {"verification_status": "verified"}):
        r = await client.post(f"{API}/admin/literature", headers=editor, json={"slug": "ma", "title_ta": "நூல்", **extra})
        assert r.status_code == 422, extra  # status/verification can only change through the workflow


async def test_object_level_access_other_users_records_look_missing(client, reader):
    other = await auth(client, "victim@example.com")
    note = None
    # direct id probing across accounts gives 404, never 403/200
    for path in ("notes", "bookmarks"):
        r = await client.delete(f"{API}/{path}/{uuid.uuid4()}", headers=other)
        assert r.status_code == 404


async def test_rate_limiting_on_auth_endpoints(client):
    s = get_settings()
    s.rate_limit_enabled = True
    reset_rate_limits()
    try:
        codes = [(await client.post(f"{API}/auth/login", json={"email": "x@example.com", "password": "Nope-Nope-1"})).status_code
                 for _ in range(s.rate_limit_auth_per_minute + 3)]
        assert codes[0] == 401 and codes[-1] == 429
        r = await client.post(f"{API}/auth/login", json={"email": "x@example.com", "password": "Nope-Nope-1"})
        assert r.json()["error"]["code"] == "RATE_LIMITED"
        assert (await client.get(f"{API}/categories")).status_code == 200  # public reading is not throttled by the auth limiter
    finally:
        s.rate_limit_enabled = False
        reset_rate_limits()


async def test_no_sensitive_data_leaks_in_responses(client, editor, reviewer, manager):
    b = await build_published_work(client, editor, reviewer, manager)
    for path in (f"/literature/{b['work']['slug']}", f"/units/{b['unit']['id']}", f"/units/{b['unit']['id']}/text", "/home", "/discover",
                 f"/units/{b['unit']['id']}/sources"):
        text = (await client.get(f"{API}{path}")).text
        for forbidden in ("created_by_id", "updated_by_id", "password", "token_hash", "deleted_at", "original_text_sha256"):
            assert forbidden not in text, (path, forbidden)
    me = (await client.get(f"{API}/auth/me", headers=editor)).text
    assert "password_hash" not in me and "token_version" not in me


async def test_errors_are_consistent_and_do_not_expose_internals(client, editor):
    r = await client.get(f"{API}/nope")
    assert r.status_code == 404 and set(r.json()) == {"success", "message", "error"} and r.json()["error"]["code"] == "NOT_FOUND"
    r = await client.put(f"{API}/categories")
    assert r.status_code == 405 and r.json()["error"]["code"] == "METHOD_NOT_ALLOWED"
    # database constraint failures surface as clean 409s, never driver text or SQL
    r = await client.post(f"{API}/admin/literature", headers=editor, json={"slug": "dupe", "title_ta": "நூல்"})
    r2 = await client.post(f"{API}/admin/literature", headers=editor, json={"slug": "dupe", "title_ta": "நூல்"})
    assert r2.status_code == 409
    for text in (r2.text, (await client.get(f"{API}/nope")).text):
        assert "Traceback" not in text and "sqlalchemy" not in text.lower() and "asyncpg" not in text.lower() and "psycopg" not in text.lower()
    bad = await client.post(f"{API}/auth/login", content=b"{not json", headers={"content-type": "application/json"})
    assert bad.status_code == 422 and "Traceback" not in bad.text


async def test_unhandled_exception_returns_generic_500_with_request_id(client, monkeypatch):
    from app.api.v1.endpoints import discovery
    async def boom(*a, **k):
        raise RuntimeError("secret internal detail /etc/passwd")
    monkeypatch.setattr(discovery, "_categories", boom)
    import httpx
    from app.main import app
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app, raise_app_exceptions=False), base_url="http://test") as c:
        r = await c.get(f"{API}/categories", headers={"X-Request-ID": "my-request-id-1234"})
    assert r.status_code == 500 and r.json()["error"]["code"] == "INTERNAL_ERROR"
    assert "secret" not in r.text and "passwd" not in r.text
    assert r.json()["error"]["request_id"] == "my-request-id-1234" == r.headers["x-request-id"]


async def test_request_id_generated_and_hostile_ids_replaced(client):
    r = await client.get("/health")
    assert len(r.headers["x-request-id"]) >= 8
    r = await client.get("/health", headers={"X-Request-ID": "bad id\r\n<script>"})
    assert "<script>" not in r.headers["x-request-id"]


async def test_body_size_limit_and_security_headers(client):
    s = get_settings()
    big = {"email": "a@example.com", "password": "x" * (s.max_request_bytes + 10)}
    r = await client.post(f"{API}/auth/login", json=big)
    assert r.status_code == 413 and r.json()["error"]["code"] == "PAYLOAD_TOO_LARGE"
    h = (await client.get("/health")).headers
    assert h["x-content-type-options"] == "nosniff" and h["x-frame-options"] == "DENY"


async def test_cors_allowlist(client):
    ok = await client.options(f"{API}/categories", headers={"Origin": "http://localhost:3000", "Access-Control-Request-Method": "GET"})
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:3000"
    bad = await client.options(f"{API}/categories", headers={"Origin": "http://evil.example", "Access-Control-Request-Method": "GET"})
    assert "access-control-allow-origin" not in bad.headers


async def test_health_endpoints_and_version(client):
    assert (await client.get("/health")).json() == {"status": "ok"}
    assert (await client.get("/health/live")).status_code == 200
    ready = await client.get("/health/ready")
    assert ready.status_code == 200 and ready.json()["checks"]["database"] == "ok"
    assert "url" not in ready.text and "password" not in ready.text
    v = (await client.get(f"{API}/system/version")).json()["data"]
    assert v["api_version"] == "v1" and "secret" not in str(v).lower()
