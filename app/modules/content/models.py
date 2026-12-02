import uuid

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Index, Integer, String, Text, UniqueConstraint, Uuid, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.constants import EXPLANATION_LEVELS, PermissionStatus, TextVersionType
from app.core.database import Base, Timestamps, UUIDPrimaryKey
from app.modules.common import ContentMixin, content_checks, enum_check


class TextVersion(UUIDPrimaryKey, Timestamps, ContentMixin, Base):
    """An edition of a unit's Tamil text.

    `original_text` is immutable (enforced by a database trigger): corrections are new versions.
    `normalized_text` is a separate, optional editorial field and never replaces the original.
    """
    __tablename__ = "text_versions"
    unit_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("literary_units.id", ondelete="CASCADE"), index=True)
    version_name: Mapped[str | None] = mapped_column(String(255))
    edition_name: Mapped[str | None] = mapped_column(String(255))
    version_type: Mapped[str] = mapped_column(String(32), default=TextVersionType.ORIGINAL_TRANSCRIPTION.value)
    original_text: Mapped[str] = mapped_column(Text)
    original_text_sha256: Mapped[str] = mapped_column(String(64))
    normalized_text: Mapped[str | None] = mapped_column(Text)
    editor_name: Mapped[str | None] = mapped_column(String(255))
    editor_author_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("authors.id", ondelete="SET NULL"))
    source_edition_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("source_editions.id", ondelete="SET NULL"))
    source_locator: Mapped[str | None] = mapped_column(String(255))
    version_number: Mapped[int] = mapped_column(Integer, default=1)
    supersedes_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("text_versions.id", ondelete="SET NULL"))
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False)
    __table_args__ = content_checks() + (
        enum_check("version_type", TextVersionType),
        CheckConstraint("length(trim(original_text)) > 0", name="original_not_blank"),
        CheckConstraint("version_number >= 1", name="version_positive"),
        UniqueConstraint("unit_id", "edition_name", "version_type", "version_number",
                         name="uq_text_versions_edition", postgresql_nulls_not_distinct=True),
        Index("uq_text_versions_one_primary", "unit_id", unique=True, postgresql_where=text("is_primary")),
    )


class Translation(UUIDPrimaryKey, Timestamps, ContentMixin, Base):
    __tablename__ = "translations"
    unit_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("literary_units.id", ondelete="CASCADE"), index=True)
    text_version_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("text_versions.id", ondelete="SET NULL"))
    target_language: Mapped[str] = mapped_column(String(5), ForeignKey("languages.code"))
    text: Mapped[str] = mapped_column(Text)
    translator_name: Mapped[str | None] = mapped_column(String(255))
    translator_author_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("authors.id", ondelete="SET NULL"))
    edition_name: Mapped[str | None] = mapped_column(String(255))
    source_edition_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("source_editions.id", ondelete="SET NULL"))
    source_locator: Mapped[str | None] = mapped_column(String(255))
    license_type: Mapped[str | None] = mapped_column(String(100))
    copyright_notice: Mapped[str | None] = mapped_column(Text)
    permission_status: Mapped[str] = mapped_column(String(24), default=PermissionStatus.UNKNOWN.value)
    version_number: Mapped[int] = mapped_column(Integer, default=1)
    __table_args__ = content_checks() + (
        enum_check("permission_status", PermissionStatus),
        CheckConstraint("length(trim(text)) > 0", name="text_not_blank"),
        UniqueConstraint("unit_id", "target_language", "translator_name", "edition_name", "version_number",
                         name="uq_translations_edition", postgresql_nulls_not_distinct=True),
    )


class Explanation(UUIDPrimaryKey, Timestamps, ContentMixin, Base):
    __tablename__ = "explanations"
    unit_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("literary_units.id", ondelete="CASCADE"), index=True)
    language: Mapped[str] = mapped_column(String(5), ForeignKey("languages.code"))
    level: Mapped[str] = mapped_column(String(16), default="simple")
    text: Mapped[str] = mapped_column(Text)
    author_name: Mapped[str | None] = mapped_column(String(255))
    author_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("authors.id", ondelete="SET NULL"))
    source_edition_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("source_editions.id", ondelete="SET NULL"))
    source_locator: Mapped[str | None] = mapped_column(String(255))
    license_type: Mapped[str | None] = mapped_column(String(100))
    permission_status: Mapped[str] = mapped_column(String(24), default=PermissionStatus.UNKNOWN.value)
    version_number: Mapped[int] = mapped_column(Integer, default=1)
    __table_args__ = content_checks() + (
        enum_check("level", EXPLANATION_LEVELS),
        enum_check("permission_status", PermissionStatus),
        CheckConstraint("length(trim(text)) > 0", name="text_not_blank"),
        UniqueConstraint("unit_id", "language", "level", "author_name", "version_number",
                         name="uq_explanations_version", postgresql_nulls_not_distinct=True),
    )


class Commentary(UUIDPrimaryKey, Timestamps, ContentMixin, Base):
    __tablename__ = "commentaries"
    unit_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("literary_units.id", ondelete="CASCADE"), index=True)
    title: Mapped[str | None] = mapped_column(String(255))
    text: Mapped[str] = mapped_column(Text)
    language: Mapped[str] = mapped_column(String(5), ForeignKey("languages.code"))
    commentator_name: Mapped[str | None] = mapped_column(String(255))
    commentator_author_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("authors.id", ondelete="SET NULL"))
    source_edition_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("source_editions.id", ondelete="SET NULL"))
    source_locator: Mapped[str | None] = mapped_column(String(255))
    attribution_note: Mapped[str | None] = mapped_column(Text)
    license_type: Mapped[str | None] = mapped_column(String(100))
    copyright_notice: Mapped[str | None] = mapped_column(Text)
    permission_status: Mapped[str] = mapped_column(String(24), default=PermissionStatus.UNKNOWN.value)
    version_number: Mapped[int] = mapped_column(Integer, default=1)
    __table_args__ = content_checks() + (
        enum_check("permission_status", PermissionStatus),
        CheckConstraint("length(trim(text)) > 0", name="text_not_blank"),
    )


class GlossaryEntry(UUIDPrimaryKey, Timestamps, ContentMixin, Base):
    __tablename__ = "glossary_entries"
    word: Mapped[str] = mapped_column(String(255))
    word_normalized: Mapped[str] = mapped_column(String(255), index=True)  # search form only
    meaning_en: Mapped[str | None] = mapped_column(Text)
    meaning_ta_simple: Mapped[str | None] = mapped_column(Text)
    part_of_speech: Mapped[str | None] = mapped_column(String(64))
    source_edition_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("source_editions.id", ondelete="SET NULL"))
    source_locator: Mapped[str | None] = mapped_column(String(255))
    __table_args__ = content_checks() + (
        CheckConstraint("meaning_en IS NOT NULL OR meaning_ta_simple IS NOT NULL", name="has_meaning"),
    )


class UnitGlossary(UUIDPrimaryKey, Base):
    """Links a glossary entry to a unit with the contextual meaning for that occurrence."""
    __tablename__ = "literary_unit_glossary"
    unit_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("literary_units.id", ondelete="CASCADE"), index=True)
    glossary_entry_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("glossary_entries.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    contextual_meaning_en: Mapped[str | None] = mapped_column(Text)
    contextual_meaning_ta: Mapped[str | None] = mapped_column(Text)
    __table_args__ = (UniqueConstraint("unit_id", "glossary_entry_id", "position", name="uq_unit_glossary_occurrence"),)
