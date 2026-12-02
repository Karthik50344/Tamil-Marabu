"""Home, discovery and classification endpoints (public)."""
from datetime import datetime
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Query
from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.exceptions import NotFoundError
from app.core.responses import ERROR_RESPONSES, Envelope, ok
from app.modules.administration.settings_service import get_setting
from app.modules.auth.dependencies import Session
from app.modules.content.models import TextVersion
from app.modules.daily_poems.models import DailyPoem
from app.modules.literature import public_service as ps
from app.modules.literature.models import CollectionWork, LiteraryCollection, LiteraryUnit, LiteraryWork, WorkCategory, WorkGenre
from app.modules.taxonomy import schemas as ts
from app.modules.taxonomy.models import Genre, LiteraryPeriod, LiteratureCategory

router = APIRouter(tags=["Home & discovery"], responses=ERROR_RESPONSES)
Lang = Annotated[str, Query(pattern="^(ta|en)$", description="Preferred display language")]


async def _category_counts(session) -> dict:
    rows = (await session.execute(select(WorkCategory.category_id, func.count()).join(LiteraryWork, LiteraryWork.id == WorkCategory.work_id)
                                  .where(ps.work_public()).group_by(WorkCategory.category_id))).all()
    return dict(rows)


async def _categories(session) -> list[ts.CategoryOut]:
    cats = (await session.execute(select(LiteratureCategory).where(LiteratureCategory.is_active)
                                  .order_by(LiteratureCategory.sort_order, LiteratureCategory.name_en))).scalars().all()
    counts, by_id = await _category_counts(session), {c.id: c for c in cats}
    out = []
    for c in cats:
        o = ts.CategoryOut.model_validate(c)
        o.parent_slug = by_id[c.parent_id].slug if c.parent_id in by_id else None
        o.work_count = counts.get(c.id, 0)
        out.append(o)
    return out


async def _daily(session, lang: str) -> dict:
    tz = ZoneInfo(get_settings().default_timezone)
    today = datetime.now(tz).date()
    dp = (await session.execute(select(DailyPoem).where(DailyPoem.scheduled_date == today, DailyPoem.publication_status == "published"))).scalar_one_or_none()
    if dp is None:
        return {"available": False, "date": today.isoformat()}
    try:
        unit, work = await ps.get_unit(session, dp.unit_id)
    except NotFoundError:
        return {"available": False, "date": today.isoformat()}
    q = select(TextVersion).where(TextVersion.unit_id == unit.id, ps.pub(TextVersion))
    q = q.where(TextVersion.id == dp.text_version_id) if dp.text_version_id else q.order_by(TextVersion.is_primary.desc(), TextVersion.version_number)
    tv = (await session.execute(q.limit(1))).scalar_one_or_none()
    return {"available": True, "date": today.isoformat(), "unit_id": unit.id, "unit_number": unit.unit_number,
            "work": {"slug": work.slug, "title_ta": work.title_ta, "title_en": work.title_en},
            "text": None if tv is None else {"text_version_id": tv.id, "original_text": tv.original_text, "normalized_text": tv.normalized_text},
            "editorial_note_ta": dp.editorial_note_ta, "editorial_note_en": dp.editorial_note_en}


async def _featured(session, lang: str, limit: int) -> list:
    works = (await session.execute(select(LiteraryWork).where(ps.work_public(), LiteraryWork.is_featured)
                                   .order_by(LiteraryWork.featured_rank, LiteraryWork.published_at.desc()).limit(limit))).scalars().all()
    cats, periods = await ps.category_map(session), await ps.period_map(session)
    return [ps.list_item(w, lang, cats, periods) for w in works]


async def _recent(session, lang: str, limit: int = 10) -> list:
    works = (await session.execute(select(LiteraryWork).where(ps.work_public())
                                   .order_by(LiteraryWork.published_at.desc(), LiteraryWork.id).limit(limit))).scalars().all()
    cats, periods = await ps.category_map(session), await ps.period_map(session)
    return [ps.list_item(w, lang, cats, periods) for w in works]


