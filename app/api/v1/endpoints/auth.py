from fastapi import APIRouter, Depends, Request

from app.core.rate_limit import rate_limited
from app.core.responses import ERROR_RESPONSES, Envelope, ok
from app.modules.auth import schemas as s
from app.modules.auth import service
from app.modules.auth.dependencies import CurrentUser, Session

router = APIRouter(prefix="/auth", tags=["Authentication"], responses=ERROR_RESPONSES)
limited = Depends(rate_limited("auth"))


def _ua(request: Request) -> str | None:
    return request.headers.get("user-agent")


@router.post("/register", response_model=Envelope[s.UserOut], status_code=201, dependencies=[limited],
             summary="Create a reader account (optional; reading never requires one)")
async def register(body: s.RegisterIn, session: Session):
    user = await service.register(session, body.email, body.password, body.display_name, body.preferred_language)
    return ok(service.user_out(user), "Account created")


@router.post("/login", response_model=Envelope[s.TokenPair], dependencies=[limited], summary="Log in and receive access + refresh tokens")
async def login(body: s.LoginIn, request: Request, session: Session):
    _, tokens = await service.login(session, body.email, body.password, _ua(request))
    return ok(tokens, "Login successful")


@router.post("/refresh", response_model=Envelope[s.TokenPair], dependencies=[limited],
             summary="Rotate the refresh token. Re-using a rotated token revokes the whole session.")
async def refresh(body: s.RefreshIn, request: Request, session: Session):
    return ok(await service.refresh(session, body.refresh_token, _ua(request)), "Token refreshed")


@router.post("/logout", response_model=Envelope[None], summary="Revoke this session's refresh tokens")
async def logout(body: s.RefreshIn, session: Session, user: CurrentUser):
    await service.logout(session, body.refresh_token, user)
    return ok(None, "Logged out")


@router.post("/logout-all", response_model=Envelope[None], summary="Revoke every session and access token of the user")
async def logout_all(session: Session, user: CurrentUser):
    await service.logout_all(session, user)
    return ok(None, "All sessions revoked")


@router.post("/forgot-password", response_model=Envelope[None], dependencies=[limited],
             summary="Request a password reset email (always returns success)")
async def forgot_password(body: s.ForgotPasswordIn, session: Session):
    await service.forgot_password(session, body.email)
    return ok(None, "If the account exists, a reset email has been sent")


@router.post("/reset-password", response_model=Envelope[None], dependencies=[limited])
async def reset_password(body: s.ResetPasswordIn, session: Session):
    await service.reset_password(session, body.token, body.new_password)
    return ok(None, "Password has been reset")


@router.post("/verify-email", response_model=Envelope[None], dependencies=[limited])
async def verify_email(body: s.VerifyEmailIn, session: Session):
    await service.verify_email(session, body.token)
    return ok(None, "Email verified")


@router.get("/me", response_model=Envelope[s.UserOut], summary="Current user, roles and permissions")
async def me(user: CurrentUser):
    return ok(service.user_out(user), "Profile retrieved")
