"""Read-side queries for the public API. Every query goes through the visibility predicates below,
so unpublished, archived, soft-deleted or demo content can never be returned."""
import uuid
from typing import Any

from sqlalchemy import and_, exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.modules.content.models import Commentary, Explanation, GlossaryEntry, TextVersion, Translation, UnitGlossary
from app.modules.literature import schemas as ls
from app.modules.literature.models import (
    Author, CollectionWork, LiterarySection, LiteraryCollection, LiteraryUnit, LiteraryWork, WorkAuthor, WorkCategory, WorkGenre,
)
from app.modules.sources.models import ContentCitation, SourceEdition
from app.modules.taxonomy.models import Genre, LiteraryPeriod, LiteratureCategory
from app.utils.schemas import localized

PUB = "published"


def work_public():
    return and_(LiteraryWork.publication_status == PUB, LiteraryWork.deleted_at.is_(None), LiteraryWork.content_origin != "demo")


def unit_public():
    return and_(LiteraryUnit.publication_status == PUB, LiteraryUnit.deleted_at.is_(None), LiteraryUnit.content_origin != "demo")


def pub(model):
    return and_(model.publication_status == PUB, model.content_origin != "demo")


async def get_work(session: AsyncSession, slug: str) -> LiteraryWork:
    w = (await session.execute(select(LiteraryWork).where(LiteraryWork.slug == slug, work_public()))).scalar_one_or_none()
    if w is None:
        raise NotFoundError("Literary work not found")
    return w


async def get_unit(session: AsyncSession, unit_id: uuid.UUID) -> tuple[LiteraryUnit, LiteraryWork]:
    row = (await session.execute(select(LiteraryUnit, LiteraryWork).join(LiteraryWork, LiteraryWork.id == LiteraryUnit.work_id)
                                 .where(LiteraryUnit.id == unit_id, unit_public(), work_public()))).first()
    if row is None:
        raise NotFoundError("Literary unit not found")
    return row[0], row[1]


async def get_section(session: AsyncSession, section_id: uuid.UUID) -> tuple[LiterarySection, LiteraryWork]:
    row = (await session.execute(select(LiterarySection, LiteraryWork).join(LiteraryWork, LiteraryWork.id == LiterarySection.work_id)
                                 .where(LiterarySection.id == section_id, LiterarySection.publication_status == PUB, work_public()))).first()
    if row is None:
        raise NotFoundError("Section not found")
    return row[0], row[1]


async def category_map(session: AsyncSession) -> dict[uuid.UUID, LiteratureCategory]:
    return {c.id: c for c in (await session.execute(select(LiteratureCategory).where(LiteratureCategory.is_active))).scalars()}


async def period_map(session: AsyncSession) -> dict[uuid.UUID, LiteraryPeriod]:
    return {p.id: p for p in (await session.execute(select(LiteraryPeriod))).scalars()}


def list_item(w: LiteraryWork, lang: str, cats: dict, periods: dict) -> ls.WorkListItem:
    title, tl = localized(w.title_ta, w.title_en, lang)
    desc, dl = localized(w.short_description_ta, w.short_description_en, lang)
    period = periods.get(w.literary_period_id)
    return ls.WorkListItem(
        id=w.id, slug=w.slug, title=title, title_language=tl, title_ta=w.title_ta, title_en=w.title_en,
        short_description=desc, short_description_language=dl, work_type=w.work_type, content_status=w.content_status,
        attribution_status=w.attribution_status, verification_status=w.verification_status,
        literary_period_slug=period.slug if period else None,
        category_slugs=[cats[c.category_id].slug for c in w.categories if c.category_id in cats],
        cover_image=w.cover_image, published_at=w.published_at)


def category_ids_expr(cat_ids: list[uuid.UUID]):
    return exists().where(WorkCategory.work_id == LiteraryWork.id, WorkCategory.category_id.in_(cat_ids))


async def category_and_children(session: AsyncSession, slug: str) -> list[uuid.UUID]:
    cat = (await session.execute(select(LiteratureCategory).where(LiteratureCategory.slug == slug))).scalar_one_or_none()
    if cat is None:
        return []
    kids = (await session.execute(select(LiteratureCategory.id).where(LiteratureCategory.parent_id == cat.id))).scalars().all()
    return [cat.id, *kids]


async def _unit_has_sources(session: AsyncSession, unit_id: uuid.UUID) -> bool:
    """True when the unit or any of its *published* content has a linked source edition or a citation (mirrors /units/{id}/sources)."""
    unit = await session.get(LiteraryUnit, unit_id)
    if unit is not None and unit.source_edition_id is not None:
        return True
    if (await session.execute(select(exists().where(ContentCitation.entity_type == "literary_unit", ContentCitation.entity_id == unit_id)))).scalar_one():
        return True
    for model, etype in ((TextVersion, "text_version"), (Translation, "translation"), (Explanation, "explanation"), (Commentary, "commentary")):
        ids = select(model.id).where(model.unit_id == unit_id, pub(model))
        if (await session.execute(select(exists().where(model.unit_id == unit_id, pub(model), model.source_edition_id.is_not(None))))).scalar_one():
            return True
        if (await session.execute(select(exists().where(ContentCitation.entity_type == etype, ContentCitation.entity_id.in_(ids))))).scalar_one():
            return True
    return False


