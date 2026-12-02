"""Builds the published-only search index. Normalized text is used for matching only; display fields keep the
original text untouched."""
import uuid
from typing import Any

from sqlalchemy import delete, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import PublicationStatus
from app.modules.content.models import GlossaryEntry, TextVersion, Translation
from app.modules.literature.models import Author, LiterarySection, LiteraryUnit, LiteraryWork, WorkAuthor
from app.modules.search.models import SearchDocument
from app.utils.text import normalize_search

PUBLISHED = PublicationStatus.PUBLISHED.value


def _is_public(obj: Any) -> bool:
    return obj is not None and obj.publication_status == PUBLISHED and getattr(obj, "deleted_at", None) is None \
        and getattr(obj, "content_origin", "editorial") != "demo"


def _snip(text: str | None, n: int = 200) -> str | None:
    return text[:n] if text else None


async def _work_meta(session: AsyncSession, work: LiteraryWork) -> tuple[list[uuid.UUID], list[uuid.UUID], list[str]]:
    cat_ids = [c.category_id for c in work.categories]
    rows = (await session.execute(
        select(Author).join(WorkAuthor, WorkAuthor.author_id == Author.id).where(WorkAuthor.work_id == work.id))).scalars().all()
    visible = [a for a in rows if _is_public(a)]
    names = [n for a in visible for n in [a.name_ta, a.name_en, *a.alternate_names] if n]
    return cat_ids, [a.id for a in visible], names


def _work_doc(work: LiteraryWork, cat_ids, author_ids, author_names) -> dict:
    titles = [work.title_ta, work.title_en, *work.alternate_titles]
    title_norm = normalize_search(" ".join(t for t in titles if t))
    body = " ".join(x for x in [work.short_description_ta, work.short_description_en, *author_names] if x)
    return dict(
        doc_type="work", ref_id=work.id, work_id=work.id, slug=work.slug, title=work.title_ta, subtitle=work.title_en,
        snippet=_snip(work.short_description_ta or work.short_description_en), title_norm=title_norm,
        search_text=(title_norm + " " + normalize_search(body)).strip(), category_ids=cat_ids, author_ids=author_ids,
        period_id=work.literary_period_id, work_type=work.work_type, language="mixed" if work.title_en else "ta",
        extra={"title_ta": work.title_ta, "title_en": work.title_en, "content_status": work.content_status})


def _unit_doc(work: LiteraryWork, unit: LiteraryUnit, version: TextVersion | None, translations: list[Translation],
              cat_ids, author_ids) -> dict:
    heads = [work.title_ta, work.title_en, unit.unit_number, unit.title_ta, unit.title_en]
    title_norm = normalize_search(" ".join(h for h in heads if h))
    body_parts = [version.original_text, version.normalized_text] if version else []
    body_parts += [t.text for t in translations]
    title = unit.title_ta or f"{work.title_ta} {unit.unit_number or ''}".strip()
    return dict(
        doc_type="unit", ref_id=unit.id, work_id=work.id, slug=work.slug, title=title, subtitle=work.title_ta,
        snippet=_snip(version.original_text) if version else None, unit_number=unit.unit_number, title_norm=title_norm,
        search_text=(title_norm + " " + normalize_search(" ".join(p for p in body_parts if p))).strip(),
        category_ids=cat_ids, author_ids=author_ids, period_id=work.literary_period_id, work_type=work.work_type,
        language="mixed" if translations else "ta",
        extra={"unit_id": str(unit.id), "section_id": str(unit.section_id) if unit.section_id else None,
               "title_ta": title, "title_en": unit.title_en, "work_title_en": work.title_en})


async def _unit_inputs(session: AsyncSession, unit_ids: list[uuid.UUID]):
    versions: dict[uuid.UUID, TextVersion] = {}
    if unit_ids:
        rows = (await session.execute(select(TextVersion).where(
            TextVersion.unit_id.in_(unit_ids), TextVersion.publication_status == PUBLISHED, TextVersion.content_origin != "demo")
            .order_by(TextVersion.is_primary.asc(), TextVersion.version_number.desc()))).scalars().all()
        for v in rows:  # later rows win: primary last, then lowest version number
            versions[v.unit_id] = v
    translations: dict[uuid.UUID, list[Translation]] = {}
    if unit_ids:
        for t in (await session.execute(select(Translation).where(
                Translation.unit_id.in_(unit_ids), Translation.publication_status == PUBLISHED))).scalars():
            translations.setdefault(t.unit_id, []).append(t)
    return versions, translations


