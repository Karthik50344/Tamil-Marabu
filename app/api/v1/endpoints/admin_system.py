"""Admin: workflow, review queue, users, roles, settings, audit logs, dashboard, uploads."""
import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Query, UploadFile
from pydantic import EmailStr, Field
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import security
from app.core.constants import REVIEWABLE_ENTITIES
from app.core.exceptions import ConflictError, ForbiddenError, NotFoundError, ValidationFailedError
from app.core.pagination import Pager, paginate
from app.core.permissions import PERMISSIONS, PRIVILEGED_ROLES
from app.core.responses import ERROR_RESPONSES, Envelope, ok
from app.integrations.storage import get_storage, validate_image
from app.modules.administration.models import SystemSetting
from app.modules.administration.settings_service import get_setting, known_settings, set_setting
from app.modules.audit.models import AuditLog
from app.modules.audit.service import record_audit
from app.modules.auth import service as auth_service
from app.modules.auth.dependencies import Session, require_any_permission, require_permission
from app.modules.auth.models import Permission, Role, User, UserProfile, user_roles
from app.modules.content.models import Commentary, Explanation, TextVersion, Translation
from app.modules.literature.models import LiteraryUnit, LiteraryWork
from app.modules.review import service as wf
from app.modules.review.models import ContentReviewTask, ContentRevision
from app.modules.review.registry import entity_info
from app.utils.schemas import ORM, InModel

router = APIRouter(prefix="/admin")

_EDIT_PERMS = ("literature.create", "literature.update", "text.create", "text.update", "translation.create",
               "translation.update", "explanation.create", "explanation.update", "commentary.create", "commentary.update",
               "glossary.manage", "author.manage")


# ------------------------------------------------------------------ workflow
class NoteIn(InModel):
    note: str | None = Field(default=None, max_length=2000)


class ApproveIn(InModel):
    notes: str | None = Field(default=None, max_length=2000)
    verification_status: str | None = Field(default=None, pattern="^(verified|reviewed|needs_review|fragmentary|disputed|awaiting_source)$")


class RejectIn(InModel):
    notes: str = Field(min_length=1, max_length=2000)


class BulkItem(InModel):
    entity_type: str
    id: uuid.UUID


class BulkPublishIn(InModel):
    items: list[BulkItem] = Field(default_factory=list, max_length=500)
    work_id: uuid.UUID | None = Field(default=None, description="Also publish every approved section/unit/text/translation/... of this work")


class StateOut(ORM):
    id: uuid.UUID
    publication_status: str
    verification_status: str | None = None
    published_at: datetime | None = None


def _state(o: Any) -> StateOut:
    return StateOut(id=o.id, publication_status=o.publication_status, verification_status=getattr(o, "verification_status", None),
                    published_at=getattr(o, "published_at", None))


wf_router = APIRouter(prefix="/content", tags=["Admin · Review workflow"], responses=ERROR_RESPONSES)
submit_dep = Depends(require_any_permission(*_EDIT_PERMS))
approve_dep = Depends(require_permission("content.approve"))
reject_dep = Depends(require_permission("content.reject"))
publish_dep = Depends(require_permission("literature.publish"))