async def unit_availability(session: AsyncSession, unit_id: uuid.UUID) -> ls.Availability:
    async def langs(model, col):
        return sorted((await session.execute(select(col).where(model.unit_id == unit_id, pub(model)).distinct())).scalars())

    has_text = (await session.execute(select(exists().where(TextVersion.unit_id == unit_id, pub(TextVersion))))).scalar_one()
    has_comm = (await session.execute(select(exists().where(Commentary.unit_id == unit_id, pub(Commentary))))).scalar_one()
    has_gloss = (await session.execute(select(exists().where(
        UnitGlossary.unit_id == unit_id, UnitGlossary.glossary_entry_id == GlossaryEntry.id, pub(GlossaryEntry))))).scalar_one()
    has_src = await _unit_has_sources(session, unit_id)
    return ls.Availability(has_original_text=has_text, translation_languages=await langs(Translation, Translation.target_language),
                           explanation_languages=await langs(Explanation, Explanation.language), has_commentary=has_comm,
                           has_glossary=has_gloss, has_sources=has_src)


async def work_availability(session: AsyncSession, work_id: uuid.UUID) -> ls.Availability:
    units = select(LiteraryUnit.id).where(LiteraryUnit.work_id == work_id, unit_public())

    async def any_(model):
        return (await session.execute(select(exists().where(model.unit_id.in_(units), pub(model))))).scalar_one()

    async def langs(model, col):
        return sorted((await session.execute(select(col).where(model.unit_id.in_(units), pub(model)).distinct())).scalars())

    return ls.Availability(
        has_original_text=await any_(TextVersion), translation_languages=await langs(Translation, Translation.target_language),
        explanation_languages=await langs(Explanation, Explanation.language), has_commentary=await any_(Commentary),
        has_glossary=(await session.execute(select(exists().where(UnitGlossary.unit_id.in_(units),
                      UnitGlossary.glossary_entry_id == GlossaryEntry.id, pub(GlossaryEntry))))).scalar_one(),
        has_sources=await _work_has_sources(session, work_id, units))


async def _work_has_sources(session: AsyncSession, work_id: uuid.UUID, units) -> bool:
    if (await session.execute(select(exists().where(ContentCitation.entity_type == "literary_work", ContentCitation.entity_id == work_id)))).scalar_one():
        return True
    for model in (TextVersion, Translation, Explanation, Commentary):
        if (await session.execute(select(exists().where(model.unit_id.in_(units), pub(model), model.source_edition_id.is_not(None))))).scalar_one():
            return True
    return False


def author_out(wa: WorkAuthor) -> ls.WorkAuthorOut:
    a = wa.author if wa.author is not None and wa.author.publication_status == PUB and wa.author.deleted_at is None else None
    return ls.WorkAuthorOut(author_id=a.id if a else None, role=wa.role, attribution_status=wa.attribution_status,
                            confidence_note=wa.confidence_note, author_slug=a.slug if a else None,
                            author_name_ta=a.name_ta if a else None, author_name_en=a.name_en if a else None)


async def work_detail(session: AsyncSession, w: LiteraryWork, lang: str) -> ls.WorkDetail:
    cats, periods = await category_map(session), await period_map(session)
    base = list_item(w, lang, cats, periods)
    period = periods.get(w.literary_period_id)
    genres = (await session.execute(select(Genre).join(WorkGenre, WorkGenre.genre_id == Genre.id).where(WorkGenre.work_id == w.id))).scalars().all()
    colls = (await session.execute(select(LiteraryCollection).join(CollectionWork, CollectionWork.collection_id == LiteraryCollection.id)
                                   .where(CollectionWork.work_id == w.id, pub(LiteraryCollection)))).scalars().all()
    n_units = (await session.execute(select(func.count()).select_from(LiteraryUnit).where(LiteraryUnit.work_id == w.id, unit_public()))).scalar_one()
    n_sec = (await session.execute(select(func.count()).select_from(LiterarySection).where(
        LiterarySection.work_id == w.id, LiterarySection.publication_status == PUB))).scalar_one()
    return ls.WorkDetail(
        **base.model_dump(), alternate_titles=w.alternate_titles, short_description_ta=w.short_description_ta,
        short_description_en=w.short_description_en, detailed_description_ta=w.detailed_description_ta,
        detailed_description_en=w.detailed_description_en, historical_context=w.historical_context,
        original_language=w.original_language, structure_type=w.structure_type,
        period=None if not period else {"slug": period.slug, "name_ta": period.name_ta, "name_en": period.name_en,
                                        "dating_certainty": period.dating_certainty, "dating_notes": period.dating_notes,
                                        "start_year": period.start_year, "end_year": period.end_year},
        categories=[{"slug": cats[c.category_id].slug, "name_ta": cats[c.category_id].name_ta, "name_en": cats[c.category_id].name_en,
                     "is_primary": c.is_primary} for c in w.categories if c.category_id in cats],
        genres=[{"slug": g.slug, "name_ta": g.name_ta, "name_en": g.name_en} for g in genres],
        authors=[author_out(a) for a in w.authors],
        collections=[{"slug": c.slug, "name_ta": c.name_ta, "name_en": c.name_en} for c in colls],
        unit_count=n_units, section_count=n_sec, availability=await work_availability(session, w.id))


