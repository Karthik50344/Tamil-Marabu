import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.constants import REVIEWABLE_ENTITIES, ReviewTaskStatus
from app.core.database import Base, UUIDPrimaryKey, utcnow
from app.modules.common import enum_check


class ContentRevision(UUIDPrimaryKey, Base):
    __tablename__ = "content_revisions"
    entity_type: Mapped[str] = mapped_column(String(32))
    entity_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    revision_number: Mapped[int] = mapped_column(Integer)
    previous_revision_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("content_revisions.id", ondelete="SET NULL"))
    snapshot: Mapped[dict] = mapped_column(JSONB)
    changes: Mapped[dict] = mapped_column(JSONB, default=dict)  # {field: {"old": ..., "new": ...}}
    change_summary: Mapped[str | None] = mapped_column(String(500))
    changed_by_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    __table_args__ = (
        enum_check("entity_type", REVIEWABLE_ENTITIES),
        UniqueConstraint("entity_type", "entity_id", "revision_number", name="uq_content_revisions_number"),
    )


class ContentReviewTask(UUIDPrimaryKey, Base):
    __tablename__ = "content_review_tasks"
    entity_type: Mapped[str] = mapped_column(String(32))
    entity_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    work_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("literary_works.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(16), default=ReviewTaskStatus.OPEN.value, index=True)
    requested_by_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"))
    assigned_to_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"))
    submitted_revision_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("content_revisions.id", ondelete="SET NULL"))
    submission_note: Mapped[str | None] = mapped_column(Text)
    review_notes: Mapped[str | None] = mapped_column(Text)
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolved_by_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"))
    __table_args__ = (
        enum_check("entity_type", REVIEWABLE_ENTITIES),
        enum_check("status", ReviewTaskStatus),
        Index("ix_content_review_tasks_entity", "entity_type", "entity_id"),
    )


class ContentApproval(UUIDPrimaryKey, Base):
    __tablename__ = "content_approvals"
    task_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("content_review_tasks.id", ondelete="CASCADE"), index=True)
    entity_type: Mapped[str] = mapped_column(String(32))
    entity_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    revision_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("content_revisions.id", ondelete="SET NULL"))
    decision: Mapped[str] = mapped_column(String(16))
    approver_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"))
    notes: Mapped[str | None] = mapped_column(Text)
    decided_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    __table_args__ = (enum_check("decision", ("approved", "rejected")),)
