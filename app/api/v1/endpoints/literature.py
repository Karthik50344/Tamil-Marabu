"""Public literature and author endpoints."""
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import exists, func, or_, select

from app.core.exceptions import NotFoundError
from app.core.pagination import Pager, paginate
from app.core.responses import ERROR_RESPONSES, Envelope, ok
from app.modules.auth.dependencies import Session, get_optional_user
from app.modules.auth.models import User
from app.modules.literature import public_service as ps
from app.modules.literature import schemas as ls
from app.modules.literature.models import (
    Author, CollectionWork, LiterarySection, LiteraryCollection, LiteraryUnit, LiteraryWork, WorkAuthor, WorkCategory, WorkGenre,
)
from app.modules.taxonomy.models import Genre, LiteraryPeriod

router = APIRouter(tags=["Literature"], responses=ERROR_RESPONSES)
Lang = Annotated[str, Query(pattern="^(ta|en)$", description="Preferred display language; `title_language` reports what was returned")]

SORTS = {
    "newest": [LiteraryWork.published_at.desc(), LiteraryWork.id],
    "oldest": [LiteraryWork.published_at.asc(), LiteraryWork.id],
    "title": [LiteraryWork.title_en.asc().nulls_last(), LiteraryWork.title_ta.asc(), LiteraryWork.id],
    "-title": [LiteraryWork.title_en.desc().nulls_last(), LiteraryWork.title_ta.desc(), LiteraryWork.id],
}


@router.get("/literature", response_model=Envelope[list[ls.WorkListItem]], summary="List published literary works")
async def list_literature(
    session: Session, pager: Pager, lang: Lang = "ta",
    category: str | None = None, period: str | None = None, author: str | None = None, genre: str | None = None,
    work_type: str | None = None, content_status: Annotated[str | None, Query(description="Public callers may filter by completeness: complete, partial, fragmentary, lost, disputed")] = None,
    sort: Annotated[str, Query(pattern="^(newest|oldest|title|-title)$")] = "newest",
):
    stmt = select(LiteraryWork).where(ps.work_public())
    if category:
        ids = await ps.category_and_children(session, category)
        stmt = stmt.where(ps.category_ids_expr(ids)) if ids else stmt.where(False)
    if period:
        stmt = stmt.where(LiteraryWork.literary_period_id == select(LiteraryPeriod.id).where(LiteraryPeriod.slug == period).scalar_subquery())
    if author:
        stmt = stmt.where(exists().where(WorkAuthor.work_id == LiteraryWork.id, WorkAuthor.author_id == select(Author.id).where(
            Author.slug == author, Author.publication_status == "published", Author.deleted_at.is_(None)).scalar_subquery()))
    if genre:
        stmt = stmt.where(exists().where(WorkGenre.work_id == LiteraryWork.id, WorkGenre.genre_id == select(Genre.id).where(Genre.slug == genre).scalar_subquery()))
    if work_type:
        stmt = stmt.where(LiteraryWork.work_type == work_type)
    if content_status:
        stmt = stmt.where(LiteraryWork.content_status == content_status)
    items, meta = await paginate(session, stmt.order_by(*SORTS[sort]), pager)
    cats, periods = await ps.category_map(session), await ps.period_map(session)
    return ok([ps.list_item(w, lang, cats, periods) for w in items], "Literature retrieved", meta)


@router.get("/literature/{slug}", response_model=Envelope[ls.WorkDetail])
async def literature_detail(slug: str, session: Session, lang: Lang = "ta"):
    return ok(await ps.work_detail(session, await ps.get_work(session, slug), lang), "Literature retrieved")


@router.get("/literature/{slug}/collections", response_model=Envelope[list[dict]])
async def literature_collections(slug: str, session: Session):
    w = await ps.get_work(session, slug)
    rows = (await session.execute(select(LiteraryCollection).join(CollectionWork, CollectionWork.collection_id == LiteraryCollection.id)
                                  .where(CollectionWork.work_id == w.id, ps.pub(LiteraryCollection)).order_by(LiteraryCollection.sort_order))).scalars()
    return ok([{"slug": c.slug, "name_ta": c.name_ta, "name_en": c.name_en} for c in rows], "Collections retrieved")


@router.get("/literature/{slug}/contents", response_model=Envelope[dict],
            summary="Top level of a work's structure (sections and unsectioned units). Use /sections/{id}/contents to descend.")
