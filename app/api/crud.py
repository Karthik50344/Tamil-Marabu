"""Small declarative CRUD router factory for admin resources.

Every route enforces a permission, writes an audit entry and (for reviewable content) a revision, and
never accepts fields outside the request schema (extra='forbid')."""
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel
from sqlalchemy import Select, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError, NotFoundError, ValidationFailedError
from app.core.pagination import Pager, paginate
from app.core.responses import ERROR_RESPONSES, Envelope, ok
from app.modules.audit.service import diff, record_audit, snapshot
from app.modules.auth.dependencies import Session, require_permission
from app.modules.auth.models import User
from app.modules.review.service import record_revision, reset_after_edit
from app.utils.text import slugify


async def unique_slug(session: AsyncSession, model: type, base: str | None) -> str:
    base = slugify(base or "")
    if not base:
        raise ValidationFailedError("A slug is required (it cannot be derived from a Tamil-only title)", details=["slug"])
    slug, n = base, 1
    while (await session.execute(select(model.id).where(model.slug == slug))).first():
        n += 1
        slug = f"{base}-{n}"[:160]
    return slug


async def require_refs(session: AsyncSession, refs: list[tuple[type, uuid.UUID | None, str]]) -> None:
    """Friendly 422 instead of an opaque FK error when a referenced record does not exist."""
    bad = []
    for model, ref_id, field_name in refs:
        if ref_id is not None and await session.get(model, ref_id) is None:
            bad.append({"field": field_name, "message": "Referenced record does not exist"})
    if bad:
        raise ValidationFailedError(details=bad)


Hook = Callable[..., Awaitable[None]]


@dataclass
class Crud:
    name: str
    model: type
    create: type[BaseModel]
    update: type[BaseModel]
    out: type[BaseModel]
    perms: dict[str, str]
    tag: str
    entity_type: str | None = None
    filters: dict[str, Any] = field(default_factory=dict)
    search: list[Any] = field(default_factory=list)
    order: list[Any] = field(default_factory=list)
    soft_delete: bool = False
    prepare: Hook | None = None
    after_save: Hook | None = None
    after_delete: Hook | None = None
    to_out: Callable[[Any], Any] | None = None
    label: str = "Record"


def _cast(col: Any, raw: str) -> Any:
    t = col.type.python_type if hasattr(col.type, "python_type") else str
    try:
        if t is uuid.UUID:
            return uuid.UUID(raw)
        if t is bool:
            return raw.lower() in ("1", "true", "yes")
        if t is int:
            return int(raw)
    except ValueError as e:
        raise ValidationFailedError(f"Invalid filter value '{raw}'") from e
    return raw


