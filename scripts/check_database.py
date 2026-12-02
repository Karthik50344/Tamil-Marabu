"""Verify connectivity, extensions and migration state: python -m scripts.check_database"""
import asyncio
import sys

from sqlalchemy import text

from app.core.database import dispose_engine, get_engine, init_engine


async def main() -> int:
    init_engine()
    try:
        async with get_engine().connect() as c:
            ext = set((await c.execute(text("SELECT extname FROM pg_extension"))).scalars())
            rev = (await c.execute(text("SELECT version_num FROM alembic_version"))).scalar_one_or_none()
        print(f"extensions ok: {'pg_trgm' in ext}; migration revision: {rev}")
        return 0 if "pg_trgm" in ext and rev else 1
    except Exception as exc:
        print("database check failed:", type(exc).__name__)
        return 1
    finally:
        await dispose_engine()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
