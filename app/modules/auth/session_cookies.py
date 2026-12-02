"""Cookie-based refresh sessions for the browser admin panel.

Threat model
* The refresh token lives only in an HttpOnly cookie, so page JavaScript (XSS) can never read it.
  The short-lived access token is returned in the JSON body and kept in memory by the client.
* Because the browser attaches the cookie automatically, every cookie-authenticated POST is CSRF-protected by
  three independent layers: SameSite (default Strict), an Origin allowlist check, and a signed double-submit token
  (``X-CSRF-Token`` header must equal the HttpOnly CSRF cookie *and* carry a valid HMAC).
* Both cookies are scoped to ``SESSION_PATH`` so they are never sent to any other endpoint.
"""
import hashlib
import hmac
import secrets

from fastapi import Request, Response

from app.core.config import get_settings
from app.core.exceptions import ForbiddenError

SESSION_PATH = "/api/v1/admin/auth/session"
REFRESH_COOKIE = "tm_admin_refresh"
CSRF_COOKIE = "tm_admin_csrf"
CSRF_HEADER = "x-csrf-token"


def _sign(nonce: str) -> str:
    key = get_settings().jwt_secret_key.encode()
    return hmac.new(key, f"admin-csrf:{nonce}".encode(), hashlib.sha256).hexdigest()


def new_csrf_token() -> str:
    nonce = secrets.token_urlsafe(24)
    return f"{nonce}.{_sign(nonce)}"


def _valid_signature(token: str) -> bool:
    nonce, _, sig = token.partition(".")
    return bool(nonce and sig) and hmac.compare_digest(sig, _sign(nonce))


def _cookie_kwargs(max_age: int) -> dict:
    s = get_settings()
    return dict(max_age=max_age, path=SESSION_PATH, domain=s.admin_cookie_domain, secure=s.admin_cookie_secure_effective,
                httponly=True, samesite=s.admin_cookie_samesite)


def set_csrf_cookie(response: Response, token: str) -> None:
    response.set_cookie(CSRF_COOKIE, token, **_cookie_kwargs(60 * 60 * 24))


def set_refresh_cookie(response: Response, refresh_token: str) -> None:
    s = get_settings()
    response.set_cookie(REFRESH_COOKIE, refresh_token, **_cookie_kwargs(s.jwt_refresh_token_expire_days * 86400))


def clear_session_cookies(response: Response) -> None:
    s = get_settings()
    for name in (REFRESH_COOKIE, CSRF_COOKIE):
        response.delete_cookie(name, path=SESSION_PATH, domain=s.admin_cookie_domain, secure=s.admin_cookie_secure_effective,
                               httponly=True, samesite=s.admin_cookie_samesite)


def enforce_csrf(request: Request) -> None:
    """Raises 403 CSRF_FAILED unless Origin is allowlisted and the signed double-submit token matches."""
    s = get_settings()
    origin = request.headers.get("origin")
    if not origin or origin not in s.cors_origins:
        raise ForbiddenError("Request origin is not allowed", code="CSRF_FAILED")
    header = request.headers.get(CSRF_HEADER, "")
    cookie = request.cookies.get(CSRF_COOKIE, "")
    if not header or not cookie or not hmac.compare_digest(header, cookie) or not _valid_signature(header):
        raise ForbiddenError("Missing or invalid CSRF token", code="CSRF_FAILED")
