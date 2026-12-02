"""Authenticated personal library: bookmarks, reading progress/history, notes. Every query is scoped to the caller."""
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError, NotFoundError, ValidationFailedError
from app.core.pagination import Pager, paginate
from app.core.responses import ERROR_RESPONSES, Envelope, ok
from app.modules.auth.dependencies import CurrentUser, Session
from app.modules.literature import public_service as ps
from app.modules.literature.models import LiteraryUnit, LiteraryWork
from app.modules.personal import schemas as s
from app.modules.personal.models import Bookmark, PersonalNote, ReadingHistory, ReadingProgress

router = APIRouter(tags=["Personal library"], responses=ERROR_RESPONSES)


async def _resolve(session: AsyncSession, work_id: uuid.UUID | None, unit_id: uuid.UUID | None) -> tuple[uuid.UUID, uuid.UUID | None]:
    """Only published content can be bookmarked/annotated. Returns (work_id, unit_id)."""
    if unit_id:
        unit, work = await ps.get_unit(session, unit_id)
        if work_id and work_id != work.id:
            raise ValidationFailedError("unit_id does not belong to work_id")
        return work.id, unit.id
    w = (await session.execute(select(LiteraryWork.id).where(LiteraryWork.id == work_id, ps.work_public()))).scalar_one_or_none()
    if w is None:
        raise NotFoundError("Literary work not found")
    return w, None


async def _refs(session: AsyncSession, rows: list) -> dict[str, dict]:
    """Title/slug lookups so clients can render and open items. Only currently public works/units are resolved;
    anything since unpublished simply comes back without titles."""
    work_ids = {r.work_id for r in rows}
    unit_ids = {r.unit_id for r in rows if getattr(r, "unit_id", None)}
    works = {w.id: w for w in (await session.execute(select(LiteraryWork).where(LiteraryWork.id.in_(work_ids), ps.work_public()))).scalars()} if work_ids else {}
    units = {u.id: u for u in (await session.execute(select(LiteraryUnit).where(LiteraryUnit.id.in_(unit_ids), ps.unit_public()))).scalars()} if unit_ids else {}
    return {"works": works, "units": units}


def _out(schema, row, refs: dict) -> Any:
    o = schema.model_validate(row)
    w = refs["works"].get(row.work_id)
    if w is not None:
        o.work_slug, o.work_title_ta, o.work_title_en = w.slug, w.title_ta, w.title_en
    u = refs["units"].get(getattr(row, "unit_id", None))
    if u is not None and w is not None:
        o.unit_number, o.unit_title_ta = u.unit_number, u.title_ta
    return o


# ---- bookmarks
@router.get("/bookmarks", response_model=Envelope[list[s.BookmarkOut]])
async def list_bookmarks(session: Session, user: CurrentUser, pager: Pager):
    rows, meta = await paginate(session, select(Bookmark).where(Bookmark.user_id == user.id).order_by(Bookmark.created_at.desc(), Bookmark.id), pager)
    refs = await _refs(session, rows)
    return ok([_out(s.BookmarkOut, b, refs) for b in rows], "Bookmarks retrieved", meta)


@router.post("/bookmarks", response_model=Envelope[s.BookmarkOut], status_code=201)
async def add_bookmark(body: s.BookmarkIn, session: Session, user: CurrentUser):
    work_id, unit_id = await _resolve(session, body.work_id, body.unit_id)
    b = Bookmark(user_id=user.id, work_id=work_id, unit_id=unit_id, label=body.label)
    session.add(b)
    try:
        await session.commit()
    except IntegrityError as e:
        await session.rollback()
        raise ConflictError("Already bookmarked", code="DUPLICATE_BOOKMARK") from e
    return ok(_out(s.BookmarkOut, b, await _refs(session, [b])), "Bookmark added")


@router.delete("/bookmarks/{bookmark_id}", response_model=Envelope[None])
async def delete_bookmark(bookmark_id: uuid.UUID, session: Session, user: CurrentUser):
    b = (await session.execute(select(Bookmark).where(Bookmark.id == bookmark_id, Bookmark.user_id == user.id))).scalar_one_or_none()
    if b is None:  # 404 (not 403) so other users' ids are indistinguishable from missing ones
        raise NotFoundError("Bookmark not found")
    await session.delete(b)
    await session.commit()
    return ok(None, "Bookmark removed")


# ---- progress & history
@router.get("/reading-progress", response_model=Envelope[list[s.ProgressOut]])
async def list_progress(session: Session, user: CurrentUser, pager: Pager):
    rows, meta = await paginate(session, select(ReadingProgress).where(ReadingProgress.user_id == user.id)
                                .order_by(ReadingProgress.last_read_at.desc(), ReadingProgress.id), pager)
    refs = await _refs(session, rows)
    return ok([_out(s.ProgressOut, r, refs) for r in rows], "Reading progress retrieved", meta)


