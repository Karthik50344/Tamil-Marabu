import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, Uuid, text,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.constants import (
    AttributionStatus, AuthorRole, ContentStatus, STRUCTURE_TYPES, UNIT_TYPES, WORK_TYPES, SECTION_TYPES,
)
from app.core.database import Base, Timestamps, UUIDPrimaryKey
from app.modules.common import ContentMixin, SoftDeleteMixin, content_checks, enum_check


class Author(UUIDPrimaryKey, Timestamps, ContentMixin, SoftDeleteMixin, Base):
    __tablename__ = "authors"
    slug: Mapped[str] = mapped_column(String(160), unique=True)
    name_ta: Mapped[str] = mapped_column(String(255))
    name_en: Mapped[str | None] = mapped_column(String(255))
    alternate_names: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list, server_default=text("'{}'"))
    biography_ta: Mapped[str | None] = mapped_column(Text)
    biography_en: Mapped[str | None] = mapped_column(Text)
    period_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("literary_periods.id", ondelete="SET NULL"))
    period_note: Mapped[str | None] = mapped_column(Text)  # approximate period, hedged wording
    __table_args__ = content_checks()


class LiteraryWork(UUIDPrimaryKey, Timestamps, ContentMixin, SoftDeleteMixin, Base):
    __tablename__ = "literary_works"
    slug: Mapped[str] = mapped_column(String(160), unique=True)
    title_ta: Mapped[str] = mapped_column(String(255))
    title_en: Mapped[str | None] = mapped_column(String(255))
    alternate_titles: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list, server_default=text("'{}'"))
    short_description_ta: Mapped[str | None] = mapped_column(Text)
    short_description_en: Mapped[str | None] = mapped_column(Text)
    detailed_description_ta: Mapped[str | None] = mapped_column(Text)
    detailed_description_en: Mapped[str | None] = mapped_column(Text)
    work_type: Mapped[str] = mapped_column(String(32), default="poem_collection")
    literary_period_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("literary_periods.id", ondelete="SET NULL"), index=True)
    original_language: Mapped[str] = mapped_column(String(5), ForeignKey("languages.code"), default="ta")
    structure_type: Mapped[str] = mapped_column(String(24), default="hierarchical")
    content_status: Mapped[str] = mapped_column(String(16), default=ContentStatus.COMPLETE.value)
    attribution_status: Mapped[str] = mapped_column(String(16), default=AttributionStatus.UNKNOWN.value)
    historical_context: Mapped[str | None] = mapped_column(Text)
    cover_image: Mapped[str | None] = mapped_column(String(255))  # storage key
    is_featured: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    featured_rank: Mapped[int] = mapped_column(Integer, default=0, server_default="0")

    categories: Mapped[list["WorkCategory"]] = relationship(back_populates="work", lazy="selectin", cascade="all, delete-orphan")
    authors: Mapped[list["WorkAuthor"]] = relationship(back_populates="work", lazy="selectin", cascade="all, delete-orphan")
    genres: Mapped[list["WorkGenre"]] = relationship(lazy="selectin", cascade="all, delete-orphan")

    __table_args__ = content_checks() + (
        enum_check("content_status", ContentStatus),
        enum_check("attribution_status", AttributionStatus),
        enum_check("work_type", WORK_TYPES),
        enum_check("structure_type", STRUCTURE_TYPES),
        Index("ix_literary_works_listing", "publication_status", "published_at"),
    )


class WorkCategory(Base):
    __tablename__ = "work_categories"
    work_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("literary_works.id", ondelete="CASCADE"), primary_key=True)
    category_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("literature_categories.id", ondelete="RESTRICT"), primary_key=True, index=True)
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False)
    work: Mapped[LiteraryWork] = relationship(back_populates="categories")


class WorkGenre(Base):
    __tablename__ = "work_genres"
    work_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("literary_works.id", ondelete="CASCADE"), primary_key=True)
    genre_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("genres.id", ondelete="RESTRICT"), primary_key=True, index=True)


