"""Runtime system settings (DB-backed, whitelisted, typed) with config-file defaults."""
from dataclasses import dataclass
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.exceptions import ValidationFailedError
from app.modules.administration.models import SystemSetting


@dataclass(frozen=True)
class SettingDef:
    key: str
    kind: type
    description: str
    choices: tuple | None = None


def _defs() -> dict[str, tuple[SettingDef, Any]]:
    s = get_settings()
    rows = [
        (SettingDef("review.require_approval_before_publish", bool, "Content must be approved before it can be published"), True),
        (SettingDef("review.enforce_four_eyes", bool, "Approver must differ from the content creator"), s.enforce_four_eyes),
        (SettingDef("review.require_provenance", bool, "Published content must have a source or citation"), s.require_provenance_for_publish),
        (SettingDef("review.edit_resets_status", bool, "Editing approved/published content returns it to draft"), True),
        (SettingDef("registration.enabled", bool, "Public reader registration enabled"), s.registration_enabled),
        (SettingDef("site.default_language", str, "Default display language", ("ta", "en")), "ta"),
        (SettingDef("home.featured_limit", int, "Number of featured works on the home page"), 6),
    ]
    return {d.key: (d, default) for d, default in rows}


def known_settings() -> dict[str, tuple[SettingDef, Any]]:
    return _defs()


async def get_setting(session: AsyncSession, key: str) -> Any:
    d, default = _defs()[key]
    row = await session.get(SystemSetting, key)
    return default if row is None else row.value


async def set_setting(session: AsyncSession, key: str, value: Any, user_id) -> Any:
    defs = _defs()
    if key not in defs:
        raise ValidationFailedError(f"Unknown setting '{key}'")
    d, _ = defs[key]
    if d.kind is bool and not isinstance(value, bool):
        raise ValidationFailedError(f"Setting '{key}' must be a boolean")
    if d.kind is int and (isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 50):
        raise ValidationFailedError(f"Setting '{key}' must be an integer between 1 and 50")
    if d.kind is str and (not isinstance(value, str) or (d.choices and value not in d.choices)):
        raise ValidationFailedError(f"Setting '{key}' must be one of {list(d.choices or [])}")
    row = await session.get(SystemSetting, key)
    if row is None:
        row = SystemSetting(key=key, value=value, description=d.description, updated_by_id=user_id)
        session.add(row)
    else:
        row.value, row.updated_by_id = value, user_id
    return row
