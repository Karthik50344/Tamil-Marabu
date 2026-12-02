"""Create the first administrator (or rotate an existing one's password).

    python -m scripts.create_admin                       # interactive, password read with getpass
    ADMIN_EMAIL=a@b.org ADMIN_PASSWORD=... python -m scripts.create_admin --non-interactive
    python -m scripts.create_admin --rotate-password     # change password of an existing admin

No credentials are hardcoded, passwords are never echoed or logged. A second super admin is only created with --allow-additional.
"""
import argparse
import asyncio
import getpass
import os
import sys
from datetime import UTC, datetime

from sqlalchemy import func, select

from app.core import security
from app.core.database import dispose_engine, get_sessionmaker, init_engine
from app.modules.audit.service import record_audit
from app.modules.auth.models import Role, User, UserProfile, user_roles
from app.modules.auth.service import revoke_all_sessions
from app.utils.text import normalize_email


async def run(email: str, password: str, rotate: bool, allow_additional: bool) -> str:
    problems = security.validate_password_strength(password)
    if problems:
        raise SystemExit("Password rejected: " + "; ".join(problems))
    async with get_sessionmaker()() as session:
        role = (await session.execute(select(Role).where(Role.code == "super_admin"))).scalar_one_or_none()
        if role is None:
            raise SystemExit("Roles are not seeded. Run: python -m seeds.seed --reference-data")
        user = (await session.execute(select(User).where(User.email_normalized == normalize_email(email)))).scalar_one_or_none()
        if user is not None:
            if not rotate:
                raise SystemExit("That account already exists. Use --rotate-password to change its password.")
            if role.id not in [r.id for r in user.roles]:
                raise SystemExit("That account is not a super admin; refusing to rotate it from this command.")
            user.password_hash = security.hash_password(password)
            user.password_changed_at, user.failed_login_count, user.locked_until = datetime.now(UTC), 0, None
            await revoke_all_sessions(session, user, "admin_password_rotated")
            await record_audit(session, None, "admin.rotate_password", "user", user.id, reason="CLI")
            await session.commit()
            return "rotated"
        existing = (await session.execute(select(func.count()).select_from(user_roles).where(user_roles.c.role_id == role.id))).scalar_one()
        if existing and not allow_additional:
            raise SystemExit("A super admin already exists. Use --allow-additional to create another.")
        user = User(email=email.strip(), email_normalized=normalize_email(email), password_hash=security.hash_password(password),
                    is_email_verified=True, password_changed_at=datetime.now(UTC))
        user.roles = [role]
        user.profile = UserProfile(display_name="Administrator")
        session.add(user)
        await session.flush()
        await record_audit(session, None, "admin.create", "user", user.id, reason="CLI")
        await session.commit()
        return "created"


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--non-interactive", action="store_true", help="read ADMIN_EMAIL / ADMIN_PASSWORD from the environment")
    p.add_argument("--rotate-password", action="store_true")
    p.add_argument("--allow-additional", action="store_true")
    a = p.parse_args()
    if a.non_interactive:
        email, password = os.environ.get("ADMIN_EMAIL", ""), os.environ.get("ADMIN_PASSWORD", "")
        if not email or not password:
            sys.exit("ADMIN_EMAIL and ADMIN_PASSWORD must be set")
    else:
        email = input("Admin email: ").strip()
        password = getpass.getpass("Password: ")
        if password != getpass.getpass("Repeat password: "):
            sys.exit("Passwords do not match")
    init_engine()

    async def _go():
        try:
            print(f"Administrator {await run(email, password, a.rotate_password, a.allow_additional)}: {email}")
        finally:
            await dispose_engine()
    asyncio.run(_go())


if __name__ == "__main__":
    main()
