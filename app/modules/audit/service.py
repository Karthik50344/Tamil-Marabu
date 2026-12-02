"""Audit trail. Entries are written in the caller's transaction so they commit/rollback with the change."""
import datetime as dt
import decimal
import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import request_id_var
from app.modules.audit.models import AuditLog

SENSITIVE_KEYS = {"password", "password_hash", "token", "token_hash", "refresh_token", "access_token", "secret", "jti"}


def jsonable(value: Any) -> Any:
    if isinstance(value, (uuid.UUID, decimal.Decimal)):
        return str(value)
    if isinstance(value, (dt.datetime, dt.date)):
        return value.isoformat()
    if isinstance(value, dict):
        return {k: jsonable(v) for k, v in value.items() if str(k).lower() not in SENSITIVE_KEYS}
    if isinstance(value, (list, tuple, set)):
        return [jsonable(v) for v in value]
    return value


def snapshot(obj: Any, exclude: set[str] | None = None) -> dict[str, Any]:
    exclude = (exclude or set()) | SENSITIVE_KEYS
    return {c.key: jsonable(getattr(obj, c.key)) for c in obj.__table__.columns if c.key not in exclude}


def diff(before: dict[str, Any], after: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {k: {"old": before.get(k), "new": after.get(k)} for k in after if before.get(k) != after.get(k)}


async def record_audit(
    session: AsyncSession, actor_id: uuid.UUID | None, action: str, entity_type: str,
    entity_id: Any = None, *, before: dict | None = None, after: dict | None = None, reason: str | None = None,
) -> AuditLog:
    entry = AuditLog(
        actor_id=actor_id, action=action, entity_type=entity_type,
        entity_id=str(entity_id) if entity_id is not None else None,
        request_id=request_id_var.get(),
        before=jsonable(before) if before is not None else None,
        after=jsonable(after) if after is not None else None,
        reason=reason,
    )
    session.add(entry)
    return entry
