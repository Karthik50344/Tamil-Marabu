"""Admin resources for taxonomy, literature, content editions, sources and daily poems."""
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.crud import Crud, build_crud_router, require_refs
from app.core.constants import ContentEntity as CE
from app.core.exceptions import ConflictError, NotFoundError, ValidationFailedError
from app.core.responses import ERROR_RESPONSES, Envelope, ok
from app.modules.audit.service import record_audit
from app.modules.auth.dependencies import Session, require_permission
from app.modules.auth.models import User
from app.modules.content import schemas as cs
from app.modules.content.models import Commentary, Explanation, GlossaryEntry, TextVersion, Translation, UnitGlossary
from app.modules.daily_poems import schemas as ds
from app.modules.daily_poems.models import DailyPoem
from app.modules.literature import schemas as ls
from app.modules.literature.models import (
    Author, CollectionWork, LiterarySection, LiteraryCollection, LiteraryUnit, LiteraryWork, WorkAuthor, WorkCategory, WorkGenre,
)
from app.modules.review.registry import ENTITIES
from app.modules.sources import schemas as ss
from app.modules.sources.models import ContentCitation, SourceEdition
from app.modules.taxonomy import schemas as ts
from app.modules.taxonomy.models import Genre, LiteraryPeriod, LiteratureCategory
from app.utils.text import normalize_search, sha256_text

router = APIRouter(prefix="/admin")


def _perms(read="literature.read", create="literature.create", update="literature.update", delete="literature.delete"):
    return {"read": read, "create": create, "update": update, "delete": delete}


TAX = _perms(create="taxonomy.manage", update="taxonomy.manage", delete="taxonomy.manage")

# ------------------------------------------------------------------ taxonomy
async def _prep_category(session, data, user, obj):
    pid = data.get("parent_id")
    if pid is not None:
        await require_refs(session, [(LiteratureCategory, pid, "parent_id")])
        cur, seen = pid, set()
        while cur and cur not in seen:  # reject cycles
            if obj is not None and cur == obj.id:
                raise ValidationFailedError("A category cannot be its own ancestor", details=["parent_id"])
            seen.add(cur)
            parent = await session.get(LiteratureCategory, cur)
            cur = parent.parent_id if parent else None


router.include_router(build_crud_router(Crud(
    "categories", LiteratureCategory, ts.CategoryCreate, ts.CategoryUpdate, ts.CategoryAdminOut, TAX, "Admin · Taxonomy",
    filters={"parent_id": LiteratureCategory.parent_id}, search=[LiteratureCategory.name_en, LiteratureCategory.name_ta, LiteratureCategory.slug],
    order=[LiteratureCategory.sort_order, LiteratureCategory.name_en], prepare=_prep_category, label="Category")))
router.include_router(build_crud_router(Crud(
    "periods", LiteraryPeriod, ts.PeriodCreate, ts.PeriodUpdate, ts.PeriodOut, TAX, "Admin · Taxonomy",
    search=[LiteraryPeriod.name_en, LiteraryPeriod.name_ta], order=[LiteraryPeriod.sort_order, LiteraryPeriod.name_en], label="Period")))
router.include_router(build_crud_router(Crud(
    "genres", Genre, ts.GenreCreate, ts.GenreUpdate, ts.GenreOut, TAX, "Admin · Taxonomy",
    search=[Genre.name_en, Genre.name_ta], order=[Genre.name_en], label="Genre")))

# ------------------------------------------------------------------ authors
router.include_router(build_crud_router(Crud(
    "authors", Author, ls.AuthorCreate, ls.AuthorUpdate, ls.AuthorAdminOut,
    _perms(create="author.manage", update="author.manage", delete="author.manage"), "Admin · Authors",
    entity_type=CE.AUTHOR.value, soft_delete=True, search=[Author.name_en, Author.name_ta, Author.slug],
    order=[Author.name_en], label="Author",
    prepare=lambda s, d, u, o: require_refs(s, [(LiteraryPeriod, d.get("period_id"), "period_id")]))))

