import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.exceptions import (
    BadRequestError, ConflictError, ForbiddenError, UnauthorizedError, ValidationFailedError,
)
from app.core import security
from app.core.permissions import DEFAULT_REGISTRATION_ROLE
from app.integrations.email import Outbound, get_email_sender
from app.modules.administration.settings_service import get_setting
from app.modules.audit.service import record_audit
from app.modules.auth.models import (
    EmailVerificationToken, PasswordResetToken, RefreshToken, Role, User, UserProfile,
)
from app.modules.auth.schemas import TokenPair, UserOut
from app.utils.text import normalize_email

log = logging.getLogger("app.auth")


def user_out(user: User) -> UserOut:
    return UserOut(
        id=user.id, email=user.email, display_name=user.profile.display_name if user.profile else "",
        preferred_language=user.profile.preferred_language if user.profile else "ta",
        is_email_verified=user.is_email_verified, roles=user.role_codes, permissions=sorted(user.permission_codes),
    )


async def _by_email(session: AsyncSession, email: str) -> User | None:
    return (await session.execute(select(User).where(User.email_normalized == normalize_email(email)))).scalar_one_or_none()


def _check_password(password: str) -> None:
    problems = security.validate_password_strength(password)
    if problems:
        raise ValidationFailedError("Password does not meet requirements", details=problems)


async def _send(to: str, template: str, subject: str, body: str) -> None:
    try:
        await get_email_sender().send(Outbound(to=to, template=template, subject=subject, body=body))
    except Exception:
        log.exception("email_send_failed", extra={"template": template})


async def _issue_verification(session: AsyncSession, user: User) -> None:
    s = get_settings()
    raw = security.random_token()
    session.add(EmailVerificationToken(
        user_id=user.id, token_hash=security.hash_token(raw),
        expires_at=datetime.now(UTC) + timedelta(hours=s.email_verification_expire_hours)))
    await session.commit()
    await _send(user.email, "email_verification", "Verify your Tamil Marabu account",
                f"Verify your email: {s.public_web_url}/verify-email?token={raw}")


async def register(session: AsyncSession, email: str, password: str, display_name: str | None, language: str) -> User:
    if not await get_setting(session, "registration.enabled"):
        raise ForbiddenError("Registration is currently disabled", code="REGISTRATION_DISABLED")
    _check_password(password)
    if await _by_email(session, email):
        raise ConflictError("An account with this email already exists", code="EMAIL_TAKEN")
    role = (await session.execute(select(Role).where(Role.code == DEFAULT_REGISTRATION_ROLE))).scalar_one()
    user = User(email=email.strip(), email_normalized=normalize_email(email), password_hash=security.hash_password(password),
                is_email_verified=False, password_changed_at=datetime.now(UTC))
    user.roles = [role]
    user.profile = UserProfile(display_name=display_name or "", preferred_language=language)
    session.add(user)
    try:
        await session.commit()
    except IntegrityError as e:  # concurrent registration with the same email
        await session.rollback()
        raise ConflictError("An account with this email already exists", code="EMAIL_TAKEN") from e
    if get_settings().require_email_verification:
        await _issue_verification(session, user)
    return user


async def _issue_tokens(session: AsyncSession, user: User, family: uuid.UUID | None, user_agent: str | None) -> TokenPair:
    s = get_settings()
    family = family or uuid.uuid4()
    access, _ = security.create_access_token(user.id, user.token_version)
    refresh, jti, exp = security.create_refresh_token(user.id, family)
    session.add(RefreshToken(user_id=user.id, family_id=family, jti=jti, expires_at=exp, user_agent=(user_agent or "")[:255] or None))
    await session.commit()
    return TokenPair(access_token=access, refresh_token=refresh, expires_in=s.jwt_access_token_expire_minutes * 60)


async def login(session: AsyncSession, email: str, password: str, user_agent: str | None) -> tuple[User, TokenPair]:
    s = get_settings()
    user = await _by_email(session, email)
    now = datetime.now(UTC)
    if user and user.locked_until and user.locked_until > now:
        security.verify_password(password, None)  # equalise timing
        raise UnauthorizedError("Account temporarily locked due to repeated failed logins", code="ACCOUNT_LOCKED")
    if not security.verify_password(password, user.password_hash if user else None):
        if user:
            user.failed_login_count += 1
            if user.failed_login_count >= s.login_max_failed_attempts:
                user.locked_until = now + timedelta(minutes=s.login_lockout_minutes)
                user.failed_login_count = 0
                log.warning("account_locked", extra={"user": str(user.id)})
            await session.commit()
        log.warning("login_failed")
        raise UnauthorizedError("Incorrect email or password", code="INVALID_CREDENTIALS")
    if not user.is_active:
        raise ForbiddenError("This account has been deactivated", code="ACCOUNT_DISABLED")
    if s.require_email_verification and not user.is_email_verified:
        raise ForbiddenError("Please verify your email address first", code="EMAIL_NOT_VERIFIED")
    user.failed_login_count, user.locked_until, user.last_login_at = 0, None, now
    if security.password_needs_rehash(user.password_hash):
        user.password_hash = security.hash_password(password)
    tokens = await _issue_tokens(session, user, None, user_agent)
    return user, tokens


