"""Editorial workflow: revisions, review tasks, approvals and publication rules."""
import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.constants import (
    ACCEPTABLE_PERMISSIONS, ContentOrigin, PublicationStatus as PS, ReviewTaskStatus, VerificationStatus as VS,
)
from app.core.exceptions import ForbiddenError, WorkflowError
from app.modules.administration.settings_service import get_setting
from app.modules.audit.service import diff, record_audit, snapshot
from app.modules.auth.models import User
from app.modules.review.models import ContentApproval, ContentReviewTask, ContentRevision
from app.modules.review.registry import entity_info, get_entity, resolve_work_id
from app.modules.sources.models import ContentCitation, SourceEdition

log = logging.getLogger("app.workflow")


async def next_revision_number(session: AsyncSession, entity_type: str, entity_id: uuid.UUID) -> tuple[int, uuid.UUID | None]:
    row = (await session.execute(
        select(ContentRevision.revision_number, ContentRevision.id)
        .where(ContentRevision.entity_type == entity_type, ContentRevision.entity_id == entity_id)
        .order_by(ContentRevision.revision_number.desc()).limit(1))).first()
    return (row[0] + 1, row[1]) if row else (1, None)


async def record_revision(session: AsyncSession, user: User | None, entity_type: str, obj: Any,
                          before: dict | None = None, summary: str | None = None) -> ContentRevision:
    snap = snapshot(obj)
    number, prev_id = await next_revision_number(session, entity_type, obj.id)
    rev = ContentRevision(
        entity_type=entity_type, entity_id=obj.id, revision_number=number, previous_revision_id=prev_id,
        snapshot=snap, changes=diff(before, snap) if before else {}, change_summary=summary,
        changed_by_id=user.id if user else None)
    session.add(rev)
    await session.flush()
    return rev


async def _reindex(session: AsyncSession, entity_type: str, obj: Any) -> None:
    from app.modules.search.indexer import on_content_changed
    await on_content_changed(session, entity_type, obj)


# ---------------------------------------------------------------- publication rules
async def citation_count(session: AsyncSession, entity_type: str, entity_id: uuid.UUID) -> int:
    return (await session.execute(select(func.count()).select_from(ContentCitation).where(
        ContentCitation.entity_type == entity_type, ContentCitation.entity_id == entity_id))).scalar_one()


async def publication_problems(session: AsyncSession, entity_type: str, obj: Any) -> list[str]:
    """Returns every reason this item may not be published (empty list = publishable)."""
    info = entity_info(entity_type)
    problems: list[str] = []
    if getattr(obj, "content_origin", None) == ContentOrigin.DEMO.value:
        problems.append("Demo/illustrative content can never be published")
    cites = await citation_count(session, entity_type, obj.id)
    src_id = getattr(obj, "source_edition_id", None)
    if info.needs_provenance and await get_setting(session, "review.require_provenance") and not (src_id or cites):
        problems.append("A source edition or at least one citation is required before publishing")
    if getattr(obj, "verification_status", None) == VS.VERIFIED.value and not (src_id or cites):
        problems.append("Content cannot be 'verified' without a source or citation")
    if src_id:
        src = await session.get(SourceEdition, src_id)
        if src and src.permission_status in ("pending", "not_granted"):
            problems.append("The linked source edition does not have permission for reuse")
    if info.restricted_rights and getattr(obj, "permission_status", None) not in ACCEPTABLE_PERMISSIONS:
        problems.append("Copyright permission must be recorded (public_domain, permission_granted or licensed) before publishing")
    if entity_type == "text_version" and not obj.original_text.strip():
        problems.append("Original text is empty")
    return problems


# ---------------------------------------------------------------- transitions
async def submit_for_review(session: AsyncSession, user: User, entity_type: str, entity_id: uuid.UUID, note: str | None) -> ContentReviewTask:
    obj = await get_entity(session, entity_type, entity_id, for_update=True)
    if obj.publication_status != PS.DRAFT.value:
        raise WorkflowError(f"Only draft content can be submitted for review (current: {obj.publication_status})")
    rev = await record_revision(session, user, entity_type, obj, summary="Submitted for review")
    task = ContentReviewTask(entity_type=entity_type, entity_id=obj.id, work_id=await resolve_work_id(session, entity_type, obj),
                             requested_by_id=user.id, submitted_revision_id=rev.id, submission_note=note)
    session.add(task)
    obj.publication_status = PS.UNDER_REVIEW.value
    obj.updated_by_id = user.id
    await record_audit(session, user.id, "content.submit_review", entity_type, obj.id, reason=note)
    await session.commit()
    log.info("content_submitted", extra={"entity_type": entity_type, "entity_id": str(obj.id)})
    return task