# ------------------------------------------------------------------ works
async def _prep_work(session, data, user, obj):
    await require_refs(session, [(LiteraryPeriod, data.get("literary_period_id"), "literary_period_id")])
    for key, model in (("category_ids", LiteratureCategory), ("genre_ids", Genre)):
        await require_refs(session, [(model, i, key) for i in data.get(key) or []])
    await require_refs(session, [(Author, a.get("author_id"), "authors.author_id") for a in data.get("authors") or []])
    prim = data.get("primary_category_id")
    if prim and prim not in (data.get("category_ids") or []):
        raise ValidationFailedError("primary_category_id must be one of category_ids", details=["primary_category_id"])


async def _save_work_relations(session: AsyncSession, obj: LiteraryWork, body, user, created: bool):
    sent = body.model_fields_set
    if "category_ids" in sent or "primary_category_id" in sent:
        await session.execute(delete(WorkCategory).where(WorkCategory.work_id == obj.id))
        ids = list(dict.fromkeys(body.category_ids or []))
        for i, cid in enumerate(ids):
            session.add(WorkCategory(work_id=obj.id, category_id=cid, is_primary=(cid == body.primary_category_id) if body.primary_category_id else i == 0))
    if "genre_ids" in sent:
        await session.execute(delete(WorkGenre).where(WorkGenre.work_id == obj.id))
        for gid in dict.fromkeys(body.genre_ids or []):
            session.add(WorkGenre(work_id=obj.id, genre_id=gid))
    if "authors" in sent:
        await session.execute(delete(WorkAuthor).where(WorkAuthor.work_id == obj.id))
        for a in body.authors or []:
            session.add(WorkAuthor(work_id=obj.id, author_id=a.author_id, role=a.role,
                                   attribution_status=a.attribution_status, confidence_note=a.confidence_note))
    await session.flush()
    await session.refresh(obj, ["categories", "authors", "genres"])


def work_admin_out(w: LiteraryWork) -> ls.WorkAdminOut:
    out = ls.WorkAdminOut.model_validate(w)
    out.category_ids = [c.category_id for c in w.categories]
    out.genre_ids = [g.genre_id for g in w.genres]
    out.authors = [ls.WorkAuthorOut(author_id=a.author_id, role=a.role, attribution_status=a.attribution_status,
                                    confidence_note=a.confidence_note, author_slug=a.author.slug if a.author else None,
                                    author_name_ta=a.author.name_ta if a.author else None,
                                    author_name_en=a.author.name_en if a.author else None) for a in w.authors]
    return out


router.include_router(build_crud_router(Crud(
    "literature", LiteraryWork, ls.WorkCreate, ls.WorkUpdate, ls.WorkAdminOut, _perms(), "Admin · Literature",
    entity_type=CE.LITERARY_WORK.value, soft_delete=True, label="Literary work",
    filters={"work_type": LiteraryWork.work_type, "content_status": LiteraryWork.content_status,
             "verification_status": LiteraryWork.verification_status, "literary_period_id": LiteraryWork.literary_period_id,
             "attribution_status": LiteraryWork.attribution_status, "is_featured": LiteraryWork.is_featured},
    search=[LiteraryWork.title_en, LiteraryWork.title_ta, LiteraryWork.slug], order=[LiteraryWork.created_at.desc()],
    prepare=_prep_work, after_save=_save_work_relations, to_out=work_admin_out)))

# ------------------------------------------------------------------ collections
async def _prep_collection(session, data, user, obj):
    await require_refs(session, [(LiteratureCategory, data.get("category_id"), "category_id")])
    if data.get("publication_status") == "published" and user.permission_codes.isdisjoint({"taxonomy.manage"}):
        raise ConflictError("Not allowed")