async def breadcrumbs(session: AsyncSession, work: LiteraryWork, section_id: uuid.UUID | None) -> list[dict[str, Any]]:
    crumbs: list[dict[str, Any]] = []
    cur = section_id
    while cur:
        s = await session.get(LiterarySection, cur)
        if s is None:
            break
        crumbs.append({"type": "section", "id": str(s.id), "title_ta": s.title_ta, "title_en": s.title_en})
        cur = s.parent_id
    crumbs.append({"type": "work", "id": str(work.id), "slug": work.slug, "title_ta": work.title_ta, "title_en": work.title_en})
    return list(reversed(crumbs))


async def neighbours(session: AsyncSession, unit: LiteraryUnit) -> tuple[uuid.UUID | None, uuid.UUID | None]:
    base = select(LiteraryUnit.id).where(LiteraryUnit.work_id == unit.work_id, LiteraryUnit.section_id.is_(unit.section_id) if unit.section_id is None
                                         else LiteraryUnit.section_id == unit.section_id, unit_public())
    key = (LiteraryUnit.sequence, LiteraryUnit.id)
    from sqlalchemy import tuple_
    prev = (await session.execute(base.where(tuple_(*key) < (unit.sequence, unit.id)).order_by(LiteraryUnit.sequence.desc(), LiteraryUnit.id.desc()).limit(1))).scalar_one_or_none()
    nxt = (await session.execute(base.where(tuple_(*key) > (unit.sequence, unit.id)).order_by(LiteraryUnit.sequence, LiteraryUnit.id).limit(1))).scalar_one_or_none()
    return prev, nxt


async def unit_detail(session: AsyncSession, unit: LiteraryUnit, work: LiteraryWork) -> ls.UnitOut:
    prev, nxt = await neighbours(session, unit)
    return ls.UnitOut(
        id=unit.id, work_id=unit.work_id, work_slug=work.slug, section_id=unit.section_id, sequence=unit.sequence,
        unit_number=unit.unit_number, unit_type=unit.unit_type, title_ta=unit.title_ta, title_en=unit.title_en,
        description_ta=unit.description_ta, description_en=unit.description_en, content_status=unit.content_status,
        verification_status=unit.verification_status, breadcrumbs=await breadcrumbs(session, work, unit.section_id),
        previous_unit_id=prev, next_unit_id=nxt, availability=await unit_availability(session, unit.id))


async def section_counts(session: AsyncSession, section_ids: list[uuid.UUID]) -> tuple[dict, dict]:
    if not section_ids:
        return {}, {}
    kids = dict((await session.execute(select(LiterarySection.parent_id, func.count()).where(
        LiterarySection.parent_id.in_(section_ids), LiterarySection.publication_status == PUB).group_by(LiterarySection.parent_id))).all())
    units = dict((await session.execute(select(LiteraryUnit.section_id, func.count()).where(
        LiteraryUnit.section_id.in_(section_ids), unit_public()).group_by(LiteraryUnit.section_id))).all())
    return kids, units


async def section_outs(session: AsyncSession, sections: list[LiterarySection]) -> list[ls.SectionOut]:
    kids, units = await section_counts(session, [s.id for s in sections])
    return [ls.SectionOut(**{k: getattr(s, k) for k in ls.SectionOut.model_fields if hasattr(s, k)} | {
        "child_section_count": kids.get(s.id, 0), "unit_count": units.get(s.id, 0)}) for s in sections]


async def source_citations(session: AsyncSession, entity_pairs: list[tuple[str, uuid.UUID]]) -> list[dict[str, Any]]:
    out = []
    for etype, eid in entity_pairs:
        rows = (await session.execute(select(ContentCitation, SourceEdition).join(SourceEdition, SourceEdition.id == ContentCitation.source_edition_id)
                                      .where(ContentCitation.entity_type == etype, ContentCitation.entity_id == eid,
                                             SourceEdition.deleted_at.is_(None)))).all()
        for c, s in rows:
            out.append({"entity_type": etype, "entity_id": str(eid), "page_number": c.page_number, "volume": c.volume,
                        "chapter": c.chapter, "poem_number": c.poem_number, "manuscript_identifier": c.manuscript_identifier,
                        "url": c.url, "note": c.note,
                        "source": {"id": str(s.id), "title": s.title, "author_editor": s.author_editor, "publisher": s.publisher,
                                   "publication_year": s.publication_year, "edition_details": s.edition_details, "url": s.url,
                                   "isbn": s.isbn, "copyright_owner": s.copyright_owner, "license_type": s.license_type,
                                   "permission_status": s.permission_status}})
    return out
