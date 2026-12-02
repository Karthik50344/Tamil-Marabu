from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import security
from app.core.database import get_session
from app.core.exceptions import ForbiddenError, UnauthorizedError
from app.core.logging import user_id_var
from app.modules.auth.models import User

bearer = HTTPBearer(auto_error=False, description="Access token from POST /auth/login")
Session = Annotated[AsyncSession, Depends(get_session)]


async def _load_user(session: AsyncSession, creds: HTTPAuthorizationCredentials | None) -> User | None:
    if creds is None:
        return None
    claims = security.decode_token(creds.credentials, security.ACCESS)
    user = await session.get(User, claims.sub)
    if user is None or not user.is_active or user.token_version != claims.token_version:
        raise UnauthorizedError("Invalid token", code="INVALID_TOKEN")
    user_id_var.set(str(user.id))
    return user


async def get_current_user(session: Session, creds: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]) -> User:
    user = await _load_user(session, creds)
    if user is None:
        raise UnauthorizedError()
    return user


async def get_optional_user(session: Session, creds: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]) -> User | None:
    return await _load_user(session, creds)


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_permission(*codes: str):
    """All listed permissions are required. Access is denied by default."""
    async def dep(user: CurrentUser) -> User:
        missing = [c for c in codes if c not in user.permission_codes]
        if missing:
            import logging
            logging.getLogger("app.authz").warning("permission_denied", extra={"user": str(user.id), "missing": missing})
            raise ForbiddenError()
        return user
    return dep


def require_any_permission(*codes: str):
    async def dep(user: CurrentUser) -> User:
        if not user.permission_codes.intersection(codes):
            raise ForbiddenError()
        return user
    return dep