async def refresh(session: AsyncSession, refresh_token: str, user_agent: str | None) -> TokenPair:
    claims = security.decode_token(refresh_token, security.REFRESH)
    row = (await session.execute(select(RefreshToken).where(RefreshToken.jti == claims.jti).with_for_update())).scalar_one_or_none()
    if row is None or row.user_id != claims.sub:
        raise UnauthorizedError("Invalid token", code="INVALID_TOKEN")
    now = datetime.now(UTC)
    if row.revoked_at is not None:
        # A rotated/revoked token was presented again: assume theft and kill the whole session family.
        await session.execute(update(RefreshToken).where(RefreshToken.family_id == row.family_id, RefreshToken.revoked_at.is_(None))
                              .values(revoked_at=now, revoked_reason="reuse_detected"))
        await session.commit()
        log.warning("refresh_token_reuse_detected", extra={"user": str(row.user_id)})
        raise UnauthorizedError("Refresh token has been revoked", code="TOKEN_REVOKED")
    if row.expires_at <= now:
        raise UnauthorizedError("Refresh token has expired", code="TOKEN_EXPIRED")
    user = await session.get(User, row.user_id)
    if user is None or not user.is_active:
        raise UnauthorizedError("Account unavailable", code="INVALID_TOKEN")
    access, _ = security.create_access_token(user.id, user.token_version)
    new_refresh, jti, exp = security.create_refresh_token(user.id, row.family_id)
    row.revoked_at, row.revoked_reason, row.replaced_by_jti = now, "rotated", jti
    session.add(RefreshToken(user_id=user.id, family_id=row.family_id, jti=jti, expires_at=exp, user_agent=(user_agent or "")[:255] or None))
    await session.commit()
    return TokenPair(access_token=access, refresh_token=new_refresh,
                     expires_in=get_settings().jwt_access_token_expire_minutes * 60)


async def logout(session: AsyncSession, refresh_token: str, user: User) -> None:
    claims = security.decode_token(refresh_token, security.REFRESH)
    row = (await session.execute(select(RefreshToken).where(RefreshToken.jti == claims.jti))).scalar_one_or_none()
    if row is None or row.user_id != user.id:
        raise UnauthorizedError("Invalid token", code="INVALID_TOKEN")
    await session.execute(update(RefreshToken).where(RefreshToken.family_id == row.family_id, RefreshToken.revoked_at.is_(None))
                          .values(revoked_at=datetime.now(UTC), revoked_reason="logout"))
    await session.commit()


async def revoke_all_sessions(session: AsyncSession, user: User, reason: str = "logout_all") -> None:
    """Revokes every refresh token and invalidates outstanding access tokens. Caller commits."""
    await session.execute(update(RefreshToken).where(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None))
                          .values(revoked_at=datetime.now(UTC), revoked_reason=reason))
    user.token_version += 1


async def logout_all(session: AsyncSession, user: User) -> None:
    await revoke_all_sessions(session, user)
    await session.commit()


async def forgot_password(session: AsyncSession, email: str) -> None:
    """Always succeeds from the caller's point of view (no account enumeration)."""
    user = await _by_email(session, email)
    if not user or not user.is_active:
        security.verify_password("x", None)
        return
    s = get_settings()
    raw = security.random_token()
    session.add(PasswordResetToken(user_id=user.id, token_hash=security.hash_token(raw),
                                   expires_at=datetime.now(UTC) + timedelta(minutes=s.password_reset_expire_minutes)))
    await session.commit()
    await _send(user.email, "password_reset", "Reset your Tamil Marabu password",
                f"Reset your password: {s.public_web_url}/reset-password?token={raw}")


async def reset_password(session: AsyncSession, token: str, new_password: str) -> None:
    _check_password(new_password)
    row = (await session.execute(select(PasswordResetToken).where(PasswordResetToken.token_hash == security.hash_token(token))
                                 .with_for_update())).scalar_one_or_none()
    now = datetime.now(UTC)
    if row is None or row.used_at is not None or row.expires_at <= now:
        raise BadRequestError("Reset token is invalid or has expired", code="INVALID_RESET_TOKEN")
    user = await session.get(User, row.user_id)
    if user is None or not user.is_active:
        raise BadRequestError("Reset token is invalid or has expired", code="INVALID_RESET_TOKEN")
    user.password_hash = security.hash_password(new_password)
    user.password_changed_at, user.failed_login_count, user.locked_until = now, 0, None
    await session.execute(update(PasswordResetToken).where(PasswordResetToken.user_id == user.id, PasswordResetToken.used_at.is_(None))
                          .values(used_at=now))
    await revoke_all_sessions(session, user, "password_reset")
    await record_audit(session, user.id, "auth.password_reset", "user", user.id)
    await session.commit()


async def verify_email(session: AsyncSession, token: str) -> None:
    row = (await session.execute(select(EmailVerificationToken).where(EmailVerificationToken.token_hash == security.hash_token(token))
                                 .with_for_update())).scalar_one_or_none()
    now = datetime.now(UTC)
    if row is None or row.used_at is not None or row.expires_at <= now:
        raise BadRequestError("Verification token is invalid or has expired", code="INVALID_VERIFICATION_TOKEN")
    user = await session.get(User, row.user_id)
    user.is_email_verified = True
    row.used_at = now
    await session.commit()
