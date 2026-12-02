"""Idempotent seeding.  Usage:
    python -m seeds.seed                  # all reference data (production-safe)
    python -m seeds.seed --reference-data # same, explicit
    python -m seeds.seed --development    # reference data + clearly-marked demo fixtures
Re-running never duplicates rows; the production seed never adds literary text."""
import argparse
import asyncio
import logging

from app.core.config import get_settings
from app.core.database import dispose_engine, get_sessionmaker, init_engine

log = logging.getLogger("seeds")


async def seed_reference(session) -> dict:
    from seeds.categories import seed_categories, seed_languages
    from seeds.collections import seed_collections
    from seeds.periods import seed_genres, seed_periods
    from seeds.permissions import seed_permissions
    from seeds.roles import seed_roles
    from seeds.settings import seed_settings

    result = {
        "languages": await seed_languages(session),
        "permissions": await seed_permissions(session),
        "roles": await seed_roles(session),
        "categories": await seed_categories(session),
        "periods": await seed_periods(session),
        "genres": await seed_genres(session),
        "settings": await seed_settings(session),
    }
    result.update(await seed_collections(session))  # needs categories first
    return result


async def run(development: bool) -> dict:
    s = get_settings()
    if development and s.is_production:
        raise SystemExit("Refusing to seed development fixtures in production")
    sm = get_sessionmaker()
    async with sm() as session:
        result = await seed_reference(session)
        if development:
            from seeds.development.demo import seed_demo
            result["demo"] = await seed_demo(session)
        await session.commit()
    return result


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = p.add_mutually_exclusive_group()
    g.add_argument("--reference-data", action="store_true", help="seed system reference data only (default)")
    g.add_argument("--development", action="store_true", help="also add demo fixtures (never publishable)")
    args = p.parse_args()
    init_engine()

    async def _go():
        try:
            print(await run(args.development))
        finally:
            await dispose_engine()
    asyncio.run(_go())


if __name__ == "__main__":
    main()
