import uuid
from datetime import date

from sqlalchemy import CheckConstraint, Date, ForeignKey, Index, SmallInteger, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.constants import CITABLE_ENTITIES, PermissionStatus
from app.core.database import Base, Timestamps, UUIDPrimaryKey
from app.modules.common import SoftDeleteMixin, enum_check


class SourceEdition(UUIDPrimaryKey, Timestamps, SoftDeleteMixin, Base):
    __tablename__ = "source_editions"
    title: Mapped[str] = mapped_column(String(500))
    author_editor: Mapped[str | None] = mapped_column(String(500))
    publisher: Mapped[str | None] = mapped_column(String(255))
    publication_year: Mapped[int | None] = mapped_column(SmallInteger)
    edition_details: Mapped[str | None] = mapped_column(String(255))
    url: Mapped[str | None] = mapped_column(String(1000))
    isbn: Mapped[str | None] = mapped_column(String(32))
    other_identifier: Mapped[str | None] = mapped_column(String(255))
    copyright_owner: Mapped[str | None] = mapped_column(String(255))
    license_type: Mapped[str | None] = mapped_column(String(100))
    permission_status: Mapped[str] = mapped_column(String(24), default=PermissionStatus.UNKNOWN.value)
    access_date: Mapped[date | None] = mapped_column(Date)
    bibliographic_notes: Mapped[str | None] = mapped_column(Text)
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"))
    __table_args__ = (
        enum_check("permission_status", PermissionStatus),
        CheckConstraint("publication_year IS NULL OR publication_year BETWEEN 1 AND 2200", name="year_range"),
    )


class ContentCitation(UUIDPrimaryKey, Timestamps, Base):
    """Links a source to the exact content it supports.

    (entity_type, entity_id) is polymorphic, so referential integrity of the target is enforced in the
    service layer; the source edition itself is a real foreign key.
    """
    __tablename__ = "content_citations"
    source_edition_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("source_editions.id", ondelete="RESTRICT"), index=True)
    entity_type: Mapped[str] = mapped_column(String(32))
    entity_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    page_number: Mapped[str | None] = mapped_column(String(64))
    volume: Mapped[str | None] = mapped_column(String(64))
    chapter: Mapped[str | None] = mapped_column(String(128))
    poem_number: Mapped[str | None] = mapped_column(String(64))
    manuscript_identifier: Mapped[str | None] = mapped_column(String(255))
    url: Mapped[str | None] = mapped_column(String(1000))
    note: Mapped[str | None] = mapped_column(Text)
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"))
    __table_args__ = (
        enum_check("entity_type", CITABLE_ENTITIES),
        Index("ix_content_citations_entity", "entity_type", "entity_id"),
    )