# explicit literature aliases (spec) + generic endpoints
def _build_literature_aliases() -> APIRouter:
    r = APIRouter(prefix="/literature", tags=["Admin · Literature"], responses=ERROR_RESPONSES)
    T = "literary_work"

    @r.post("/{item_id}/submit-review", response_model=Envelope[dict])
    async def lit_submit(item_id: uuid.UUID, session: Session, user: Annotated[User, submit_dep], body: NoteIn | None = None):
        t = await wf.submit_for_review(session, user, T, item_id, body.note if body else None)
        return ok({"task_id": t.id, "status": "under_review"}, "Submitted for review")

    @r.post("/{item_id}/approve", response_model=Envelope[StateOut])
    async def lit_approve(item_id: uuid.UUID, session: Session, user: Annotated[User, approve_dep], body: ApproveIn | None = None):
        return ok(_state(await wf.approve(session, user, T, item_id, body.notes if body else None, body.verification_status if body else None)), "Approved")

    @r.post("/{item_id}/reject", response_model=Envelope[StateOut])
    async def lit_reject(item_id: uuid.UUID, body: RejectIn, session: Session, user: Annotated[User, reject_dep]):
        return ok(_state(await wf.reject(session, user, T, item_id, body.notes)), "Rejected")

    @r.post("/{item_id}/publish", response_model=Envelope[StateOut])
    async def lit_publish(item_id: uuid.UUID, session: Session, user: Annotated[User, publish_dep]):
        return ok(_state(await wf.publish(session, user, T, item_id)), "Published")

    @r.post("/{item_id}/archive", response_model=Envelope[StateOut])
    async def lit_archive(item_id: uuid.UUID, session: Session, user: Annotated[User, publish_dep], body: NoteIn | None = None):
        return ok(_state(await wf.archive(session, user, T, item_id, body.note if body else None)), "Archived")

    @r.post("/{item_id}/restore", response_model=Envelope[StateOut])
    async def lit_restore(item_id: uuid.UUID, session: Session, user: Annotated[User, publish_dep]):
        return ok(_state(await wf.restore(session, user, T, item_id)), "Restored to draft")
    return r


router.include_router(_build_literature_aliases())


@wf_router.post("/{entity_type}/{item_id}/submit-review", response_model=Envelope[dict])
async def g_submit(entity_type: str, item_id: uuid.UUID, session: Session, user: Annotated[User, submit_dep], body: NoteIn | None = None):
    entity_info(entity_type)
    t = await wf.submit_for_review(session, user, entity_type, item_id, body.note if body else None)
    return ok({"task_id": t.id, "status": "under_review"}, "Submitted for review")


@wf_router.post("/{entity_type}/{item_id}/approve", response_model=Envelope[StateOut])
async def g_approve(entity_type: str, item_id: uuid.UUID, session: Session, user: Annotated[User, approve_dep], body: ApproveIn | None = None):
    return ok(_state(await wf.approve(session, user, entity_type, item_id, body.notes if body else None, body.verification_status if body else None)), "Approved")


@wf_router.post("/{entity_type}/{item_id}/reject", response_model=Envelope[StateOut])
async def g_reject(entity_type: str, item_id: uuid.UUID, body: RejectIn, session: Session, user: Annotated[User, reject_dep]):
    return ok(_state(await wf.reject(session, user, entity_type, item_id, body.notes)), "Rejected")


@wf_router.post("/{entity_type}/{item_id}/publish", response_model=Envelope[StateOut])
async def g_publish(entity_type: str, item_id: uuid.UUID, session: Session, user: Annotated[User, publish_dep]):
    return ok(_state(await wf.publish(session, user, entity_type, item_id)), "Published")


@wf_router.post("/{entity_type}/{item_id}/archive", response_model=Envelope[StateOut])
async def g_archive(entity_type: str, item_id: uuid.UUID, session: Session, user: Annotated[User, publish_dep], body: NoteIn | None = None):
    return ok(_state(await wf.archive(session, user, entity_type, item_id, body.note if body else None)), "Archived")


@wf_router.post("/{entity_type}/{item_id}/restore", response_model=Envelope[StateOut])
async def g_restore(entity_type: str, item_id: uuid.UUID, session: Session, user: Annotated[User, publish_dep]):
    return ok(_state(await wf.restore(session, user, entity_type, item_id)), "Restored to draft")


@wf_router.get("/{entity_type}/{item_id}/revisions", response_model=Envelope[list[dict]], summary="Revision history")
async def revisions(entity_type: str, item_id: uuid.UUID, session: Session, pager: Pager,
                    user: Annotated[User, Depends(require_permission("content.review"))]):
    entity_info(entity_type)
    stmt = select(ContentRevision).where(ContentRevision.entity_type == entity_type, ContentRevision.entity_id == item_id) \
        .order_by(ContentRevision.revision_number.desc())
    rows, meta = await paginate(session, stmt, pager)
    return ok([{"id": r.id, "revision_number": r.revision_number, "previous_revision_id": r.previous_revision_id,
                "change_summary": r.change_summary, "changes": r.changes, "snapshot": r.snapshot,
                "changed_by_id": r.changed_by_id, "created_at": r.created_at} for r in rows], "Revisions retrieved", meta)


