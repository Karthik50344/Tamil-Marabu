import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import ACCEPTABLE_PERMISSIONS
from app.core.exceptions import ConflictError, NotFoundError, WorkflowError
from app.modules.administration.models import ImportJob
from app.modules.administration.settings_service import get_setting
from app.modules.audit.service import record_audit, snapshot
from app.modules.auth.models import User
from app.modules.content.models import Commentary, Explanation, GlossaryEntry, TextVersion, Translation, UnitGlossary
from app.modules.content_io import schemas as cs
from app.modules.literature.models import (
    Author, LiterarySection, LiteraryUnit, LiteraryWork, WorkAuthor, WorkCategory, WorkGenre,
)
from app.modules.review.models import ContentRevision
from app.modules.sources.models import SourceEdition
from app.modules.taxonomy.models import Genre, LiteraryPeriod, LiteratureCategory
from app.utils.text import normalize_search, sha256_text, slugify

log = logging.getLogger("app.import")
BASE = dict(publication_status="draft", verification_status="needs_review", content_origin="imported")


# ------------------------------------------------------------------ validation
async def validate_document(session: AsyncSession, raw: dict, allow_updates: bool) -> dict[str, Any]:
    errors: list[dict] = []
    warnings: list[dict] = []
    summary = {"works": 0, "sections": 0, "units": 0, "text_versions": 0, "translations": 0, "explanations": 0,
               "commentaries": 0, "glossary_links": 0, "authors": 0, "source_editions": 0, "skipped_existing": 0}
    try:
        doc = cs.ImportDocument.model_validate(raw)
    except ValidationError as e:
        for err in e.errors()[:200]:
            errors.append({"path": ".".join(str(p) for p in err["loc"]), "code": "SCHEMA", "message": err["msg"]})
        return {"valid": False, "errors": errors, "warnings": warnings, "summary": summary}

    cats = set((await session.execute(select(LiteratureCategory.slug))).scalars())
    genres = set((await session.execute(select(Genre.slug))).scalars())
    periods = set((await session.execute(select(LiteraryPeriod.slug))).scalars())
    db_authors = set((await session.execute(select(Author.slug))).scalars())
    doc_authors = {a.slug for a in doc.authors}
    source_keys = [s.key for s in doc.source_editions]
    if len(set(source_keys)) != len(source_keys):
        errors.append({"path": "source_editions", "code": "DUPLICATE_KEY", "message": "Duplicate source_edition keys"})
    dup_authors = doc_authors & db_authors
    for s in sorted(dup_authors):
        errors.append({"path": f"authors[{s}]", "code": "DUPLICATE", "message": f"Author '{s}' already exists"})
    summary["authors"], summary["source_editions"] = len(doc.authors), len(doc.source_editions)
    slugs = [w.slug for w in doc.works]
    if len(set(slugs)) != len(slugs):
        errors.append({"path": "works", "code": "DUPLICATE_KEY", "message": "Duplicate work slugs in file"})
    existing = {w.slug: w for w in (await session.execute(select(LiteraryWork).where(LiteraryWork.slug.in_(slugs)))).scalars()}

    def check_source(key, path):
        if key and key not in source_keys:
            errors.append({"path": path, "code": "UNKNOWN_SOURCE", "message": f"source_key '{key}' not defined in source_editions"})

    for wi, w in enumerate(doc.works):
        p = f"works[{w.slug}]"
        summary["works"] += 1
        for slug in w.category_slugs:
            if slug not in cats:
                errors.append({"path": p, "code": "UNKNOWN_CATEGORY", "message": f"Unknown category '{slug}'"})
        for slug in w.genre_slugs:
            if slug not in genres:
                errors.append({"path": p, "code": "UNKNOWN_GENRE", "message": f"Unknown genre '{slug}'"})
        if w.period_slug and w.period_slug not in periods:
            errors.append({"path": p, "code": "UNKNOWN_PERIOD", "message": f"Unknown period '{w.period_slug}'"})
        for a in w.authors:
            if a.author_slug and a.author_slug not in db_authors | doc_authors:
                errors.append({"path": p, "code": "UNKNOWN_AUTHOR", "message": f"Unknown author '{a.author_slug}'"})
            if not a.author_slug and a.role != "unknown_author":
                errors.append({"path": p, "code": "AUTHOR_REQUIRED", "message": "author_slug required unless role is unknown_author"})
        if w.slug in existing:
            if not allow_updates:
                errors.append({"path": p, "code": "WORK_EXISTS", "message": "Work already exists; set allow_updates to add missing children"})
                continue
            warnings.append({"path": p, "code": "WORK_EXISTS", "message": "Existing work metadata is not changed; only missing children are added"})
        sec_keys = [s.key for s in w.sections]
        unit_keys = [u.key for u in w.units]
        if len(set(sec_keys)) != len(sec_keys) or len(set(unit_keys)) != len(unit_keys):
            errors.append({"path": p, "code": "DUPLICATE_KEY", "message": "Duplicate section or unit keys"})
        for s in w.sections:
            summary["sections"] += 1
            if s.parent_key and s.parent_key not in sec_keys:
                errors.append({"path": f"{p}.sections[{s.key}]", "code": "UNKNOWN_PARENT", "message": f"parent_key '{s.parent_key}' not found"})
        seen_numbers: set[tuple] = set()
        existing_units: dict[tuple, LiteraryUnit] = {}
        if w.slug in existing:
            for u in (await session.execute(select(LiteraryUnit).where(LiteraryUnit.work_id == existing[w.slug].id))).scalars():
                existing_units[(u.unit_number, str(u.section_id) if u.section_id else None)] = u
        for u in w.units:
            up = f"{p}.units[{u.key}]"
            summary["units"] += 1
            if u.section_key and u.section_key not in sec_keys:
                errors.append({"path": up, "code": "UNKNOWN_SECTION", "message": f"section_key '{u.section_key}' not found"})
            num = (u.unit_number, u.section_key)
            if u.unit_number and num in seen_numbers:
                errors.append({"path": up, "code": "DUPLICATE_NUMBER", "message": "Duplicate unit_number within section"})
            seen_numbers.add(num)
            check_source(u.source_key, up)
            for tv in u.text_versions:
                summary["text_versions"] += 1
                check_source(tv.source_key, up)
                if not tv.source_key:
                    warnings.append({"path": up, "code": "NO_PROVENANCE", "message": "Text version has no source; it cannot be published until one is added"})
                if (existing_unit := existing_units.get((u.unit_number, None))) is not None:
                    prior = (await session.execute(select(TextVersion).where(
                        TextVersion.unit_id == existing_unit.id, TextVersion.edition_name == tv.edition_name,
                        TextVersion.version_type == tv.version_type, TextVersion.version_number == tv.version_number))).scalar_one_or_none()
                    if prior is not None and prior.original_text != tv.original_text:
                        errors.append({"path": up, "code": "WOULD_OVERWRITE_ORIGINAL",
                                       "message": "An existing text version has different original text; submit it as a new version_number"})
            for t in u.translations:
                summary["translations"] += 1
                check_source(t.source_key, up)
                if t.permission_status not in ACCEPTABLE_PERMISSIONS:
                    warnings.append({"path": up, "code": "RIGHTS_UNCLEARED",
                                     "message": "Translation has no cleared permission_status; it will stay unpublishable until recorded"})
            for e in u.explanations:
                summary["explanations"] += 1
                check_source(e.source_key, up)
            for c in u.commentaries:
                summary["commentaries"] += 1
                check_source(c.source_key, up)
                if c.permission_status not in ACCEPTABLE_PERMISSIONS or not (c.license_type or c.source_key):
                    warnings.append({"path": up, "code": "RIGHTS_UNCLEARED", "message": "Commentary lacks cleared permission/licence information"})
            for g in u.glossary:
                summary["glossary_links"] += 1
                if not (g.meaning_en or g.meaning_ta_simple):
                    errors.append({"path": up, "code": "GLOSSARY_MEANING", "message": f"Glossary word '{g.word}' needs a meaning"})
    return {"valid": not errors, "errors": errors[:500], "warnings": warnings[:500], "summary": summary,
            "schema_version": cs.SCHEMA_VERSION}


