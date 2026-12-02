"""Rebuild the search index from published content: python -m scripts.reindex_search"""
import asyncio

from app.core.database import dispose_engine, get_sessionmaker, init_engine
from app.modules.search.indexer import reindex_all


async def main() -> None:
    init_engine()
    try:
        async with get_sessionmaker()() as s:
            print(await reindex_all(s))
    finally:
        await dispose_engine()


if __name__ == "__main__":
    asyncio.run(main())