@wf_router.post("/bulk-publish", response_model=Envelope[list[dict]], summary="Publish many approved items")
async def bulk_publish(body: BulkPublishIn, session: Session, user: Annotated[User, publish_dep]):
    items = [(i.entity_type, i.id) for i in body.items]
    for t, _ in items:
        entity_info(t)
    if body.work_id:
        for model, t in ((LiteraryUnit, "literary_unit"),):
            ids = (await session.execute(select(model.id).where(model.work_id == body.work_id, model.publication_status == "approved",
                                                                model.deleted_at.is_(None)))).scalars()
            items += [(t, i) for i in ids]
        unit_ids = select(LiteraryUnit.id).where(LiteraryUnit.work_id == body.work_id)
        for model, t in ((TextVersion, "text_version"), (Translation, "translation"), (Explanation, "explanation"), (Commentary, "commentary")):
            ids = (await session.execute(select(model.id).where(model.unit_id.in_(unit_ids), model.publication_status == "approved"))).scalars()
            items += [(t, i) for i in ids]
    return ok(await wf.bulk_publish(session, user, items), "Bulk publish processed")


router.include_router(wf_router)

# ------------------------------------------------------------------ review queue
queue = APIRouter(prefix="/review", tags=["Admin · Review workflow"], responses=ERROR_RESPONSES)


@queue.get("/tasks", response_model=Envelope[list[dict]], summary="Review queue")
async def review_tasks(session: Session, pager: Pager, user: Annotated[User, Depends(require_permission("content.review"))],
                       status: str = "open", entity_type: str | None = None, work_id: uuid.UUID | None = None):
    stmt = select(ContentReviewTask).where(ContentReviewTask.status == status).order_by(ContentReviewTask.submitted_at)
    if entity_type:
        stmt = stmt.where(ContentReviewTask.entity_type == entity_type)
    if work_id:
        stmt = stmt.where(ContentReviewTask.work_id == work_id)
    rows, meta = await paginate(session, stmt, pager)
    return ok([{c.key: getattr(t, c.key) for c in t.__table__.columns} for t in rows], "Review tasks retrieved", meta)


router.include_router(queue)

# ------------------------------------------------------------------ dashboard
@router.get("/dashboard", response_model=Envelope[dict], tags=["Admin · Dashboard"], responses=ERROR_RESPONSES)
async def dashboard(session: Session, user: Annotated[User, Depends(require_permission("dashboard.read"))]):
    async def by_status(model):
        rows = (await session.execute(select(model.publication_status, func.count()).group_by(model.publication_status))).all()
        return {s: n for s, n in rows}
    data: dict[str, Any] = {
        "works": await by_status(LiteraryWork), "units": await by_status(LiteraryUnit),
        "text_versions": await by_status(TextVersion), "translations": await by_status(Translation),
        "open_review_tasks": (await session.execute(select(func.count()).select_from(ContentReviewTask)
                                                   .where(ContentReviewTask.status == "open"))).scalar_one(),
    }
    if "user.read" in user.permission_codes:
        data["users"] = (await session.execute(select(func.count()).select_from(User))).scalar_one()
    if "audit.read" in user.permission_codes:
        data["audit_entries_24h"] = (await session.execute(select(func.count()).select_from(AuditLog).where(
            AuditLog.created_at > func.now() - func.make_interval(0, 0, 0, 0, 24)))).scalar_one()
    return ok(data, "Dashboard statistics retrieved")


# ------------------------------------------------------------------ users & roles
class AdminUserOut(ORM):
    id: uuid.UUID
    email: str
    is_active: bool
    is_email_verified: bool
    roles: list[str]
    display_name: str = ""
    last_login_at: datetime | None
    created_at: datetime


