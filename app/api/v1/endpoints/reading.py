"""Reading endpoints: sections, units and their text, translations, explanations, commentaries, glossary, sources."""
import uuid
from typing import Annotated

from fastapi import APIRouter, Query
from sqlalchemy import select

from app.core.exceptions import NotFoundError
from app.core.pagination import Pager, paginate
from app.core.responses import ERROR_RESPONSES, Envelope, ok
from app.modules.auth.dependencies import Session
from app.modules.content import schemas as cs
from app.modules.content.models import Commentary, Explanation, GlossaryEntry, TextVersion, Translation, UnitGlossary
from app.modules.literature import public_service as ps
from app.modules.literature import schemas as ls
from app.modules.literature.models import LiterarySection, LiteraryUnit
from app.modules.sources.models import SourceEdition

router = APIRouter(tags=["Reading"], responses=ERROR_RESPONSES)


@router.get("/sections/{section_id}", response_model=Envelope[dict])
async def section_detail(section_id: uuid.UUID, session: Session):
    s, work = await ps.get_section(session, section_id)
    out = (await ps.section_outs(session, [s]))[0]
    return ok({**out.model_dump(), "work_slug": work.slug, "breadcrumbs": await ps.breadcrumbs(session, work, s.id)}, "Section retrieved")


@router.get("/sections/{section_id}/contents", response_model=Envelope[dict])
async def section_contents(section_id: uuid.UUID, session: Session, pager: Pager):
    s, _ = await ps.get_section(session, section_id)
    kids = (await session.execute(select(LiterarySection).where(LiterarySection.parent_id == s.id, LiterarySection.publication_status == "published")
                                  .order_by(LiterarySection.sequence, LiterarySection.id))).scalars().all()
    units, meta = await paginate(session, select(LiteraryUnit).where(LiteraryUnit.section_id == s.id, ps.unit_public())
                                 .order_by(LiteraryUnit.sequence, LiteraryUnit.id), pager)
    return ok({"sections": [k.model_dump() for k in await ps.section_outs(session, list(kids))],
               "units": [ls.UnitOut.model_validate(u).model_dump(exclude={"breadcrumbs", "availability", "work_slug"}) for u in units]},
              "Section contents retrieved", meta)


@router.get("/units/{unit_id}", response_model=Envelope[ls.UnitOut], summary="Unit metadata with explicit availability flags")
async def unit_detail(unit_id: uuid.UUID, session: Session):
    unit, work = await ps.get_unit(session, unit_id)
    return ok(await ps.unit_detail(session, unit, work), "Unit retrieved")


@router.get("/units/{unit_id}/text", response_model=Envelope[dict],
            summary="Original and normalized text (separate fields) for one edition",
            description="Without `version`, the primary published edition is returned. An explicitly requested version that is "
                        "unavailable returns 404 — nothing is silently substituted. `original_text` is the exact stored transcription.")
async def unit_text(unit_id: uuid.UUID, session: Session, version: Annotated[uuid.UUID | None, Query(description="text_version id")] = None):
    unit, _ = await ps.get_unit(session, unit_id)
    versions = (await session.execute(select(TextVersion).where(TextVersion.unit_id == unit.id, ps.pub(TextVersion))
                                      .order_by(TextVersion.is_primary.desc(), TextVersion.version_number, TextVersion.id))).scalars().all()
    listing = [{"id": v.id, "version_name": v.version_name, "edition_name": v.edition_name, "version_type": v.version_type,
                "version_number": v.version_number, "is_primary": v.is_primary, "has_normalized_text": bool(v.normalized_text)} for v in versions]
    selected = None
    if version is not None:
        selected = next((v for v in versions if v.id == version), None)
        if selected is None:
            raise NotFoundError("The requested text version is not available")
    elif versions:
        selected = versions[0]
    return ok({"unit_id": unit.id, "available": selected is not None, "versions": listing,
               "selected": cs.TextVersionOut.model_validate(selected).model_dump() if selected else None},
              "Text retrieved" if selected else "No published text is available for this unit")


@router.get("/units/{unit_id}/translations", response_model=Envelope[dict])
async def unit_translations(unit_id: uuid.UUID, session: Session, language: Annotated[str | None, Query(pattern="^(ta|en)$")] = None,
                            translation_id: uuid.UUID | None = None):
    unit, _ = await ps.get_unit(session, unit_id)
    stmt = select(Translation).where(Translation.unit_id == unit.id, ps.pub(Translation))
    if language:
        stmt = stmt.where(Translation.target_language == language)
    if translation_id:
        stmt = stmt.where(Translation.id == translation_id)
    rows = (await session.execute(stmt.order_by(Translation.target_language, Translation.version_number, Translation.id))).scalars().all()
    if translation_id and not rows:
        raise NotFoundError("The requested translation is not available")
    return ok({"unit_id": unit.id, "available": bool(rows), "requested_language": language,
               "items": [cs.TranslationOut.model_validate(r).model_dump() for r in rows]}, "Translations retrieved")


