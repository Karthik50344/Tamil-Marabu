"""Shared model mixins and helpers."""
import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.constants import ContentOrigin, PublicationStatus, VerificationStatus


def enum_check(column: str, enum_cls: type[StrEnum] | tuple[str, ...], name: str | None = None) -> CheckConstraint:
    values = [e.value for e in enum_cls] if not isinstance(enum_cls, tuple) else list(enum_cls)
    quoted = ", ".join(f"'{v}'" for v in values)
    return CheckConstraint(f"{column} IN ({quoted})", name=name or column)


def content_checks() -> tuple[CheckConstraint, ...]:
    """Table-level rules shared by every publishable content table."""
    return (
        enum_check("publication_status", PublicationStatus),
        enum_check("verification_status", VerificationStatus),
        enum_check("content_origin", ContentOrigin),
        # Demo/illustrative content can never reach an approved or published state.
        CheckConstraint(
            "NOT (content_origin = 'demo' AND publication_status IN ('approved', 'published'))",
            name="demo_never_published",
        ),
    )


class ContentMixin:
    """Review/publication metadata for content that passes through the editorial workflow."""
    publication_status: Mapped[str] = mapped_column(String(20), default=PublicationStatus.DRAFT.value, index=True)
    verification_status: Mapped[str] = mapped_column(String(20), default=VerificationStatus.NEEDS_REVIEW.value)
    content_origin: Mapped[str] = mapped_column(String(12), default=ContentOrigin.EDITORIAL.value)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"))
    updated_by_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"))


class SoftDeleteMixin:
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