def _uo(u: User) -> AdminUserOut:
    return AdminUserOut(id=u.id, email=u.email, is_active=u.is_active, is_email_verified=u.is_email_verified, roles=u.role_codes,
                        display_name=u.profile.display_name if u.profile else "", last_login_at=u.last_login_at, created_at=u.created_at)


class UserCreateIn(InModel):
    email: EmailStr
    password: str = Field(min_length=10, max_length=128)
    display_name: str | None = Field(default=None, max_length=100)
    role_codes: list[str] = Field(default_factory=lambda: ["reader"])


class UserUpdateIn(InModel):
    is_active: bool | None = None
    display_name: str | None = Field(default=None, max_length=100)


class RolesIn(InModel):
    role_codes: list[str] = Field(max_length=10)


async def _roles_by_code(session: AsyncSession, codes: list[str]) -> list[Role]:
    roles = (await session.execute(select(Role).where(Role.code.in_(codes)))).scalars().all()
    missing = set(codes) - {r.code for r in roles}
    if missing:
        raise ValidationFailedError("Unknown roles", details=sorted(missing))
    return list(roles)


def _check_grantable(actor: User, roles: list[Role]) -> None:
    """Anti-escalation: an actor can only grant roles whose permissions they already hold, and only
    holders of role.manage may grant privileged roles."""
    for r in roles:
        perms = {p.code for p in r.permissions}
        if (r.code in PRIVILEGED_ROLES and "role.manage" not in actor.permission_codes) or not perms <= actor.permission_codes:
            raise ForbiddenError(f"You may not grant the '{r.code}' role", code="ESCALATION_BLOCKED")


async def _super_admin_count(session: AsyncSession) -> int:
    return (await session.execute(select(func.count()).select_from(user_roles).join(Role, Role.id == user_roles.c.role_id)
                                  .join(User, User.id == user_roles.c.user_id).where(Role.code == "super_admin", User.is_active))).scalar_one()


users = APIRouter(prefix="/users", tags=["Admin · Users"], responses=ERROR_RESPONSES)


@users.get("", response_model=Envelope[list[AdminUserOut]], summary="List users")
async def list_users(session: Session, pager: Pager, user: Annotated[User, Depends(require_permission("user.read"))],
                     q: str | None = Query(default=None, max_length=100), role: str | None = None, is_active: bool | None = None):
    stmt = select(User).order_by(User.created_at.desc())
    if q:
        stmt = stmt.where(User.email_normalized.ilike(f"%{q.lower().replace('%', '')}%"))
    if is_active is not None:
        stmt = stmt.where(User.is_active == is_active)
    if role:
        stmt = stmt.where(User.id.in_(select(user_roles.c.user_id).join(Role, Role.id == user_roles.c.role_id).where(Role.code == role)))
    rows, meta = await paginate(session, stmt, pager)
    return ok([_uo(u) for u in rows], "Users retrieved", meta)


@users.get("/{user_id}", response_model=Envelope[AdminUserOut])
async def get_user(user_id: uuid.UUID, session: Session, user: Annotated[User, Depends(require_permission("user.read"))]):
    u = await session.get(User, user_id)
    if not u:
        raise NotFoundError("User not found")
    return ok(_uo(u))


@users.post("", response_model=Envelope[AdminUserOut], status_code=201, summary="Create a user (e.g. contributor/editor)")
async def create_user(body: UserCreateIn, session: Session, actor: Annotated[User, Depends(require_permission("user.manage"))]):
    from app.utils.text import normalize_email
    problems = security.validate_password_strength(body.password)
    if problems:
        raise ValidationFailedError("Password does not meet requirements", details=problems)
    roles = await _roles_by_code(session, body.role_codes)
    _check_grantable(actor, roles)
    if (await session.execute(select(User.id).where(User.email_normalized == normalize_email(body.email)))).first():
        raise ConflictError("An account with this email already exists", code="EMAIL_TAKEN")
    u = User(email=body.email, email_normalized=normalize_email(body.email), password_hash=security.hash_password(body.password),
             is_email_verified=True)
    u.roles = roles
    u.profile = UserProfile(display_name=body.display_name or "")
    session.add(u)
    await session.flush()
    await record_audit(session, actor.id, "user.create", "user", u.id, after={"email_domain": body.email.split("@")[-1], "roles": body.role_codes})
    await session.commit()
    return ok(_uo(u), "User created")