async def _open_task(session: AsyncSession, entity_type: str, entity_id: uuid.UUID) -> ContentReviewTask | None:
    return (await session.execute(select(ContentReviewTask).where(
        ContentReviewTask.entity_type == entity_type, ContentReviewTask.entity_id == entity_id,
        ContentReviewTask.status == ReviewTaskStatus.OPEN.value).order_by(ContentReviewTask.submitted_at.desc()).limit(1))).scalar_one_or_none()


async def approve(session: AsyncSession, user: User, entity_type: str, entity_id: uuid.UUID, notes: str | None,
                  verification_status: str | None = None) -> Any:
    info = entity_info(entity_type)
    if info.approve_permission and info.approve_permission not in user.permission_codes:
        raise ForbiddenError(f"'{info.approve_permission}' permission is required to approve this content type")
    obj = await get_entity(session, entity_type, entity_id, for_update=True)
    if obj.publication_status != PS.UNDER_REVIEW.value:
        raise WorkflowError(f"Only content under review can be approved (current: {obj.publication_status})")
    if getattr(obj, "content_origin", None) == ContentOrigin.DEMO.value:
        raise WorkflowError("Demo/illustrative content can never be approved or published", code="PUBLICATION_BLOCKED",
                            details=["Demo/illustrative content can never be published"])
    task = await _open_task(session, entity_type, entity_id)
    creator = obj.created_by_id
    if await get_setting(session, "review.enforce_four_eyes") and user.id in {creator, task.requested_by_id if task else None}:
        raise WorkflowError("The approver must be different from the person who created or submitted the content",
                            code="FOUR_EYES_REQUIRED")
    before = snapshot(obj)
    obj.publication_status = PS.APPROVED.value
    obj.updated_by_id = user.id
    if verification_status:
        obj.verification_status = verification_status
    problems = []
    if obj.verification_status == VS.VERIFIED.value:
        problems = [p for p in await publication_problems(session, entity_type, obj) if "verified" in p]
    if problems:
        raise WorkflowError(problems[0])
    rev = await record_revision(session, user, entity_type, obj, before, "Approved")
    now = datetime.now(UTC)
    if task is None:
        task = ContentReviewTask(entity_type=entity_type, entity_id=obj.id, work_id=await resolve_work_id(session, entity_type, obj))
        session.add(task)
        await session.flush()
    task.status, task.resolved_at, task.resolved_by_id, task.review_notes = ReviewTaskStatus.APPROVED.value, now, user.id, notes
    session.add(ContentApproval(task_id=task.id, entity_type=entity_type, entity_id=obj.id, revision_id=rev.id,
                                decision="approved", approver_id=user.id, notes=notes))
    await record_audit(session, user.id, "content.approve", entity_type, obj.id, reason=notes,
                       before={"publication_status": before["publication_status"]}, after={"publication_status": "approved"})
    await session.commit()
    return obj


async def reject(session: AsyncSession, user: User, entity_type: str, entity_id: uuid.UUID, notes: str) -> Any:
    info = entity_info(entity_type)
    if info.approve_permission and info.approve_permission not in user.permission_codes:
        raise ForbiddenError(f"'{info.approve_permission}' permission is required to reject this content type")
    obj = await get_entity(session, entity_type, entity_id, for_update=True)
    if obj.publication_status != PS.UNDER_REVIEW.value:
        raise WorkflowError(f"Only content under review can be rejected (current: {obj.publication_status})")
    task = await _open_task(session, entity_type, entity_id)
    now = datetime.now(UTC)
    obj.publication_status = PS.DRAFT.value
    obj.updated_by_id = user.id
    if task is None:
        task = ContentReviewTask(entity_type=entity_type, entity_id=obj.id, work_id=await resolve_work_id(session, entity_type, obj))
        session.add(task)
        await session.flush()
    task.status, task.resolved_at, task.resolved_by_id, task.review_notes = ReviewTaskStatus.REJECTED.value, now, user.id, notes
    session.add(ContentApproval(task_id=task.id, entity_type=entity_type, entity_id=obj.id, decision="rejected",
                                approver_id=user.id, notes=notes))
    await record_audit(session, user.id, "content.reject", entity_type, obj.id, reason=notes)
    await session.commit()
    return obj