router.include_router(build_crud_router(Crud(
    "collections", LiteraryCollection, ls.CollectionCreate, ls.CollectionUpdate, ls.CollectionOut, TAX, "Admin · Collections",
    filters={"category_id": LiteraryCollection.category_id}, search=[LiteraryCollection.name_en, LiteraryCollection.name_ta],
    order=[LiteraryCollection.sort_order, LiteraryCollection.name_en], prepare=_prep_collection, label="Collection")))


@router.put("/collections/{collection_id}/works", response_model=Envelope[list[ls.CollectionWorkIn]], tags=["Admin · Collections"],
            responses=ERROR_RESPONSES, summary="Replace the ordered list of works in a collection")
async def set_collection_works(collection_id: uuid.UUID, body: ls.CollectionWorksIn, session: Session,
                               user: Annotated[User, Depends(require_permission("taxonomy.manage"))]):
    col = await session.get(LiteraryCollection, collection_id)
    if col is None:
        raise NotFoundError("Collection not found")
    ids = [w.work_id for w in body.works]
    if len(set(ids)) != len(ids):
        raise ValidationFailedError("Duplicate works in list")
    found = set((await session.execute(select(LiteraryWork.id).where(LiteraryWork.id.in_(ids)))).scalars())
    if found != set(ids):
        raise ValidationFailedError("Some works do not exist", details=[str(i) for i in set(ids) - found])
    await session.execute(delete(CollectionWork).where(CollectionWork.collection_id == collection_id))
    for w in body.works:
        session.add(CollectionWork(collection_id=collection_id, work_id=w.work_id, sequence=w.sequence))
    await record_audit(session, user.id, "collections.set_works", "literary_collection", collection_id, after={"works": [str(i) for i in ids]})
    await session.commit()
    return ok(body.works, "Collection works updated")


# ------------------------------------------------------------------ sections & units
async def _prep_section(session, data, user, obj):
    if obj is not None and "work_id" in data and data["work_id"] != obj.work_id:
        raise ValidationFailedError("work_id cannot be changed", details=["work_id"])
    work_id = data.get("work_id") or (obj.work_id if obj else None)
    await require_refs(session, [(LiteraryWork, work_id, "work_id"), (SourceEdition, data.get("source_edition_id"), "source_edition_id")])
    pid = data.get("parent_id")
    if pid:
        parent = await session.get(LiterarySection, pid)
        if parent is None or parent.work_id != work_id:
            raise ValidationFailedError("Parent section must exist in the same work", details=["parent_id"])
        cur = parent
        while cur is not None:
            if obj is not None and cur.id == obj.id:
                raise ValidationFailedError("A section cannot be its own ancestor", details=["parent_id"])
            cur = await session.get(LiterarySection, cur.parent_id) if cur.parent_id else None


router.include_router(build_crud_router(Crud(
    "sections", LiterarySection, ls.SectionCreate, ls.SectionUpdate, ls.SectionAdminOut, _perms(), "Admin · Structure",
    entity_type=CE.LITERARY_SECTION.value, filters={"work_id": LiterarySection.work_id, "parent_id": LiterarySection.parent_id},
    search=[LiterarySection.title_en, LiterarySection.title_ta], order=[LiterarySection.work_id, LiterarySection.sequence],
    prepare=_prep_section, label="Section")))


async def _prep_unit(session, data, user, obj):
    if obj is not None and "work_id" in data and data["work_id"] != obj.work_id:
        raise ValidationFailedError("work_id cannot be changed", details=["work_id"])
    work_id = data.get("work_id") or (obj.work_id if obj else None)
    await require_refs(session, [(LiteraryWork, work_id, "work_id"), (SourceEdition, data.get("source_edition_id"), "source_edition_id")])
    sid = data.get("section_id")
    if sid:
        section = await session.get(LiterarySection, sid)
        if section is None or section.work_id != work_id:
            raise ValidationFailedError("Section must exist in the same work", details=["section_id"])