@users.put("/{user_id}", response_model=Envelope[AdminUserOut], summary="Activate/deactivate or rename a user")
async def update_user(user_id: uuid.UUID, body: UserUpdateIn, session: Session, actor: Annotated[User, Depends(require_permission("user.manage"))]):
    u = await session.get(User, user_id)
    if not u:
        raise NotFoundError("User not found")
    if u.id == actor.id and body.is_active is False:
        raise ConflictError("You cannot deactivate your own account")
    # Only role.manage holders may touch holders of privileged roles.
    if set(u.role_codes) & PRIVILEGED_ROLES and "role.manage" not in actor.permission_codes:
        raise ForbiddenError("Only role managers may modify privileged accounts", code="ESCALATION_BLOCKED")
    before = {"is_active": u.is_active}
    if body.is_active is not None:
        if body.is_active is False and "super_admin" in u.role_codes and await _super_admin_count(session) <= 1:
            raise ConflictError("The last active super admin cannot be deactivated", code="LAST_SUPER_ADMIN")
        u.is_active = body.is_active
        if not body.is_active:
            await auth_service.revoke_all_sessions(session, u, "deactivated")
    if body.display_name is not None and u.profile:
        u.profile.display_name = body.display_name
    await record_audit(session, actor.id, "user.update", "user", u.id, before=before, after={"is_active": u.is_active})
    await session.commit()
    return ok(_uo(u), "User updated")


@users.put("/{user_id}/roles", response_model=Envelope[AdminUserOut], summary="Replace a user's roles")
async def set_user_roles(user_id: uuid.UUID, body: RolesIn, session: Session, actor: Annotated[User, Depends(require_permission("user.manage"))]):
    u = await session.get(User, user_id)
    if not u:
        raise NotFoundError("User not found")
    if u.id == actor.id:
        raise ForbiddenError("You cannot change your own roles", code="ESCALATION_BLOCKED")
    new_roles = await _roles_by_code(session, body.role_codes)
    _check_grantable(actor, new_roles)
    removed_priv = (set(u.role_codes) & PRIVILEGED_ROLES) - {r.code for r in new_roles}
    if removed_priv and "role.manage" not in actor.permission_codes:
        raise ForbiddenError("Only role managers may remove privileged roles", code="ESCALATION_BLOCKED")
    if "super_admin" in u.role_codes and "super_admin" not in body.role_codes and await _super_admin_count(session) <= 1:
        raise ConflictError("The last active super admin cannot lose that role", code="LAST_SUPER_ADMIN")
    before = u.role_codes
    u.roles = new_roles
    u.token_version += 1  # permissions changed: force re-authentication
    await record_audit(session, actor.id, "user.set_roles", "user", u.id, before={"roles": before}, after={"roles": body.role_codes})
    await session.commit()
    return ok(_uo(u), "Roles updated")


@users.post("/{user_id}/revoke-sessions", response_model=Envelope[None])
async def revoke_sessions(user_id: uuid.UUID, session: Session, actor: Annotated[User, Depends(require_permission("user.manage"))]):
    u = await session.get(User, user_id)
    if not u:
        raise NotFoundError("User not found")
    await auth_service.revoke_all_sessions(session, u, "admin_revoke")
    await record_audit(session, actor.id, "user.revoke_sessions", "user", u.id)
    await session.commit()
    return ok(None, "Sessions revoked")


router.include_router(users)
contributors = APIRouter(tags=["Admin · Users"], responses=ERROR_RESPONSES)


@contributors.get("/contributors", response_model=Envelope[list[AdminUserOut]], summary="Users with content-creation roles")
async def contributors_list(session: Session, pager: Pager, user: Annotated[User, Depends(require_permission("user.read"))]):
    stmt = select(User).where(User.id.in_(select(user_roles.c.user_id).join(Role, Role.id == user_roles.c.role_id)
                                          .where(Role.code.in_(["contributor", "editor", "reviewer", "content_manager"])))).order_by(User.email)
    rows, meta = await paginate(session, stmt, pager)
    return ok([_uo(u) for u in rows], "Contributors retrieved", meta)