class WorkAuthor(UUIDPrimaryKey, Base):
    __tablename__ = "work_authors"
    work_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("literary_works.id", ondelete="CASCADE"), index=True)
    author_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("authors.id", ondelete="RESTRICT"), index=True)
    role: Mapped[str] = mapped_column(String(24), default=AuthorRole.AUTHOR.value)
    attribution_status: Mapped[str] = mapped_column(String(16), default=AttributionStatus.UNKNOWN.value)
    confidence_note: Mapped[str | None] = mapped_column(Text)
    work: Mapped[LiteraryWork] = relationship(back_populates="authors")
    author: Mapped[Author | None] = relationship(lazy="selectin")
    __table_args__ = (
        enum_check("role", AuthorRole),
        enum_check("attribution_status", AttributionStatus),
        CheckConstraint("author_id IS NOT NULL OR role = 'unknown_author'", name="author_required"),
        UniqueConstraint("work_id", "author_id", "role", name="uq_work_authors_work_author_role"),
    )


class LiteraryCollection(UUIDPrimaryKey, Timestamps, ContentMixin, Base):
    __tablename__ = "literary_collections"
    slug: Mapped[str] = mapped_column(String(160), unique=True)
    name_ta: Mapped[str] = mapped_column(String(255))
    name_en: Mapped[str] = mapped_column(String(255))
    description_ta: Mapped[str | None] = mapped_column(Text)
    description_en: Mapped[str | None] = mapped_column(Text)
    category_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("literature_categories.id", ondelete="SET NULL"), index=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    works: Mapped[list["CollectionWork"]] = relationship(back_populates="collection", cascade="all, delete-orphan")
    __table_args__ = content_checks()


class CollectionWork(Base):
    __tablename__ = "collection_works"
    collection_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("literary_collections.id", ondelete="CASCADE"), primary_key=True)
    work_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("literary_works.id", ondelete="CASCADE"), primary_key=True, index=True)
    sequence: Mapped[int] = mapped_column(Integer, default=0)
    collection: Mapped[LiteraryCollection] = relationship(back_populates="works")


class LiterarySection(UUIDPrimaryKey, Timestamps, ContentMixin, Base):
    """Flexible container (book / chapter / canto / decad ...). Nests arbitrarily via parent_id."""
    __tablename__ = "literary_sections"
    work_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("literary_works.id", ondelete="CASCADE"))
    parent_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("literary_sections.id", ondelete="CASCADE"), index=True)
    sequence: Mapped[int] = mapped_column(Integer, default=0)
    title_ta: Mapped[str] = mapped_column(String(255))
    title_en: Mapped[str | None] = mapped_column(String(255))
    description_ta: Mapped[str | None] = mapped_column(Text)
    description_en: Mapped[str | None] = mapped_column(Text)
    structure_type: Mapped[str] = mapped_column(String(16), default="section")
    content_status: Mapped[str] = mapped_column(String(16), default=ContentStatus.COMPLETE.value)
    source_edition_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("source_editions.id", ondelete="SET NULL"))
    source_locator: Mapped[str | None] = mapped_column(String(255))
    __table_args__ = content_checks() + (
        enum_check("content_status", ContentStatus),
        enum_check("structure_type", SECTION_TYPES),
        CheckConstraint("parent_id IS NULL OR parent_id <> id", name="no_self_parent"),
        Index("ix_literary_sections_work_parent_seq", "work_id", "parent_id", "sequence"),
    )


class LiteraryUnit(UUIDPrimaryKey, Timestamps, ContentMixin, SoftDeleteMixin, Base):
    """The smallest citable piece of literature: a couplet, verse, poem, fragment or prose passage."""
    __tablename__ = "literary_units"
    work_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("literary_works.id", ondelete="CASCADE"))
    section_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("literary_sections.id", ondelete="SET NULL"), index=True)
    sequence: Mapped[int] = mapped_column(Integer, default=0)
    unit_number: Mapped[str | None] = mapped_column(String(32))
    unit_type: Mapped[str] = mapped_column(String(16), default="verse")
    title_ta: Mapped[str | None] = mapped_column(String(255))
    title_en: Mapped[str | None] = mapped_column(String(255))
    description_ta: Mapped[str | None] = mapped_column(Text)
    description_en: Mapped[str | None] = mapped_column(Text)
    content_status: Mapped[str] = mapped_column(String(16), default=ContentStatus.COMPLETE.value)
    source_edition_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("source_editions.id", ondelete="SET NULL"))
    source_locator: Mapped[str | None] = mapped_column(String(255))
    __table_args__ = content_checks() + (
        enum_check("content_status", ContentStatus),
        enum_check("unit_type", UNIT_TYPES),
        UniqueConstraint("work_id", "section_id", "unit_number", name="uq_literary_units_number", postgresql_nulls_not_distinct=True),
        Index("ix_literary_units_work_section_seq", "work_id", "section_id", "sequence"),
    )
