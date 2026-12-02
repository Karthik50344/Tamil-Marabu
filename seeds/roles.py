from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import ROLES
from app.modules.auth.models import Permission, Role


async def seed_roles(session: AsyncSession) -> int:
    perms = {p.code: p for p in (await session.execute(select(Permission))).scalars()}
    existing = {r.code: r for r in (await session.execute(select(Role))).scalars()}
    created = 0
    for code, spec in ROLES.items():
        role = existing.get(code)
        if role is None:
            role = Role(code=code, name=spec["name"], description=spec["description"], is_system=True)
            session.add(role)
            role.permissions = [perms[c] for c in spec["permissions"]]
            created += 1
        else:
            # system roles are re-synced to the catalogue; custom roles are never touched
            role.name, role.description, role.is_system = spec["name"], spec["description"], True
            role.permissions = [perms[c] for c in spec["permissions"]]
    await session.flush()
    return created