router.include_router(build_crud_router(Crud(
    "units", LiteraryUnit, ls.UnitCreate, ls.UnitUpdate, ls.UnitAdminOut, _perms(), "Admin · Structure",
    entity_type=CE.LITERARY_UNIT.value, soft_delete=True,
    filters={"work_id": LiteraryUnit.work_id, "section_id": LiteraryUnit.section_id, "unit_number": LiteraryUnit.unit_number},
    search=[LiteraryUnit.title_en, LiteraryUnit.title_ta, LiteraryUnit.unit_number],
    order=[LiteraryUnit.work_id, LiteraryUnit.sequence], prepare=_prep_unit, label="Literary unit")))

# ------------------------------------------------------------------ text editions & translations etc.
async def _unit_child_refs(session: AsyncSession, data: dict, obj) -> uuid.UUID:
    if obj is not None and "unit_id" in data and data["unit_id"] != obj.unit_id:
        raise ValidationFailedError("unit_id cannot be changed", details=["unit_id"])
    unit_id = data.get("unit_id") or obj.unit_id
    unit = await session.get(LiteraryUnit, unit_id)
    if unit is None or unit.deleted_at is not None:
        raise ValidationFailedError("Literary unit does not exist", details=["unit_id"])
    refs = [(SourceEdition, data.get("source_edition_id"), "source_edition_id")]
    for k in ("editor_author_id", "translator_author_id", "author_id", "commentator_author_id"):
        refs.append((Author, data.get(k), k))
    await require_refs(session, refs)
    return unit_id


async def _prep_text_version(session, data, user, obj):
    unit_id = await _unit_child_refs(session, data, obj)
    if obj is None:
        data["original_text_sha256"] = sha256_text(data["original_text"])  # exact text, never normalized
    sup = data.get("supersedes_id")
    if sup:
        prev = await session.get(TextVersion, sup)
        if prev is None or prev.unit_id != unit_id:
            raise ValidationFailedError("supersedes_id must be a version of the same unit", details=["supersedes_id"])
    if data.get("is_primary"):
        await session.execute(update(TextVersion).where(TextVersion.unit_id == unit_id, TextVersion.is_primary.is_(True))
                              .values(is_primary=False))


async def _prep_translation(session, data, user, obj):
    unit_id = await _unit_child_refs(session, data, obj)
    tv = data.get("text_version_id")
    if tv:
        v = await session.get(TextVersion, tv)
        if v is None or v.unit_id != unit_id:
            raise ValidationFailedError("text_version_id must belong to the same unit", details=["text_version_id"])


async def _prep_glossary(session, data, user, obj):
    await require_refs(session, [(SourceEdition, data.get("source_edition_id"), "source_edition_id")])
    if "word" in data:
        data["word_normalized"] = normalize_search(data["word"])
    if obj is None and not (data.get("meaning_en") or data.get("meaning_ta_simple")):
        raise ValidationFailedError("Provide meaning_en or meaning_ta_simple", details=["meaning_en", "meaning_ta_simple"])


router.include_router(build_crud_router(Crud(
    "text-versions", TextVersion, cs.TextVersionCreate, cs.TextVersionUpdate, cs.TextVersionAdminOut,
    _perms("literature.read", "text.create", "text.update", "text.update"), "Admin · Text editions",
    entity_type=CE.TEXT_VERSION.value, filters={"unit_id": TextVersion.unit_id, "version_type": TextVersion.version_type},
    order=[TextVersion.unit_id, TextVersion.version_number], prepare=_prep_text_version, label="Text version")))
router.include_router(build_crud_router(Crud(
    "translations", Translation, cs.TranslationCreate, cs.TranslationUpdate, cs.TranslationAdminOut,
    _perms("literature.read", "translation.create", "translation.update", "translation.update"), "Admin · Translations",
    entity_type=CE.TRANSLATION.value, filters={"unit_id": Translation.unit_id, "target_language": Translation.target_language},
    prepare=_prep_translation, label="Translation")))