async def reindex_work(session: AsyncSession, work_id: uuid.UUID) -> None:
    await session.execute(delete(SearchDocument).where(SearchDocument.work_id == work_id))
    work = await session.get(LiteraryWork, work_id)
    if not _is_public(work):
        return
    cat_ids, author_ids, names = await _work_meta(session, work)
    docs = [_work_doc(work, cat_ids, author_ids, names)]
    units = (await session.execute(select(LiteraryUnit).where(
        LiteraryUnit.work_id == work_id, LiteraryUnit.publication_status == PUBLISHED, LiteraryUnit.deleted_at.is_(None),
        LiteraryUnit.content_origin != "demo"))).scalars().all()
    versions, translations = await _unit_inputs(session, [u.id for u in units])
    docs += [_unit_doc(work, u, versions.get(u.id), translations.get(u.id, []), cat_ids, author_ids) for u in units]
    for i in range(0, len(docs), 500):
        await session.execute(insert(SearchDocument), docs[i:i + 500])


async def reindex_unit(session: AsyncSession, unit_id: uuid.UUID) -> None:
    await session.execute(delete(SearchDocument).where(SearchDocument.doc_type == "unit", SearchDocument.ref_id == unit_id))
    unit = await session.get(LiteraryUnit, unit_id)
    if not _is_public(unit):
        return
    work = await session.get(LiteraryWork, unit.work_id)
    if not _is_public(work):
        return
    cat_ids, author_ids, _ = await _work_meta(session, work)
    versions, translations = await _unit_inputs(session, [unit.id])
    await session.execute(insert(SearchDocument), [_unit_doc(work, unit, versions.get(unit.id), translations.get(unit.id, []), cat_ids, author_ids)])


async def reindex_author(session: AsyncSession, author_id: uuid.UUID) -> None:
    await session.execute(delete(SearchDocument).where(SearchDocument.doc_type == "author", SearchDocument.ref_id == author_id))
    author = await session.get(Author, author_id)
    if _is_public(author):
        names = normalize_search(" ".join(n for n in [author.name_ta, author.name_en, *author.alternate_names] if n))
        await session.execute(insert(SearchDocument), [dict(
            doc_type="author", ref_id=author.id, slug=author.slug, title=author.name_ta, subtitle=author.name_en,
            snippet=_snip(author.biography_ta or author.biography_en), title_norm=names,
            search_text=(names + " " + normalize_search(" ".join(x for x in [author.biography_ta, author.biography_en] if x))).strip(),
            period_id=author.period_id, language="mixed" if author.name_en else "ta", category_ids=[], author_ids=[author.id],
            extra={"title_ta": author.name_ta, "title_en": author.name_en})])
    work_ids = (await session.execute(select(WorkAuthor.work_id).where(WorkAuthor.author_id == author_id))).scalars().all()
    for wid in set(work_ids):  # author names are part of work documents
        await reindex_work(session, wid)


async def reindex_glossary(session: AsyncSession, entry_id: uuid.UUID) -> None:
    await session.execute(delete(SearchDocument).where(SearchDocument.doc_type == "glossary", SearchDocument.ref_id == entry_id))
    e = await session.get(GlossaryEntry, entry_id)
    if _is_public(e):
        word = normalize_search(e.word)
        await session.execute(insert(SearchDocument), [dict(
            doc_type="glossary", ref_id=e.id, title=e.word, subtitle=e.meaning_en or e.meaning_ta_simple,
            snippet=_snip(e.meaning_ta_simple or e.meaning_en), title_norm=word,
            search_text=(word + " " + normalize_search(" ".join(x for x in [e.meaning_en, e.meaning_ta_simple] if x))).strip(),
            language="mixed", category_ids=[], author_ids=[], extra={"entry_id": str(e.id)})])


async def on_content_changed(session: AsyncSession, entity_type: str, obj: Any) -> None:
    if entity_type == "literary_work":
        await reindex_work(session, obj.id)
    elif entity_type == "literary_unit":
        await reindex_unit(session, obj.id)
    elif entity_type in ("text_version", "translation"):
        await reindex_unit(session, obj.unit_id)
    elif entity_type == "author":
        await reindex_author(session, obj.id)
    elif entity_type == "glossary_entry":
        await reindex_glossary(session, obj.id)


async def reindex_all(session: AsyncSession) -> dict[str, int]:
    """Rebuilds the whole index from scratch (maintenance command)."""
    await session.execute(delete(SearchDocument))
    for (wid,) in (await session.execute(select(LiteraryWork.id))).all():
        await reindex_work(session, wid)
    for (aid,) in (await session.execute(select(Author.id))).all():
        await reindex_author(session, aid)
    for (gid,) in (await session.execute(select(GlossaryEntry.id))).all():
        await reindex_glossary(session, gid)
    await session.commit()
    from sqlalchemy import func
    rows = (await session.execute(select(SearchDocument.doc_type, func.count()).group_by(SearchDocument.doc_type))).all()
    return {t: n for t, n in rows}