async def literature_contents(slug: str, session: Session, pager: Pager):
    w = await ps.get_work(session, slug)
    sections = (await session.execute(select(LiterarySection).where(
        LiterarySection.work_id == w.id, LiterarySection.parent_id.is_(None), LiterarySection.publication_status == "published")
        .order_by(LiterarySection.sequence, LiterarySection.id))).scalars().all()
    units_stmt = select(LiteraryUnit).where(LiteraryUnit.work_id == w.id, LiteraryUnit.section_id.is_(None), ps.unit_public()) \
        .order_by(LiteraryUnit.sequence, LiteraryUnit.id)
    units, meta = await paginate(session, units_stmt, pager)
    return ok({"sections": [s.model_dump() for s in await ps.section_outs(session, sections)],
               "units": [ls.UnitOut.model_validate(u).model_dump(exclude={"breadcrumbs", "availability", "work_slug"}) for u in units]},
              "Contents retrieved", meta)


@router.get("/literature/{slug}/related", response_model=Envelope[list[ls.WorkListItem]])
async def literature_related(slug: str, session: Session, lang: Lang = "ta", limit: Annotated[int, Query(ge=1, le=30)] = 10):
    w = await ps.get_work(session, slug)
    cat_ids = [c.category_id for c in w.categories]
    author_ids = [a.author_id for a in w.authors if a.author_id]
    conds = []
    if cat_ids:
        conds.append(ps.category_ids_expr(cat_ids))
    if w.literary_period_id:
        conds.append(LiteraryWork.literary_period_id == w.literary_period_id)
    if author_ids:
        conds.append(exists().where(WorkAuthor.work_id == LiteraryWork.id, WorkAuthor.author_id.in_(author_ids)))
    if not conds:
        return ok([], "Related works retrieved")
    rows = (await session.execute(select(LiteraryWork).where(ps.work_public(), LiteraryWork.id != w.id, or_(*conds))
                                  .order_by(LiteraryWork.published_at.desc(), LiteraryWork.id).limit(limit))).scalars().all()
    cats, periods = await ps.category_map(session), await ps.period_map(session)
    return ok([ps.list_item(r, lang, cats, periods) for r in rows], "Related works retrieved")


@router.get("/literature/{slug}/authors", response_model=Envelope[list[ls.WorkAuthorOut]],
            description="Never assumes a known author: unknown/disputed attribution is reported explicitly in `role` and `attribution_status`.")
async def literature_authors(slug: str, session: Session):
    w = await ps.get_work(session, slug)
    return ok([ps.author_out(a) for a in w.authors], "Authors retrieved")


# ---------------------------------------------------------------- authors
@router.get("/authors", response_model=Envelope[list[ls.AuthorOut]], tags=["Authors"])
async def list_authors(session: Session, pager: Pager, q: Annotated[str | None, Query(max_length=100)] = None):
    stmt = select(Author).where(Author.publication_status == "published", Author.deleted_at.is_(None), Author.content_origin != "demo")
    if q:
        like = f"%{q.replace('%', '').replace('_', '')}%"
        stmt = stmt.where(or_(Author.name_ta.ilike(like), Author.name_en.ilike(like)))
    items, meta = await paginate(session, stmt.order_by(Author.name_en.nulls_last(), Author.name_ta), pager)
    return ok([ls.AuthorOut.model_validate(a) for a in items], "Authors retrieved", meta)


async def _author(session, slug: str) -> Author:
    a = (await session.execute(select(Author).where(Author.slug == slug, Author.publication_status == "published",
                                                    Author.deleted_at.is_(None), Author.content_origin != "demo"))).scalar_one_or_none()
    if a is None:
        raise NotFoundError("Author not found")
    return a


@router.get("/authors/{slug}", response_model=Envelope[ls.AuthorOut], tags=["Authors"])
async def author_detail(slug: str, session: Session):
    return ok(ls.AuthorOut.model_validate(await _author(session, slug)), "Author retrieved")


@router.get("/authors/{slug}/works", response_model=Envelope[list[dict]], tags=["Authors"])
async def author_works(slug: str, session: Session, pager: Pager, lang: Lang = "ta"):
    a = await _author(session, slug)
    stmt = select(LiteraryWork, WorkAuthor.role, WorkAuthor.attribution_status).join(WorkAuthor, WorkAuthor.work_id == LiteraryWork.id) \
        .where(WorkAuthor.author_id == a.id, ps.work_public()).order_by(LiteraryWork.title_en, LiteraryWork.id)
    rows, meta = await paginate(session, stmt, pager, scalars=False)
    cats, periods = await ps.category_map(session), await ps.period_map(session)
    return ok([{**ps.list_item(w, lang, cats, periods).model_dump(), "role": role, "attribution_status": st} for w, role, st in rows],
              "Author works retrieved", meta)