router.include_router(build_crud_router(Crud(
    "explanations", Explanation, cs.ExplanationCreate, cs.ExplanationUpdate, cs.ExplanationAdminOut,
    _perms("literature.read", "explanation.create", "explanation.update", "explanation.update"), "Admin · Explanations",
    entity_type=CE.EXPLANATION.value, filters={"unit_id": Explanation.unit_id, "language": Explanation.language, "level": Explanation.level},
    prepare=lambda s, d, u, o: _unit_child_refs(s, d, o), label="Explanation")))
router.include_router(build_crud_router(Crud(
    "commentaries", Commentary, cs.CommentaryCreate, cs.CommentaryUpdate, cs.CommentaryAdminOut,
    _perms("literature.read", "commentary.create", "commentary.update", "commentary.update"), "Admin · Commentaries",
    entity_type=CE.COMMENTARY.value, filters={"unit_id": Commentary.unit_id, "language": Commentary.language},
    prepare=lambda s, d, u, o: _unit_child_refs(s, d, o), label="Commentary")))
GLOSS = _perms("literature.read", "glossary.manage", "glossary.manage", "glossary.manage")
router.include_router(build_crud_router(Crud(
    "glossary-entries", GlossaryEntry, cs.GlossaryCreate, cs.GlossaryUpdate, cs.GlossaryAdminOut, GLOSS, "Admin · Glossary",
    entity_type=CE.GLOSSARY_ENTRY.value, search=[GlossaryEntry.word, GlossaryEntry.meaning_en], order=[GlossaryEntry.word_normalized],
    prepare=_prep_glossary, label="Glossary entry")))


@router.post("/unit-glossary", response_model=Envelope[cs.UnitGlossaryOut], status_code=201, tags=["Admin · Glossary"],
             responses=ERROR_RESPONSES, summary="Link a glossary entry to a unit with its contextual meaning")
async def link_glossary(body: cs.UnitGlossaryIn, session: Session, user: Annotated[User, Depends(require_permission("glossary.manage"))]):
    await require_refs(session, [(LiteraryUnit, body.unit_id, "unit_id"), (GlossaryEntry, body.glossary_entry_id, "glossary_entry_id")])
    link = UnitGlossary(**body.model_dump())
    session.add(link)
    try:
        await session.flush()
    except Exception as e:  # unique (unit, entry, position)
        raise ConflictError("This word is already linked at that position") from e
    await record_audit(session, user.id, "unit_glossary.link", "literary_unit", body.unit_id, after=body.model_dump())
    await session.commit()
    return ok(cs.UnitGlossaryOut.model_validate(link), "Glossary entry linked")


@router.delete("/unit-glossary/{link_id}", response_model=Envelope[None], tags=["Admin · Glossary"], responses=ERROR_RESPONSES)
async def unlink_glossary(link_id: uuid.UUID, session: Session, user: Annotated[User, Depends(require_permission("glossary.manage"))]):
    link = await session.get(UnitGlossary, link_id)
    if link is None:
        raise NotFoundError("Link not found")
    await session.delete(link)
    await record_audit(session, user.id, "unit_glossary.unlink", "literary_unit", link.unit_id)
    await session.commit()
    return ok(None, "Glossary entry unlinked")


# ------------------------------------------------------------------ sources & citations
SRC = _perms("literature.read", "source.create", "source.update", "source.update")
router.include_router(build_crud_router(Crud(
    "sources", SourceEdition, ss.SourceCreate, ss.SourceUpdate, ss.SourceOut, SRC, "Admin · Sources", soft_delete=True,
    search=[SourceEdition.title, SourceEdition.author_editor, SourceEdition.isbn], filters={"permission_status": SourceEdition.permission_status},
    order=[SourceEdition.title], label="Source edition")))


