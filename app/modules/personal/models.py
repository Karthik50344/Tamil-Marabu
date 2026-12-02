import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, Numeric, String, Text, UniqueConstraint, Uuid, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, Timestamps, UUIDPrimaryKey, utcnow


class Bookmark(UUIDPrimaryKey, Base):
    __tablename__ = "bookmarks"
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    work_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("literary_works.id", ondelete="CASCADE"))
    unit_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("literary_units.id", ondelete="CASCADE"))
    label: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    __table_args__ = (
        Index("uq_bookmarks_user_unit", "user_id", "unit_id", unique=True, postgresql_where=text("unit_id IS NOT NULL")),
        Index("uq_bookmarks_user_work", "user_id", "work_id", unique=True, postgresql_where=text("unit_id IS NULL")),
    )


class ReadingProgress(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "reading_progress"
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"))
    work_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("literary_works.id", ondelete="CASCADE"))
    last_unit_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("literary_units.id", ondelete="SET NULL"))
    last_section_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("literary_sections.id", ondelete="SET NULL"))
    progress_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=0)
    completed: Mapped[bool] = mapped_column(Boolean, default=False)
    last_read_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    __table_args__ = (
        UniqueConstraint("user_id", "work_id", name="uq_reading_progress_user_work"),
        CheckConstraint("progress_percent BETWEEN 0 AND 100", name="percent_range"),
    )


class ReadingHistory(UUIDPrimaryKey, Base):
    __tablename__ = "reading_history"
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"))
    work_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("literary_works.id", ondelete="CASCADE"))
    unit_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("literary_units.id", ondelete="CASCADE"))
    read_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    __table_args__ = (Index("ix_reading_history_user_read_at", "user_id", "read_at"),)


class PersonalNote(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "personal_notes"
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"))
    work_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("literary_works.id", ondelete="CASCADE"))
    unit_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("literary_units.id", ondelete="CASCADE"))
    body: Mapped[str] = mapped_column(Text)
    __table_args__ = (
        CheckConstraint("length(body) BETWEEN 1 AND 10000", name="body_length"),
        Index("ix_personal_notes_user_unit", "user_id", "unit_id"),
    )