async def publish(session: AsyncSession, user: User, entity_type: str, entity_id: uuid.UUID, *, commit: bool = True) -> Any:
    obj = await get_entity(session, entity_type, entity_id, for_update=True)
    require_approval = await get_setting(session, "review.require_approval_before_publish")
    allowed_from = {PS.APPROVED.value} if require_approval else {PS.APPROVED.value, PS.DRAFT.value}
    if obj.publication_status == PS.PUBLISHED.value:
        raise WorkflowError("Content is already published")
    if obj.publication_status not in allowed_from:
        raise WorkflowError(f"Content must be approved before publishing (current: {obj.publication_status})")
    problems = await publication_problems(session, entity_type, obj)
    if problems:
        raise WorkflowError("Content cannot be published", details=problems, code="PUBLICATION_BLOCKED")
    before = snapshot(obj)
    obj.publication_status, obj.published_at, obj.updated_by_id = PS.PUBLISHED.value, datetime.now(UTC), user.id
    await record_revision(session, user, entity_type, obj, before, "Published")
    await record_audit(session, user.id, "content.publish", entity_type, obj.id,
                       before={"publication_status": before["publication_status"]}, after={"publication_status": "published"})
    await _reindex(session, entity_type, obj)
    if commit:
        await session.commit()
    return obj


async def archive(session: AsyncSession, user: User, entity_type: str, entity_id: uuid.UUID, reason: str | None) -> Any:
    obj = await get_entity(session, entity_type, entity_id, for_update=True)
    if obj.publication_status == PS.ARCHIVED.value:
        raise WorkflowError("Content is already archived")
    before = snapshot(obj)
    obj.publication_status, obj.updated_by_id = PS.ARCHIVED.value, user.id
    await record_revision(session, user, entity_type, obj, before, reason or "Archived")
    await record_audit(session, user.id, "content.archive", entity_type, obj.id, reason=reason,
                       before={"publication_status": before["publication_status"]}, after={"publication_status": "archived"})
    await _reindex(session, entity_type, obj)
    await session.commit()
    return obj


async def restore(session: AsyncSession, user: User, entity_type: str, entity_id: uuid.UUID) -> Any:
    obj = await get_entity(session, entity_type, entity_id, for_update=True)
    if obj.publication_status != PS.ARCHIVED.value:
        raise WorkflowError("Only archived content can be restored")
    obj.publication_status, obj.updated_by_id, obj.published_at = PS.DRAFT.value, user.id, None
    await record_audit(session, user.id, "content.restore", entity_type, obj.id)
    await session.commit()
    return obj


async def bulk_publish(session: AsyncSession, user: User, items: list[tuple[str, uuid.UUID]]) -> list[dict]:
    """Publishes each item independently inside a savepoint; failures are reported, not fatal."""
    results = []
    for entity_type, entity_id in items:
        try:
            async with session.begin_nested():
                await publish(session, user, entity_type, entity_id, commit=False)
            results.append({"entity_type": entity_type, "id": str(entity_id), "published": True})
        except Exception as exc:  # noqa: BLE001 - reported per item
            msg = getattr(exc, "message", "Could not publish")
            results.append({"entity_type": entity_type, "id": str(entity_id), "published": False,
                            "reason": msg, "details": getattr(exc, "details", [])})
    await record_audit(session, user.id, "content.bulk_publish", "bulk", None,
                       after={"requested": len(items), "published": sum(r["published"] for r in results)})
    await session.commit()
    return results


async def reset_after_edit(session: AsyncSession, obj: Any) -> None:
    """Editing approved/published content returns it to draft so unreviewed changes never go public."""
    if obj.publication_status in (PS.APPROVED.value, PS.PUBLISHED.value, PS.UNDER_REVIEW.value) \
            and await get_setting(session, "review.edit_resets_status"):
        obj.publication_status, obj.published_at = PS.DRAFT.value, None
        if hasattr(obj, "verification_status") and obj.verification_status == VS.VERIFIED.value:
            obj.verification_status = VS.NEEDS_REVIEW.value
        # an open task for the old state is cancelled
        tasks = (await session.execute(select(ContentReviewTask).where(
            ContentReviewTask.entity_id == obj.id, ContentReviewTask.status == ReviewTaskStatus.OPEN.value))).scalars().all()
        for t in tasks:
            t.status, t.resolved_at = ReviewTaskStatus.CANCELLED.value, datetime.now(UTC)
