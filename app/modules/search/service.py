import re
import uuid
from typing import Any

from sqlalchemy import Select, case, func, literal, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.pagination import PageParams, paginate
from app.modules.literature.models import Author
from app.modules.search.models import SearchDocument as D
from app.modules.taxonomy.models import LiteraryPeriod, LiteratureCategory
from app.utils.text import normalize_search

_TAMIL = re.compile("[\u0b80-\u0bff]")
TYPE_WEIGHT = {"work": 0.6, "author": 0.4, "unit": 0.0, "glossary": 0.2}


def detect_language(q: str) -> str:
    has_ta = bool(_TAMIL.search(q))
    has_latin = bool(re.search("[A-Za-z]", q))
    return "mixed" if has_ta and has_latin else "ta" if has_ta else "en"


def _escape_like(s: str) -> str:
    return s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _tsquery(tokens: list[str], mode: str):
    joiner = " | " if mode == "any" else " & "
    return func.to_tsquery("simple", joiner.join(f"'{t}':*" for t in tokens))


async def _filters(session: AsyncSession, *, category: str | None, period: str | None, author: str | None,
                   work_type: str | None, doc_types: list[str] | None, unit_number: str | None, work_slug: str | None) -> list[Any]:
    conds: list[Any] = []
    if category:
        cat_id = (await session.execute(select(LiteratureCategory.id).where(LiteratureCategory.slug == category))).scalar_one_or_none()
        # include sub-categories
        ids = [cat_id] if cat_id else []
        if cat_id:
            ids += list((await session.execute(select(LiteratureCategory.id).where(LiteratureCategory.parent_id == cat_id))).scalars())
        conds.append(D.category_ids.overlap(ids) if ids else literal(False))
    if period:
        pid = (await session.execute(select(LiteraryPeriod.id).where(LiteraryPeriod.slug == period))).scalar_one_or_none()
        conds.append(D.period_id == pid if pid else literal(False))
    if author:
        aid = (await session.execute(select(Author.id).where(Author.slug == author))).scalar_one_or_none()
        conds.append(D.author_ids.contains([aid]) if aid else literal(False))
    if work_type:
        conds.append(D.work_type == work_type)
    if doc_types:
        conds.append(D.doc_type.in_(doc_types))
    if unit_number:
        conds.append(D.unit_number == normalize_search(unit_number))
    if work_slug:
        conds.append(D.slug == work_slug)
    return conds


def _build(q_norm: str, mode: str) -> tuple[Any, Any]:
    tokens = q_norm.split()
    tsq = _tsquery(tokens, mode)
    match = [D.tsv.op("@@")(tsq)]
    if len(q_norm) >= 2:
        match.append(D.search_text.ilike(f"%{_escape_like(q_norm)}%", escape="\\"))
    match.append(literal(q_norm).op("<%")(D.title_norm))
    rank = (
        func.ts_rank_cd(D.tsv, tsq) * 2.0
        + func.word_similarity(q_norm, D.title_norm) * 3.0
        + case((D.title_norm == q_norm, 5.0), else_=0.0)
        + case((D.title_norm.like(_escape_like(q_norm) + "%", escape="\\"), 1.5), else_=0.0)
        + case(*[(D.doc_type == k, v) for k, v in TYPE_WEIGHT.items()], else_=0.0)
    )
    return or_(*match), rank


def _item(row: Any, language: str) -> dict[str, Any]:
    d: D = row[0]
    title, subtitle = d.title, d.subtitle
    if language == "en" and d.extra.get("title_en"):
        title, subtitle = d.extra["title_en"], d.extra.get("title_ta")
    return {"type": d.doc_type, "id": d.ref_id, "title": title, "subtitle": subtitle, "snippet": d.snippet,
            "slug": d.slug, "work_id": d.work_id, "unit_number": d.unit_number, "score": round(float(row[1]), 4),
            "extra": d.extra}


async def search(session: AsyncSession, q: str, p: PageParams, *, language: str = "ta", match: str = "all",
                 sort: str = "relevance", category=None, period=None, author=None, work_type=None,
                 doc_types: list[str] | None = None, unit_number=None, work_slug=None) -> dict[str, Any]:
    q_norm = normalize_search(q)
    if not q_norm:
        return {"items": [], "meta": None, "counts": {}, "query": {"normalized": "", "detected_language": detect_language(q)}}
    await session.execute(select(func.set_config("pg_trgm.word_similarity_threshold", str(get_settings().search_min_similarity), True)))
    where, rank = _build(q_norm, match)
    conds = await _filters(session, category=category, period=period, author=author, work_type=work_type,
                           doc_types=doc_types, unit_number=unit_number, work_slug=work_slug)
    base = select(D, rank.label("score")).where(where, *conds)
    order = [D.title_norm.asc(), D.id] if sort == "title" else [rank.desc(), D.title_norm.asc(), D.id]
    rows, meta = await paginate(session, base.order_by(*order), p, scalars=False)
    counts_stmt = select(D.doc_type, func.count()).where(where, *conds).group_by(D.doc_type)
    counts = {t: n for t, n in (await session.execute(counts_stmt)).all()}
    return {"items": [_item(r, language) for r in rows], "meta": meta, "counts": counts,
            "query": {"normalized": q_norm, "detected_language": detect_language(q)}}


async def suggestions(session: AsyncSession, q: str, limit: int = 10, language: str = "ta") -> list[dict[str, Any]]:
    q_norm = normalize_search(q)
    if len(q_norm) < 1:
        return []
    esc = _escape_like(q_norm)
    stmt = (select(D).where(or_(D.title_norm.like(esc + "%", escape="\\"), D.title_norm.like("% " + esc + "%", escape="\\")))
            .order_by(case((D.title_norm.like(esc + "%", escape="\\"), 0), else_=1),
                      case(*[(D.doc_type == k, i) for i, k in enumerate(["work", "author", "glossary", "unit"])], else_=9),
                      func.length(D.title_norm), D.id).limit(limit))
    out = []
    for d in (await session.execute(stmt)).scalars():
        title = d.extra.get("title_en") if language == "en" and d.extra.get("title_en") else d.title
        out.append({"type": d.doc_type, "id": d.ref_id, "text": title, "slug": d.slug, "work_id": d.work_id})
    return out