async def _prep_citation(session, data, user, obj):
    await require_refs(session, [(SourceEdition, data.get("source_edition_id"), "source_edition_id")])
    etype, eid = data.get("entity_type") or obj.entity_type, data.get("entity_id") or obj.entity_id
    model = ENTITIES[etype].model if etype in ENTITIES else {"literary_period": LiteraryPeriod, "literary_collection": LiteraryCollection}[etype]
    if await session.get(model, eid) is None:
        raise ValidationFailedError("The cited content does not exist", details=["entity_id"])
    if data.get("created_by_id") is None and obj is None:
        data["created_by_id"] = user.id


router.include_router(build_crud_router(Crud(
    "citations", ContentCitation, ss.CitationCreate, ss.CitationUpdate, ss.CitationOut, SRC, "Admin · Sources",
    filters={"entity_type": ContentCitation.entity_type, "entity_id": ContentCitation.entity_id,
             "source_edition_id": ContentCitation.source_edition_id},
    prepare=_prep_citation, label="Citation")))


# ------------------------------------------------------------------ daily poems
async def _prep_daily(session, data, user, obj):
    if "unit_id" in data:
        unit = await session.get(LiteraryUnit, data["unit_id"])
        if unit is None or unit.deleted_at is not None:
            raise ValidationFailedError("Literary unit does not exist", details=["unit_id"])
    tv = data.get("text_version_id")
    if tv:
        v = await session.get(TextVersion, tv)
        unit_id = data.get("unit_id") or (obj.unit_id if obj else None)
        if v is None or v.unit_id != unit_id:
            raise ValidationFailedError("text_version_id must belong to the unit", details=["text_version_id"])
    if obj is None:
        data["scheduled_by_id"] = user.id


DP = _perms("daily_poem.manage", "daily_poem.manage", "daily_poem.manage", "daily_poem.manage")
router.include_router(build_crud_router(Crud(
    "daily-poems", DailyPoem, ds.DailyPoemCreate, ds.DailyPoemUpdate, ds.DailyPoemAdminOut, DP, "Admin · Daily poem",
    filters={"scheduled_date": DailyPoem.scheduled_date}, order=[DailyPoem.scheduled_date.desc()],
    prepare=_prep_daily, label="Daily poem")))


@router.put("/daily-poems/{poem_id}/status", response_model=Envelope[ds.DailyPoemAdminOut], tags=["Admin · Daily poem"],
            responses=ERROR_RESPONSES, summary="Change the publication status of a scheduled daily poem")
async def set_daily_status(poem_id: uuid.UUID, body: ds.DailyPoemStatusIn, session: Session,
                           user: Annotated[User, Depends(require_permission("daily_poem.manage"))]):
    from sqlalchemy.exc import IntegrityError
    from app.modules.review.service import publication_problems
    dp = await session.get(DailyPoem, poem_id)
    if dp is None:
        raise NotFoundError("Daily poem not found")
    if body.publication_status in ("approved", "published"):
        unit = await session.get(LiteraryUnit, dp.unit_id)
        work = await session.get(LiteraryWork, unit.work_id)
        if unit.publication_status != "published" or work.publication_status != "published":
            raise ConflictError("The poem and its work must be published first", code="WORKFLOW_VIOLATION")
        if dp.text_version_id:
            tv = await session.get(TextVersion, dp.text_version_id)
            if tv.publication_status != "published":
                raise ConflictError("The selected text version must be published first", code="WORKFLOW_VIOLATION")
    before = dp.publication_status
    dp.publication_status = body.publication_status
    try:
        await session.flush()
    except IntegrityError as e:
        raise ConflictError("Another daily poem is already published for that date", code="DAILY_POEM_DATE_TAKEN") from e
    await record_audit(session, user.id, "daily_poems.status", "daily_poem", dp.id,
                       before={"publication_status": before}, after={"publication_status": body.publication_status})
    await session.commit()
    return ok(ds.DailyPoemAdminOut.model_validate(dp), "Daily poem status updated")