router.include_router(contributors)


class RoleOut(ORM):
    code: str
    name: str
    description: str
    is_system: bool
    permissions: list[str]


class RoleIn(InModel):
    code: str = Field(pattern=r"^[a-z][a-z0-9_]{2,40}$")
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=255)
    permissions: list[str] = Field(default_factory=list)


class RolePermsIn(InModel):
    permissions: list[str]


def _ro(r: Role) -> RoleOut:
    return RoleOut(code=r.code, name=r.name, description=r.description, is_system=r.is_system, permissions=sorted(p.code for p in r.permissions))


async def _perms_by_code(session: AsyncSession, codes: list[str]) -> list[Permission]:
    rows = (await session.execute(select(Permission).where(Permission.code.in_(codes)))).scalars().all()
    missing = set(codes) - {p.code for p in rows}
    if missing:
        raise ValidationFailedError("Unknown permissions", details=sorted(missing))
    return list(rows)


roles = APIRouter(tags=["Admin · Roles"], responses=ERROR_RESPONSES)


@roles.get("/roles", response_model=Envelope[list[RoleOut]])
async def list_roles(session: Session, user: Annotated[User, Depends(require_permission("role.read"))]):
    return ok([_ro(r) for r in (await session.execute(select(Role).order_by(Role.code))).scalars()], "Roles retrieved")


@roles.get("/permissions", response_model=Envelope[list[dict]])
async def list_permissions(session: Session, user: Annotated[User, Depends(require_permission("role.read"))]):
    return ok([{"code": p.code, "description": p.description} for p in (await session.execute(select(Permission).order_by(Permission.code))).scalars()])


@roles.post("/roles", response_model=Envelope[RoleOut], status_code=201)
async def create_role(body: RoleIn, session: Session, actor: Annotated[User, Depends(require_permission("role.manage"))]):
    if (await session.execute(select(Role.id).where(Role.code == body.code))).first():
        raise ConflictError("Role code already exists")
    perms = await _perms_by_code(session, body.permissions)
    if not {p.code for p in perms} <= actor.permission_codes:
        raise ForbiddenError("You cannot grant permissions you do not hold", code="ESCALATION_BLOCKED")
    r = Role(code=body.code, name=body.name, description=body.description, is_system=False)
    r.permissions = perms
    session.add(r)
    await session.flush()
    await record_audit(session, actor.id, "role.create", "role", r.id, after={"code": r.code, "permissions": body.permissions})
    await session.commit()
    return ok(_ro(r), "Role created")


@roles.put("/roles/{code}/permissions", response_model=Envelope[RoleOut])
async def set_role_permissions(code: str, body: RolePermsIn, session: Session, actor: Annotated[User, Depends(require_permission("role.manage"))]):
    r = (await session.execute(select(Role).where(Role.code == code))).scalar_one_or_none()
    if not r:
        raise NotFoundError("Role not found")
    if r.code == "super_admin":
        raise ForbiddenError("The super_admin role cannot be modified", code="PROTECTED_ROLE")
    perms = await _perms_by_code(session, body.permissions)
    if not {p.code for p in perms} <= actor.permission_codes:
        raise ForbiddenError("You cannot grant permissions you do not hold", code="ESCALATION_BLOCKED")
    before = sorted(p.code for p in r.permissions)
    r.permissions = perms
    # holders' effective permissions changed
    for uid in (await session.execute(select(user_roles.c.user_id).where(user_roles.c.role_id == r.id))).scalars():
        (await session.get(User, uid)).token_version += 1
    await record_audit(session, actor.id, "role.set_permissions", "role", r.id, before={"permissions": before}, after={"permissions": body.permissions})
    await session.commit()
    return ok(_ro(r), "Role permissions updated")


