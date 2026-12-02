from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.administration.models import SystemSetting
from app.modules.administration.settings_service import known_settings


async def seed_settings(session: AsyncSession) -> int:
    n = 0
    for key, (d, default) in known_settings().items():
        if await session.get(SystemSetting, key) is None:
            session.add(SystemSetting(key=key, value=default, description=d.description))
            n += 1
    await session.flush()
    return n
