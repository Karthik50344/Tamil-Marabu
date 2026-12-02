"""Pagination helpers with hard upper bounds."""
import math
from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import Depends, Query
from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.responses import PageMeta

MAX_PAGE_SIZE = 100


@dataclass(frozen=True)
class PageParams:
    page: int
    page_size: int

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.page_size


def page_params(
    page: Annotated[int, Query(ge=1, le=100000, description="1-based page number")] = 1,
    page_size: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE, description="Items per page (max 100)")] = 20,
) -> PageParams:
    return PageParams(page, page_size)


Pager = Annotated[PageParams, Depends(page_params)]


def make_meta(p: PageParams, total: int) -> PageMeta:
    return PageMeta(page=p.page, page_size=p.page_size, total=total, total_pages=math.ceil(total / p.page_size) if total else 0)


async def paginate(session: AsyncSession, stmt: Select[Any], p: PageParams, *, scalars: bool = True):
    """Run `stmt` with count + limit/offset. Returns (items, meta)."""
    total = (await session.execute(select(func.count()).select_from(stmt.order_by(None).subquery()))).scalar_one()
    result = await session.execute(stmt.limit(p.page_size).offset(p.offset))
    items = list(result.scalars().all()) if scalars else list(result.all())
    return items, make_meta(p, total)
