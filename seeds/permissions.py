from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import PERMISSIONS
from app.modules.auth.models import Permission


async def seed_permissions(session: AsyncSession) -> int:
    existing = {p.code: p for p in (await session.execute(select(Permission))).scalars()}
    created = 0
    for code, desc in PERMISSIONS.items():
        if code in existing:
            existing[code].description = desc
        else:
            session.add(Permission(code=code, description=desc))
            created += 1
    await session.flush()
    return created