@router.get("/units/{unit_id}/explanations", response_model=Envelope[dict])
async def unit_explanations(unit_id: uuid.UUID, session: Session, language: Annotated[str | None, Query(pattern="^(ta|en)$")] = None,
                            level: Annotated[str | None, Query(pattern="^(simple|detailed)$")] = None):
    unit, _ = await ps.get_unit(session, unit_id)
    stmt = select(Explanation).where(Explanation.unit_id == unit.id, ps.pub(Explanation))
    if language:
        stmt = stmt.where(Explanation.language == language)
    if level:
        stmt = stmt.where(Explanation.level == level)
    rows = (await session.execute(stmt.order_by(Explanation.language, Explanation.level, Explanation.version_number))).scalars().all()
    return ok({"unit_id": unit.id, "available": bool(rows), "requested_language": language, "requested_level": level,
               "items": [cs.ExplanationOut.model_validate(r).model_dump() for r in rows]}, "Explanations retrieved")


@router.get("/units/{unit_id}/commentaries", response_model=Envelope[dict])
async def unit_commentaries(unit_id: uuid.UUID, session: Session, language: Annotated[str | None, Query(pattern="^(ta|en)$")] = None):
    unit, _ = await ps.get_unit(session, unit_id)
    stmt = select(Commentary).where(Commentary.unit_id == unit.id, ps.pub(Commentary))
    if language:
        stmt = stmt.where(Commentary.language == language)
    rows = (await session.execute(stmt.order_by(Commentary.commentator_name, Commentary.version_number))).scalars().all()
    return ok({"unit_id": unit.id, "available": bool(rows), "items": [cs.CommentaryOut.model_validate(r).model_dump() for r in rows]},
              "Commentaries retrieved")


@router.get("/units/{unit_id}/glossary", response_model=Envelope[dict])
async def unit_glossary(unit_id: uuid.UUID, session: Session):
    unit, _ = await ps.get_unit(session, unit_id)
    rows = (await session.execute(select(UnitGlossary, GlossaryEntry).join(GlossaryEntry, GlossaryEntry.id == UnitGlossary.glossary_entry_id)
                                  .where(UnitGlossary.unit_id == unit.id, ps.pub(GlossaryEntry))
                                  .order_by(UnitGlossary.position, GlossaryEntry.word_normalized))).all()
    items = [cs.GlossaryOut(id=e.id, word=e.word, meaning_en=e.meaning_en, meaning_ta_simple=e.meaning_ta_simple,
                            part_of_speech=e.part_of_speech, verification_status=e.verification_status,
                            contextual_meaning_en=l.contextual_meaning_en, contextual_meaning_ta=l.contextual_meaning_ta,
                            position=l.position).model_dump() for l, e in rows]
    return ok({"unit_id": unit.id, "available": bool(items), "items": items}, "Glossary retrieved")


@router.get("/units/{unit_id}/sources", response_model=Envelope[dict], summary="Provenance: citations and linked source editions for the unit and its published content")
async def unit_sources(unit_id: uuid.UUID, session: Session):
    unit, _ = await ps.get_unit(session, unit_id)
    pairs = [("literary_unit", unit.id)]
    linked: list[tuple[str, uuid.UUID, uuid.UUID | None]] = [("literary_unit", unit.id, unit.source_edition_id)]
    for model, etype in ((TextVersion, "text_version"), (Translation, "translation"), (Explanation, "explanation"), (Commentary, "commentary")):
        for obj in (await session.execute(select(model).where(model.unit_id == unit.id, ps.pub(model)))).scalars():
            pairs.append((etype, obj.id))
            linked.append((etype, obj.id, obj.source_edition_id))
    items = await ps.source_citations(session, pairs)
    cited = {(i["entity_type"], i["entity_id"], i["source"]["id"]) for i in items}
    for etype, eid, sid in linked:  # sources linked directly on the record (without page-level citation)
        if sid is not None and (etype, str(eid), str(sid)) not in cited:
            src = await session.get(SourceEdition, sid)
            if src is not None and src.deleted_at is None:
                items.append({"entity_type": etype, "entity_id": str(eid), "page_number": None, "volume": None, "chapter": None,
                              "poem_number": None, "manuscript_identifier": None, "url": None, "note": None,
                              "source": {"id": str(src.id), "title": src.title, "author_editor": src.author_editor, "publisher": src.publisher,
                                         "publication_year": src.publication_year, "edition_details": src.edition_details, "url": src.url,
                                         "isbn": src.isbn, "copyright_owner": src.copyright_owner, "license_type": src.license_type,
                                         "permission_status": src.permission_status}})
    return ok({"unit_id": unit.id, "available": bool(items), "items": items}, "Sources retrieved")


@router.get("/units/{unit_id}/related", response_model=Envelope[list[dict]], summary="Neighbouring units in the same section")
async def unit_related(unit_id: uuid.UUID, session: Session, limit: Annotated[int, Query(ge=1, le=20)] = 6):
    unit, _ = await ps.get_unit(session, unit_id)
    base = select(LiteraryUnit).where(LiteraryUnit.work_id == unit.work_id, ps.unit_public(), LiteraryUnit.id != unit.id)
    base = base.where(LiteraryUnit.section_id.is_(None)) if unit.section_id is None else base.where(LiteraryUnit.section_id == unit.section_id)
    rows = (await session.execute(base.order_by(func_abs(LiteraryUnit.sequence - unit.sequence), LiteraryUnit.id).limit(limit))).scalars().all()
    return ok([{"id": u.id, "unit_number": u.unit_number, "sequence": u.sequence, "title_ta": u.title_ta, "title_en": u.title_en} for u in rows],
              "Related units retrieved")


def func_abs(expr):
    from sqlalchemy import func
    return func.abs(expr)