@router.get("/home", response_model=Envelope[dict], summary="Everything the home screen needs in one call")
async def home(session: Session, lang: Lang = "ta"):
    limit = await get_setting(session, "home.featured_limit")
    return ok({"categories": [c.model_dump() for c in await _categories(session)],
               "featured": [w.model_dump() for w in await _featured(session, lang, limit)],
               "daily_poem": await _daily(session, lang),
               "recently_added": [w.model_dump() for w in await _recent(session, lang)]}, "Home retrieved")


@router.get("/home/featured", response_model=Envelope[list[dict]])
async def home_featured(session: Session, lang: Lang = "ta"):
    return ok([w.model_dump() for w in await _featured(session, lang, await get_setting(session, "home.featured_limit"))], "Featured works retrieved")


@router.get("/home/daily-poem", response_model=Envelope[dict], summary="Today's poem (Asia/Kolkata by default); `available:false` when none is scheduled")
async def home_daily(session: Session, lang: Lang = "ta"):
    return ok(await _daily(session, lang), "Daily poem retrieved")


@router.get("/home/recently-added", response_model=Envelope[list[dict]])
async def home_recent(session: Session, lang: Lang = "ta", limit: Annotated[int, Query(ge=1, le=50)] = 10):
    return ok([w.model_dump() for w in await _recent(session, lang, limit)], "Recently added works retrieved")


@router.get("/discover", response_model=Envelope[dict], summary="Browse facets: categories, periods, genres and collections with counts")
async def discover(session: Session):
    period_counts = dict((await session.execute(select(LiteraryWork.literary_period_id, func.count()).where(ps.work_public())
                                                .group_by(LiteraryWork.literary_period_id))).all())
    genre_counts = dict((await session.execute(select(WorkGenre.genre_id, func.count()).join(LiteraryWork, LiteraryWork.id == WorkGenre.work_id)
                                                .where(ps.work_public()).group_by(WorkGenre.genre_id))).all())
    coll_counts = dict((await session.execute(select(CollectionWork.collection_id, func.count()).join(LiteraryWork, LiteraryWork.id == CollectionWork.work_id)
                                               .where(ps.work_public()).group_by(CollectionWork.collection_id))).all())
    periods = (await session.execute(select(LiteraryPeriod).order_by(LiteraryPeriod.sort_order))).scalars().all()
    genres = (await session.execute(select(Genre).order_by(Genre.name_en))).scalars().all()
    colls = (await session.execute(select(LiteraryCollection).where(ps.pub(LiteraryCollection)).order_by(LiteraryCollection.sort_order))).scalars().all()
    return ok({
        "categories": [c.model_dump() for c in await _categories(session)],
        "periods": [ts.PeriodOut.model_validate(p).model_copy(update={"work_count": period_counts.get(p.id, 0)}).model_dump() for p in periods],
        "genres": [ts.GenreOut.model_validate(g).model_copy(update={"work_count": genre_counts.get(g.id, 0)}).model_dump() for g in genres],
        "collections": [{"slug": c.slug, "name_ta": c.name_ta, "name_en": c.name_en, "work_count": coll_counts.get(c.id, 0)} for c in colls],
    }, "Discovery data retrieved")


@router.get("/categories", response_model=Envelope[list[ts.CategoryOut]], tags=["Classification"])
async def categories(session: Session):
    return ok(await _categories(session), "Categories retrieved")


@router.get("/categories/{slug}", response_model=Envelope[dict], tags=["Classification"])
async def category(slug: str, session: Session):
    all_cats = await _categories(session)
    cat = next((c for c in all_cats if c.slug == slug), None)
    if cat is None:
        raise NotFoundError("Category not found")
    return ok({**cat.model_dump(), "children": [c.model_dump() for c in all_cats if c.parent_slug == slug]}, "Category retrieved")


@router.get("/periods", response_model=Envelope[list[ts.PeriodOut]], tags=["Classification"],
            description="Dates are approximate scholarly estimates; always read `dating_certainty` and `dating_notes`.")