async def create_job(session: AsyncSession, user: User, req: cs.ImportRequest) -> ImportJob:
    report = await validate_document(session, req.document, req.allow_updates)
    job = ImportJob(status="validated" if report["valid"] else "invalid", schema_version=str(req.document.get("schema_version", "?"))[:16],
                    filename=req.filename, payload=req.document, report=report, allow_updates=req.allow_updates, created_by_id=user.id)
    session.add(job)
    await session.flush()
    await record_audit(session, user.id, "import.validate", "import_job", job.id,
                       after={"status": job.status, "summary": report["summary"], "errors": len(report["errors"])})
    await session.commit()
    return job


# ------------------------------------------------------------------ commit
def _revision(session: AsyncSession, entity_type: str, obj: Any, user: User) -> None:
    session.add(ContentRevision(entity_type=entity_type, entity_id=obj.id, revision_number=1, snapshot=snapshot(obj),
                                changes={}, change_summary="Imported", changed_by_id=user.id))


async def commit_job(session: AsyncSession, user: User, job_id: uuid.UUID) -> ImportJob:
    job = await session.get(ImportJob, job_id, with_for_update=True)
    if job is None:
        raise NotFoundError("Import job not found")
    if job.status != "validated":
        raise WorkflowError(f"Only validated imports can be committed (current: {job.status})")
    if await get_setting(session, "review.enforce_four_eyes") and job.created_by_id == user.id:
        raise WorkflowError("The import must be approved by someone other than its uploader", code="FOUR_EYES_REQUIRED")
    # re-validate: data may have changed since upload
    report = await validate_document(session, job.payload, job.allow_updates)
    if not report["valid"]:
        job.status, job.report = "invalid", report
        await session.commit()
        raise ConflictError("The import no longer validates", code="IMPORT_INVALID")
    doc = cs.ImportDocument.model_validate(job.payload)
    uid = user.id
    try:
        sources: dict[str, uuid.UUID] = {}
        for s in doc.source_editions:
            found = (await session.execute(select(SourceEdition).where(
                SourceEdition.title == s.title, SourceEdition.publication_year == s.publication_year,
                SourceEdition.deleted_at.is_(None)))).scalars().first()
            if found is None:
                found = SourceEdition(**s.model_dump(exclude={"key", "id"}), created_by_id=uid)
                session.add(found)
                await session.flush()
            sources[s.key] = found.id
        author_ids: dict[str, uuid.UUID] = {a.slug: a for a in []}
        for a in (await session.execute(select(Author.slug, Author.id))).all():
            author_ids[a[0]] = a[1]
        for a in doc.authors:
            obj = Author(**a.model_dump(exclude={"id"}), **BASE, created_by_id=uid, updated_by_id=uid)
            session.add(obj)
            await session.flush()
            _revision(session, "author", obj, user)
            author_ids[a.slug] = obj.id
        cat_ids = dict((await session.execute(select(LiteratureCategory.slug, LiteratureCategory.id))).all())
        genre_ids = dict((await session.execute(select(Genre.slug, Genre.id))).all())
        period_ids = dict((await session.execute(select(LiteraryPeriod.slug, LiteraryPeriod.id))).all())
        created = {"works": 0, "units": 0, "text_versions": 0}
        for w in doc.works:
            work = (await session.execute(select(LiteraryWork).where(LiteraryWork.slug == w.slug))).scalar_one_or_none()
            if work is None:
                work = LiteraryWork(**w.model_dump(include={"slug", "title_ta", "title_en", "alternate_titles", "short_description_ta",
                                                           "short_description_en", "work_type", "structure_type", "content_status",
                                                           "attribution_status", "historical_context"}),
                                    literary_period_id=period_ids.get(w.period_slug), **BASE, created_by_id=uid, updated_by_id=uid)
                session.add(work)
                await session.flush()
                for i, slug in enumerate(w.category_slugs):
                    session.add(WorkCategory(work_id=work.id, category_id=cat_ids[slug], is_primary=i == 0))
                for slug in w.genre_slugs:
                    session.add(WorkGenre(work_id=work.id, genre_id=genre_ids[slug]))
                for a in w.authors:
                    session.add(WorkAuthor(work_id=work.id, author_id=author_ids.get(a.author_slug) if a.author_slug else None, role=a.role,
                                           attribution_status=a.attribution_status, confidence_note=a.confidence_note))
                await session.flush()
                _revision(session, "literary_work", work, user)
                created["works"] += 1
            sec_ids: dict[str, uuid.UUID] = {}
            for s in sorted(w.sections, key=lambda x: (x.parent_key is not None, x.sequence)):
                sec = LiterarySection(work_id=work.id, parent_id=sec_ids.get(s.parent_key), sequence=s.sequence, title_ta=s.title_ta,
                                      title_en=s.title_en, structure_type=s.structure_type, content_status=s.content_status,
                                      **BASE, created_by_id=uid, updated_by_id=uid)
                session.add(sec)
                await session.flush()
                sec_ids[s.key] = sec.id
            for u in w.units:
                sid = sec_ids.get(u.section_key)
                unit = (await session.execute(select(LiteraryUnit).where(
                    LiteraryUnit.work_id == work.id, LiteraryUnit.unit_number == u.unit_number,
                    LiteraryUnit.section_id.is_(sid) if sid is None else LiteraryUnit.section_id == sid))).scalar_one_or_none() if u.unit_number else None
                if unit is None:
                    unit = LiteraryUnit(work_id=work.id, section_id=sid, sequence=u.sequence, unit_number=u.unit_number, unit_type=u.unit_type,
                                        title_ta=u.title_ta, title_en=u.title_en, content_status=u.content_status,
                                        source_edition_id=sources.get(u.source_key), source_locator=u.source_locator,
                                        **BASE, created_by_id=uid, updated_by_id=uid)
                    session.add(unit)
                    await session.flush()
                    _revision(session, "literary_unit", unit, user)
                    created["units"] += 1
                for tv in u.text_versions:
                    prior = (await session.execute(select(TextVersion.id).where(
                        TextVersion.unit_id == unit.id, TextVersion.edition_name == tv.edition_name,
                        TextVersion.version_type == tv.version_type, TextVersion.version_number == tv.version_number))).first()
                    if prior:
                        continue  # identical (validated above): nothing to overwrite
                    obj = TextVersion(unit_id=unit.id, original_text_sha256=sha256_text(tv.original_text), source_edition_id=sources.get(tv.source_key),
                                      **tv.model_dump(exclude={"id", "source_key"}), **BASE, created_by_id=uid, updated_by_id=uid)
                    session.add(obj)
                    await session.flush()
                    _revision(session, "text_version", obj, user)
                    created["text_versions"] += 1
                for t in u.translations:
                    obj = Translation(unit_id=unit.id, source_edition_id=sources.get(t.source_key), **t.model_dump(exclude={"id", "source_key"}),
                                      **BASE, created_by_id=uid, updated_by_id=uid)
                    session.add(obj)
                    await session.flush()
                    _revision(session, "translation", obj, user)
                for e in u.explanations:
                    obj = Explanation(unit_id=unit.id, source_edition_id=sources.get(e.source_key), **e.model_dump(exclude={"id", "source_key"}),
                                      **BASE, created_by_id=uid, updated_by_id=uid)
                    session.add(obj)
                    await session.flush()
                    _revision(session, "explanation", obj, user)
                for c in u.commentaries:
                    obj = Commentary(unit_id=unit.id, source_edition_id=sources.get(c.source_key), **c.model_dump(exclude={"id", "source_key"}),
                                     **BASE, created_by_id=uid, updated_by_id=uid)
                    session.add(obj)
                    await session.flush()
                    _revision(session, "commentary", obj, user)
                for g in u.glossary:
                    entry = (await session.execute(select(GlossaryEntry).where(
                        GlossaryEntry.word_normalized == normalize_search(g.word),
                        GlossaryEntry.meaning_en.is_not_distinct_from(g.meaning_en)))).scalars().first()
                    if entry is None:
                        entry = GlossaryEntry(word=g.word, word_normalized=normalize_search(g.word), meaning_en=g.meaning_en,
                                              meaning_ta_simple=g.meaning_ta_simple, part_of_speech=g.part_of_speech,
                                              **BASE, created_by_id=uid, updated_by_id=uid)
                        session.add(entry)
                        await session.flush()
                        _revision(session, "glossary_entry", entry, user)
                    session.add(UnitGlossary(unit_id=unit.id, glossary_entry_id=entry.id, position=g.position,
                                             contextual_meaning_en=g.contextual_meaning_en, contextual_meaning_ta=g.contextual_meaning_ta))
        job.status, job.approved_by_id, job.committed_at = "committed", uid, datetime.now(UTC)
        job.report = {**job.report, "committed": created}
        await record_audit(session, uid, "import.commit", "import_job", job.id, after={"created": created, "filename": job.filename})
        await session.commit()
    except Exception:
        await session.rollback()
        log.exception("import_commit_failed", extra={"job_id": str(job_id)})
        raise
    log.info("import_committed", extra={"job_id": str(job_id), **created})
    return job