def build_crud_router(spec: Crud) -> APIRouter:
    router = APIRouter(tags=[spec.tag], responses=ERROR_RESPONSES)
    cols = {c.key for c in spec.model.__table__.columns}
    has_status = "publication_status" in cols
    soft = "deleted_at" in cols
    P = spec.perms
    read_dep = Depends(require_permission(P["read"]))
    create_dep = Depends(require_permission(P["create"]))
    update_dep = Depends(require_permission(P["update"]))
    delete_dep = Depends(require_permission(P["delete"]))
    out = spec.to_out or (lambda o: spec.out.model_validate(o))
    allowed_filters = list(spec.filters)

    async def load(session: AsyncSession, obj_id: uuid.UUID, *, lock: bool = False) -> Any:
        obj = await session.get(spec.model, obj_id, with_for_update=lock)
        if obj is None or (soft and obj.deleted_at is not None):
            raise NotFoundError(f"{spec.label} not found")
        return obj

    @router.get(f"/{spec.name}", response_model=Envelope[list[spec.out]], summary=f"List {spec.name}",
                description=f"Requires `{P['read']}`. Optional equality filters: {allowed_filters or 'none'}; "
                            "`q` searches text fields; `include_deleted` shows soft-deleted rows.")
    async def list_items(request: Request, session: Session, pager: Pager, user: Annotated[User, read_dep],
                         q: str | None = Query(default=None, max_length=200),
                         publication_status: str | None = None, include_deleted: bool = False):
        stmt: Select = select(spec.model)
        if soft and not include_deleted:
            stmt = stmt.where(spec.model.deleted_at.is_(None))
        if has_status and publication_status:
            stmt = stmt.where(spec.model.publication_status == publication_status)
        for key, col in spec.filters.items():
            raw = request.query_params.get(key)
            if raw is not None:
                stmt = stmt.where(col == _cast(col, raw))
        if q and spec.search:
            like = f"%{q.replace('%', '').replace('_', '')}%"
            stmt = stmt.where(or_(*[c.ilike(like) for c in spec.search]))
        stmt = stmt.order_by(*(spec.order or [spec.model.created_at.desc() if "created_at" in cols else spec.model.id]))
        items, meta = await paginate(session, stmt, pager)
        return ok([out(i) for i in items], f"{spec.label} list retrieved", meta)

    @router.get(f"/{spec.name}/{{item_id}}", response_model=Envelope[spec.out], summary=f"Get one of {spec.name}")
    async def get_item(item_id: uuid.UUID, session: Session, user: Annotated[User, read_dep]):
        return ok(out(await load(session, item_id)), f"{spec.label} retrieved")

    @router.post(f"/{spec.name}", response_model=Envelope[spec.out], status_code=201, summary=f"Create {spec.label.lower()}")
    async def create_item(body: spec.create, session: Session, user: Annotated[User, create_dep]):  # type: ignore[valid-type]
        data = body.model_dump()
        if spec.prepare:
            await spec.prepare(session, data, user, None)
        values = {k: v for k, v in data.items() if k in cols}
        if "slug" in cols and not values.get("slug"):
            values["slug"] = await unique_slug(session, spec.model, data.get("title_en") or data.get("name_en") or data.get("title"))
        obj = spec.model(**values)
        if spec.entity_type:
            obj.created_by_id = obj.updated_by_id = user.id
        session.add(obj)
        try:
            await session.flush()
        except IntegrityError as e:
            raise ConflictError("A record with these identifying values already exists") from e
        if spec.after_save:
            await spec.after_save(session, obj, body, user, True)
        if spec.entity_type:
            await record_revision(session, user, spec.entity_type, obj, summary="Created")
        await record_audit(session, user.id, f"{spec.name}.create", spec.entity_type or spec.name, obj.id, after=snapshot(obj))
        await session.commit()
        await session.refresh(obj)
        return ok(out(obj), f"{spec.label} created")

    async def _update(item_id: uuid.UUID, body: BaseModel, session: AsyncSession, user: User):
        obj = await load(session, item_id, lock=True)
        data = body.model_dump(exclude_unset=True)
        before = snapshot(obj)
        if spec.prepare:
            await spec.prepare(session, data, user, obj)
        for k, v in data.items():
            if k in cols and k not in ("id", "created_at"):
                setattr(obj, k, v)
        if spec.entity_type and hasattr(obj, "updated_by_id"):
            obj.updated_by_id = user.id
        try:
            await session.flush()
        except IntegrityError as e:
            raise ConflictError("The update conflicts with an existing record") from e
        changes = diff(before, snapshot(obj))
        material = {k: v for k, v in changes.items() if k not in ("updated_at", "updated_by_id")}
        if spec.entity_type and material:
            await reset_after_edit(session, obj)
        if spec.after_save:
            await spec.after_save(session, obj, body, user, False)
        if spec.entity_type and material:
            await record_revision(session, user, spec.entity_type, obj, before, "Edited")
            from app.modules.review.service import _reindex
            await _reindex(session, spec.entity_type, obj)
        await record_audit(session, user.id, f"{spec.name}.update", spec.entity_type or spec.name, obj.id,
                           before={k: v["old"] for k, v in material.items()}, after={k: v["new"] for k, v in material.items()})
        await session.commit()
        await session.refresh(obj)
        return ok(out(obj), f"{spec.label} updated")

    @router.put(f"/{spec.name}/{{item_id}}", response_model=Envelope[spec.out], summary=f"Update {spec.label.lower()} (partial)")
    async def put_item(item_id: uuid.UUID, body: spec.update, session: Session, user: Annotated[User, update_dep]):  # type: ignore[valid-type]
        return await _update(item_id, body, session, user)

    @router.patch(f"/{spec.name}/{{item_id}}", response_model=Envelope[spec.out], include_in_schema=False)
    async def patch_item(item_id: uuid.UUID, body: spec.update, session: Session, user: Annotated[User, update_dep]):  # type: ignore[valid-type]
        return await _update(item_id, body, session, user)

    @router.delete(f"/{spec.name}/{{item_id}}", response_model=Envelope[None], summary=f"Delete {spec.label.lower()}",
                   description="Records with `deleted_at` are soft-deleted (and archived); others are removed if unreferenced. "
                               "Approved or published content must be archived first.")
    async def delete_item(item_id: uuid.UUID, session: Session, user: Annotated[User, delete_dep]):
        obj = await load(session, item_id, lock=True)
        if has_status and spec.entity_type and obj.publication_status in ("approved", "published"):
            raise ConflictError("Archive this content before deleting it", code="ARCHIVE_FIRST")
        before = snapshot(obj)
        if soft:
            obj.deleted_at = datetime.now(UTC)
            if has_status:
                obj.publication_status = "archived"
            if spec.entity_type:
                from app.modules.review.service import _reindex
                await _reindex(session, spec.entity_type, obj)
        else:
            if spec.after_delete:
                await spec.after_delete(session, obj, user)
            await session.delete(obj)
        await record_audit(session, user.id, f"{spec.name}.delete", spec.entity_type or spec.name, item_id, before=before)
        try:
            await session.commit()
        except IntegrityError as e:
            await session.rollback()
            raise ConflictError("Cannot delete: this record is still referenced by other records", code="IN_USE") from e
        return ok(None, f"{spec.label} deleted")

    return router
