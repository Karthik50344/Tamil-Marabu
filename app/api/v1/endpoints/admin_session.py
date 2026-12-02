"""Browser admin session: access token in the body, refresh token in an HttpOnly cookie (see session_cookies.py).

The body-token endpoints under /auth remain unchanged for other clients."""
from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel

from app.core.exceptions import ForbiddenError, UnauthorizedError
from app.core.rate_limit import rate_limited
from app.core.responses import ERROR_RESPONSES, Envelope, ok
from app.modules.auth import schemas as s
from app.modules.auth import service
from app.modules.auth.dependencies import Session
from app.modules.auth.session_cookies import (
    REFRESH_COOKIE, clear_session_cookies, enforce_csrf, new_csrf_token, set_csrf_cookie, set_refresh_cookie,
)

router = APIRouter(prefix="/admin/auth/session", tags=["Admin · Web session"], responses=ERROR_RESPONSES)
limited = Depends(rate_limited("auth"))


class CsrfOut(BaseModel):
    csrf_token: str


class AccessOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int


class AdminLoginOut(AccessOut):
    user: s.UserOut


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


@router.get("/csrf", response_model=Envelope[CsrfOut], summary="Issue a CSRF token (also sets the HttpOnly CSRF cookie)")
async def csrf(response: Response):
    token = new_csrf_token()
    set_csrf_cookie(response, token)
    _no_store(response)
    return ok(CsrfOut(csrf_token=token), "CSRF token issued")


@router.post("/login", response_model=Envelope[AdminLoginOut], dependencies=[limited],
             summary="Admin login: access token in body, refresh token in HttpOnly cookie")
async def login(body: s.LoginIn, request: Request, response: Response, session: Session):
    enforce_csrf(request)
    user, tokens = await service.login(session, body.email, body.password, request.headers.get("user-agent"))
    if not user.permission_codes:  # readers have no admin permissions: do not open an admin session for them
        await service.revoke_session_by_refresh_token(session, tokens.refresh_token, "not_admin")
        raise ForbiddenError("This account has no administrator access", code="ADMIN_ACCESS_REQUIRED")
    set_refresh_cookie(response, tokens.refresh_token)
    _no_store(response)
    return ok(AdminLoginOut(access_token=tokens.access_token, expires_in=tokens.expires_in, user=service.user_out(user)), "Login successful")


@router.post("/refresh", response_model=Envelope[AccessOut], dependencies=[limited],
             summary="Rotate the refresh cookie and return a new access token")
async def refresh(request: Request, response: Response, session: Session):
    enforce_csrf(request)
    cookie = request.cookies.get(REFRESH_COOKIE)
    if not cookie:
        raise UnauthorizedError("No active session", code="UNAUTHORIZED")
    try:
        tokens = await service.refresh(session, cookie, request.headers.get("user-agent"))
    except UnauthorizedError:
        clear_session_cookies(response)  # dead/reused cookie: drop it so the browser stops sending it
        raise
    set_refresh_cookie(response, tokens.refresh_token)
    _no_store(response)
    return ok(AccessOut(access_token=tokens.access_token, expires_in=tokens.expires_in), "Token refreshed")


@router.post("/logout", response_model=Envelope[None], summary="Revoke the session family and clear cookies (works with an expired access token)")
async def logout(request: Request, response: Response, session: Session):
    enforce_csrf(request)
    cookie = request.cookies.get(REFRESH_COOKIE)
    if cookie:
        await service.revoke_session_by_refresh_token(session, cookie)
    clear_session_cookies(response)
    _no_store(response)
    return ok(None, "Logged out")