# ------------------------------------------------------------------ export
async def export_document(session: AsyncSession, user: User, work_slugs: list[str], include_unpublished: bool) -> dict[str, Any]:
    works = (await session.execute(select(LiteraryWork).where(LiteraryWork.slug.in_(work_slugs), LiteraryWork.deleted_at.is_(None)))).scalars().all()
    if not works:
        raise NotFoundError("No matching works")
    def ok_(o) -> bool:
        return include_unpublished or o.publication_status == "published"
    cat = {c.id: c.slug for c in (await session.execute(select(LiteratureCategory))).scalars()}
    gen = {g.id: g.slug for g in (await session.execute(select(Genre))).scalars()}
    per = {p.id: p.slug for p in (await session.execute(select(LiteraryPeriod))).scalars()}
    source_ids: set[uuid.UUID] = set()
    author_ids: set[uuid.UUID] = set()
    out_works = []
    for w in works:
        if not ok_(w):
            continue
        for a in w.authors:
            if a.author_id:
                author_ids.add(a.author_id)
        sections = (await session.execute(select(LiterarySection).where(LiterarySection.work_id == w.id).order_by(LiterarySection.sequence))).scalars().all()
        sec_key = {s.id: f"s-{s.id}" for s in sections}
        units = (await session.execute(select(LiteraryUnit).where(LiteraryUnit.work_id == w.id, LiteraryUnit.deleted_at.is_(None))
                                       .order_by(LiteraryUnit.sequence))).scalars().all()
        iunits = []
        for u in units:
            if not ok_(u):
                continue
            def children(model):
                return select(model).where(model.unit_id == u.id)
            tvs = [t for t in (await session.execute(children(TextVersion))).scalars() if ok_(t)]
            trs = [t for t in (await session.execute(children(Translation))).scalars() if ok_(t)]
            exs = [t for t in (await session.execute(children(Explanation))).scalars() if ok_(t)]
            cms = [t for t in (await session.execute(children(Commentary))).scalars() if ok_(t)]
            gls = (await session.execute(select(UnitGlossary, GlossaryEntry).join(GlossaryEntry, GlossaryEntry.id == UnitGlossary.glossary_entry_id)
                                         .where(UnitGlossary.unit_id == u.id))).all()
            for o in (u, *tvs, *trs, *exs, *cms):
                if getattr(o, "source_edition_id", None):
                    source_ids.add(o.source_edition_id)
            skey = lambda o: f"src-{o.source_edition_id}" if o.source_edition_id else None  # noqa: E731
            iunits.append({
                "id": str(u.id), "key": f"u-{u.id}", "section_key": sec_key.get(u.section_id), "sequence": u.sequence, "unit_number": u.unit_number,
                "unit_type": u.unit_type, "title_ta": u.title_ta, "title_en": u.title_en, "content_status": u.content_status,
                "source_key": skey(u), "source_locator": u.source_locator,
                "text_versions": [{"id": str(t.id), "edition_name": t.edition_name, "version_name": t.version_name, "version_type": t.version_type,
                                   "original_text": t.original_text, "normalized_text": t.normalized_text, "editor_name": t.editor_name,
                                   "version_number": t.version_number, "is_primary": t.is_primary, "source_key": skey(t),
                                   "source_locator": t.source_locator} for t in tvs],
                "translations": [{"id": str(t.id), "target_language": t.target_language, "text": t.text, "translator_name": t.translator_name,
                                  "edition_name": t.edition_name, "source_key": skey(t), "source_locator": t.source_locator,
                                  "license_type": t.license_type, "copyright_notice": t.copyright_notice,
                                  "permission_status": t.permission_status, "version_number": t.version_number} for t in trs],
                "explanations": [{"id": str(t.id), "language": t.language, "level": t.level, "text": t.text, "author_name": t.author_name,
                                  "source_key": skey(t), "license_type": t.license_type, "permission_status": t.permission_status,
                                  "version_number": t.version_number} for t in exs],
                "commentaries": [{"id": str(t.id), "title": t.title, "text": t.text, "language": t.language, "commentator_name": t.commentator_name,
                                  "source_key": skey(t), "attribution_note": t.attribution_note, "license_type": t.license_type,
                                  "copyright_notice": t.copyright_notice, "permission_status": t.permission_status,
                                  "version_number": t.version_number} for t in cms],
                "glossary": [{"word": e.word, "meaning_en": e.meaning_en, "meaning_ta_simple": e.meaning_ta_simple, "part_of_speech": e.part_of_speech,
                              "contextual_meaning_en": l.contextual_meaning_en, "contextual_meaning_ta": l.contextual_meaning_ta,
                              "position": l.position} for l, e in gls if ok_(e)],
            })
        out_works.append({
            "id": str(w.id), "slug": w.slug, "title_ta": w.title_ta, "title_en": w.title_en, "alternate_titles": w.alternate_titles,
            "short_description_ta": w.short_description_ta, "short_description_en": w.short_description_en, "work_type": w.work_type,
            "structure_type": w.structure_type, "content_status": w.content_status, "attribution_status": w.attribution_status,
            "historical_context": w.historical_context, "period_slug": per.get(w.literary_period_id),
            "category_slugs": [cat[c.category_id] for c in w.categories if c.category_id in cat],
            "genre_slugs": [gen[g.genre_id] for g in w.genres if g.genre_id in gen],
            "authors": [{"author_slug": a.author.slug if a.author else None, "role": a.role, "attribution_status": a.attribution_status,
                         "confidence_note": a.confidence_note} for a in w.authors],
            "sections": [{"id": str(s.id), "key": sec_key[s.id], "parent_key": sec_key.get(s.parent_id), "sequence": s.sequence,
                          "title_ta": s.title_ta, "title_en": s.title_en, "structure_type": s.structure_type,
                          "content_status": s.content_status} for s in sections if ok_(s)],
            "units": iunits})
    sources = (await session.execute(select(SourceEdition).where(SourceEdition.id.in_(source_ids)))).scalars().all() if source_ids else []
    authors = (await session.execute(select(Author).where(Author.id.in_(author_ids)))).scalars().all() if author_ids else []
    await record_audit(session, user.id, "export.content", "export", None, after={"works": [w["slug"] for w in out_works], "include_unpublished": include_unpublished})
    await session.commit()
    return {
        "schema_version": cs.SCHEMA_VERSION, "exported_at": datetime.now(UTC).isoformat(),
        "source_editions": [{"id": str(s.id), "key": f"src-{s.id}", "title": s.title, "author_editor": s.author_editor, "publisher": s.publisher,
                             "publication_year": s.publication_year, "edition_details": s.edition_details, "url": s.url, "isbn": s.isbn,
                             "other_identifier": s.other_identifier, "copyright_owner": s.copyright_owner, "license_type": s.license_type,
                             "permission_status": s.permission_status, "bibliographic_notes": s.bibliographic_notes} for s in sources],
        "authors": [{"id": str(a.id), "slug": a.slug, "name_ta": a.name_ta, "name_en": a.name_en, "alternate_names": a.alternate_names,
                     "biography_ta": a.biography_ta, "biography_en": a.biography_en, "period_note": a.period_note} for a in authors],
        "works": out_works}