async def periods(session: Session):
    counts = dict((await session.execute(select(LiteraryWork.literary_period_id, func.count()).where(ps.work_public())
                                         .group_by(LiteraryWork.literary_period_id))).all())
    rows = (await session.execute(select(LiteraryPeriod).order_by(LiteraryPeriod.sort_order))).scalars().all()
    return ok([ts.PeriodOut.model_validate(p).model_copy(update={"work_count": counts.get(p.id, 0)}) for p in rows], "Periods retrieved")


@router.get("/periods/{slug}", response_model=Envelope[ts.PeriodOut], tags=["Classification"])
async def period(slug: str, session: Session):
    p = (await session.execute(select(LiteraryPeriod).where(LiteraryPeriod.slug == slug))).scalar_one_or_none()
    if p is None:
        raise NotFoundError("Period not found")
    n = (await session.execute(select(func.count()).select_from(LiteraryWork).where(ps.work_public(), LiteraryWork.literary_period_id == p.id))).scalar_one()
    return ok(ts.PeriodOut.model_validate(p).model_copy(update={"work_count": n}), "Period retrieved")


@router.get("/genres", response_model=Envelope[list[ts.GenreOut]], tags=["Classification"])
async def genres(session: Session):
    counts = dict((await session.execute(select(WorkGenre.genre_id, func.count()).join(LiteraryWork, LiteraryWork.id == WorkGenre.work_id)
                                         .where(ps.work_public()).group_by(WorkGenre.genre_id))).all())
    rows = (await session.execute(select(Genre).order_by(Genre.name_en))).scalars().all()
    return ok([ts.GenreOut.model_validate(g).model_copy(update={"work_count": counts.get(g.id, 0)}) for g in rows], "Genres retrieved")


# ---------------------------------------------------------------- collections (public)
async def _collection_item(session, c: LiteraryCollection, with_works: bool, lang: str, limit: int = 8) -> dict:
    works = (await session.execute(
        select(LiteraryWork).join(CollectionWork, CollectionWork.work_id == LiteraryWork.id)
        .where(CollectionWork.collection_id == c.id, ps.work_public())
        .order_by(CollectionWork.sequence, LiteraryWork.id))).scalars().all()
    cats, periods = await ps.category_map(session), await ps.period_map(session)
    cat = cats.get(c.category_id)
    out = {"id": str(c.id), "slug": c.slug, "name_ta": c.name_ta, "name_en": c.name_en, "description_ta": c.description_ta,
           "description_en": c.description_en, "category_slug": cat.slug if cat else None, "work_count": len(works),
           "works_preview": [{"slug": w.slug, "title_ta": w.title_ta, "title_en": w.title_en} for w in works[:limit]]}
    if with_works:
        out["works"] = [ps.list_item(w, lang, cats, periods).model_dump(mode="json") for w in works]
    return out


@router.get("/collections", response_model=Envelope[list[dict]], tags=["Classification"],
            summary="Published collections (e.g. Ettuthogai) with counts of their *published* works and a short preview")
async def collections(session: Session, lang: Lang = "ta", category: str | None = None):
    stmt = select(LiteraryCollection).where(ps.pub(LiteraryCollection)).order_by(LiteraryCollection.sort_order, LiteraryCollection.name_en)
    if category:
        stmt = stmt.join(LiteratureCategory, LiteratureCategory.id == LiteraryCollection.category_id).where(LiteratureCategory.slug == category)
    rows = (await session.execute(stmt)).scalars().all()
    return ok([await _collection_item(session, c, False, lang) for c in rows], "Collections retrieved")


@router.get("/collections/{slug}", response_model=Envelope[dict], tags=["Classification"],
            summary="One collection with its published works (unpublished works are never listed)")
async def collection_detail(slug: str, session: Session, lang: Lang = "ta"):
    c = (await session.execute(select(LiteraryCollection).where(LiteraryCollection.slug == slug, ps.pub(LiteraryCollection)))).scalar_one_or_none()
    if c is None:
        raise NotFoundError("Collection not found")
    return ok(await _collection_item(session, c, True, lang, limit=50), "Collection retrieved")