@router.put("/reading-progress", response_model=Envelope[s.ProgressOut],
            summary="Upsert progress for a work (last-write-wins using client_updated_at for cross-device sync)")
async def put_progress(body: s.ProgressIn, session: Session, user: CurrentUser):
    work_id, _ = await _resolve(session, body.work_id, None)
    if body.last_unit_id:
        unit, _w = await ps.get_unit(session, body.last_unit_id)
        if unit.work_id != work_id:
            raise ValidationFailedError("last_unit_id does not belong to the work")
    row = (await session.execute(select(ReadingProgress).where(ReadingProgress.user_id == user.id, ReadingProgress.work_id == work_id)
                                 .with_for_update())).scalar_one_or_none()
    stamp = body.client_updated_at or datetime.now(UTC)
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=UTC)
    if row is not None and stamp < row.last_read_at:
        out = _out(s.ProgressOut, row, await _refs(session, [row]))
        out.applied = False
        return ok(out, "A newer position from another device was kept")
    if row is None:
        row = ReadingProgress(user_id=user.id, work_id=work_id)
        session.add(row)
    changed_unit = body.last_unit_id and body.last_unit_id != row.last_unit_id
    row.last_unit_id, row.last_section_id = body.last_unit_id, body.last_section_id
    row.progress_percent, row.completed, row.last_read_at = body.progress_percent, body.completed, stamp
    if changed_unit:
        session.add(ReadingHistory(user_id=user.id, work_id=work_id, unit_id=body.last_unit_id, read_at=stamp))
    try:
        await session.commit()
    except IntegrityError as e:  # concurrent first write
        await session.rollback()
        raise ConflictError("Concurrent update, please retry") from e
    return ok(_out(s.ProgressOut, row, await _refs(session, [row])), "Reading progress saved")


@router.get("/reading-history", response_model=Envelope[list[s.HistoryOut]])
async def history(session: Session, user: CurrentUser, pager: Pager):
    rows, meta = await paginate(session, select(ReadingHistory).where(ReadingHistory.user_id == user.id)
                                .order_by(ReadingHistory.read_at.desc(), ReadingHistory.id), pager)
    refs = await _refs(session, rows)
    return ok([_out(s.HistoryOut, r, refs) for r in rows], "Reading history retrieved", meta)


# ---- notes (private)
@router.get("/notes", response_model=Envelope[list[s.NoteOut]])
async def list_notes(session: Session, user: CurrentUser, pager: Pager, work_id: uuid.UUID | None = None, unit_id: uuid.UUID | None = None):
    stmt = select(PersonalNote).where(PersonalNote.user_id == user.id).order_by(PersonalNote.updated_at.desc(), PersonalNote.id)
    if work_id:
        stmt = stmt.where(PersonalNote.work_id == work_id)
    if unit_id:
        stmt = stmt.where(PersonalNote.unit_id == unit_id)
    rows, meta = await paginate(session, stmt, pager)
    refs = await _refs(session, rows)
    return ok([_out(s.NoteOut, n, refs) for n in rows], "Notes retrieved", meta)


@router.post("/notes", response_model=Envelope[s.NoteOut], status_code=201)
async def create_note(body: s.NoteIn, session: Session, user: CurrentUser):
    work_id, unit_id = await _resolve(session, body.work_id, body.unit_id)
    n = PersonalNote(user_id=user.id, work_id=work_id, unit_id=unit_id, body=body.body)
    session.add(n)
    await session.commit()
    return ok(_out(s.NoteOut, n, await _refs(session, [n])), "Note created")


async def _own_note(session: AsyncSession, note_id: uuid.UUID, user_id: uuid.UUID) -> PersonalNote:
    n = (await session.execute(select(PersonalNote).where(PersonalNote.id == note_id, PersonalNote.user_id == user_id))).scalar_one_or_none()
    if n is None:
        raise NotFoundError("Note not found")
    return n


@router.put("/notes/{note_id}", response_model=Envelope[s.NoteOut])
async def update_note(note_id: uuid.UUID, body: s.NoteUpdate, session: Session, user: CurrentUser):
    n = await _own_note(session, note_id, user.id)
    n.body = body.body
    await session.commit()
    return ok(_out(s.NoteOut, n, await _refs(session, [n])), "Note updated")


@router.delete("/notes/{note_id}", response_model=Envelope[None])
async def delete_note(note_id: uuid.UUID, session: Session, user: CurrentUser):
    await session.delete(await _own_note(session, note_id, user.id))
    await session.commit()
    return ok(None, "Note deleted")