@roles.delete("/roles/{code}", response_model=Envelope[None])
async def delete_role(code: str, session: Session, actor: Annotated[User, Depends(require_permission("role.manage"))]):
    r = (await session.execute(select(Role).where(Role.code == code))).scalar_one_or_none()
    if not r:
        raise NotFoundError("Role not found")
    if r.is_system:
        raise ForbiddenError("System roles cannot be deleted", code="PROTECTED_ROLE")
    if (await session.execute(select(func.count()).select_from(user_roles).where(user_roles.c.role_id == r.id))).scalar_one():
        raise ConflictError("Role is still assigned to users", code="IN_USE")
    await session.delete(r)
    await record_audit(session, actor.id, "role.delete", "role", r.id, before={"code": code})
    await session.commit()
    return ok(None, "Role deleted")


router.include_router(roles)

# ------------------------------------------------------------------ settings & audit
settings_router = APIRouter(prefix="/settings", tags=["Admin · Settings"], responses=ERROR_RESPONSES)


class SettingIn(InModel):
    value: Any


@settings_router.get("", response_model=Envelope[list[dict]])
async def list_settings(session: Session, user: Annotated[User, Depends(require_permission("settings.manage"))]):
    out = []
    for key, (d, default) in known_settings().items():
        out.append({"key": key, "value": await get_setting(session, key), "default": default, "description": d.description})
    return ok(out, "Settings retrieved")


@settings_router.put("/{key}", response_model=Envelope[dict])
async def put_setting(key: str, body: SettingIn, session: Session, user: Annotated[User, Depends(require_permission("settings.manage"))]):
    old = await get_setting(session, key) if key in known_settings() else None
    await set_setting(session, key, body.value, user.id)
    await record_audit(session, user.id, "settings.update", "system_setting", key, before={"value": old}, after={"value": body.value})
    await session.commit()
    return ok({"key": key, "value": body.value}, "Setting updated")


router.include_router(settings_router)
audit = APIRouter(prefix="/audit-logs", tags=["Admin · Audit"], responses=ERROR_RESPONSES)


@audit.get("", response_model=Envelope[list[dict]], summary="Audit log (read-only)")
async def audit_logs(session: Session, pager: Pager, user: Annotated[User, Depends(require_permission("audit.read"))],
                     actor_id: uuid.UUID | None = None, action: str | None = None, entity_type: str | None = None,
                     entity_id: str | None = None, since: datetime | None = None, until: datetime | None = None):
    stmt = select(AuditLog).order_by(AuditLog.created_at.desc())
    for col, val in ((AuditLog.actor_id, actor_id), (AuditLog.action, action), (AuditLog.entity_type, entity_type), (AuditLog.entity_id, entity_id)):
        if val is not None:
            stmt = stmt.where(col == val)
    if since:
        stmt = stmt.where(AuditLog.created_at >= since)
    if until:
        stmt = stmt.where(AuditLog.created_at <= until)
    rows, meta = await paginate(session, stmt, pager)
    return ok([{c.key: getattr(a, c.key) for c in a.__table__.columns} for a in rows], "Audit logs retrieved", meta)


router.include_router(audit)

# ------------------------------------------------------------------ cover image upload
@router.post("/literature/{work_id}/cover", response_model=Envelope[dict], tags=["Admin · Literature"], responses=ERROR_RESPONSES)
async def upload_cover(work_id: uuid.UUID, session: Session, user: Annotated[User, Depends(require_permission("literature.update"))],
                       file: UploadFile = File(...)):
    work = await session.get(LiteraryWork, work_id)
    if not work or work.deleted_at:
        raise NotFoundError("Literary work not found")
    data = await file.read(3 * 1024 * 1024 + 1)
    ctype = file.content_type or ""
    validate_image(data, ctype)
    ext = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}[ctype]
    key = f"covers/{work.id}.{ext}"
    await get_storage().put(key, data, ctype)
    work.cover_image = key
    await record_audit(session, user.id, "literature.cover", "literary_work", work.id, after={"cover_image": key})
    await session.commit()
    return ok({"cover_image": key}, "Cover uploaded")
