import uuid
from datetime import datetime
from typing import Literal

from pydantic import Field

from app.core.constants import (
    AttributionStatus, AuthorRole, ContentStatus, SECTION_TYPES, STRUCTURE_TYPES, UNIT_TYPES, WORK_TYPES,
)
from app.utils.schemas import ORM, InModel, partial

SLUG = Field(default=None, min_length=1, max_length=160, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
CONTENT_STATUS = Literal[tuple(e.value for e in ContentStatus)]  # type: ignore[valid-type]
ATTRIBUTION = Literal[tuple(e.value for e in AttributionStatus)]  # type: ignore[valid-type]
ROLE = Literal[tuple(e.value for e in AuthorRole)]  # type: ignore[valid-type]
# 'verified'/'reviewed' can only be set through the approval workflow, never through a plain write.
EDITABLE_VERIFICATION = Literal["needs_review", "fragmentary", "disputed", "awaiting_source"]
ORIGIN = Literal["editorial", "demo"]


class WorkAuthorIn(InModel):
    author_id: uuid.UUID | None = None
    role: ROLE = "author"
    attribution_status: ATTRIBUTION = "unknown"
    confidence_note: str | None = None


class WorkCreate(InModel):
    slug: str | None = SLUG
    title_ta: str = Field(min_length=1, max_length=255)
    title_en: str | None = Field(default=None, max_length=255)
    alternate_titles: list[str] = Field(default_factory=list, max_length=30)
    short_description_ta: str | None = None
    short_description_en: str | None = None
    detailed_description_ta: str | None = None
    detailed_description_en: str | None = None
    work_type: Literal[WORK_TYPES] = "poem_collection"  # type: ignore[valid-type]
    literary_period_id: uuid.UUID | None = None
    original_language: Literal["ta", "en"] = "ta"
    structure_type: Literal[STRUCTURE_TYPES] = "hierarchical"  # type: ignore[valid-type]
    content_status: CONTENT_STATUS = "complete"
    attribution_status: ATTRIBUTION = "unknown"
    historical_context: str | None = None
    verification_status: EDITABLE_VERIFICATION = "needs_review"
    content_origin: ORIGIN = "editorial"
    is_featured: bool = False
    featured_rank: int = 0
    category_ids: list[uuid.UUID] = Field(default_factory=list)
    primary_category_id: uuid.UUID | None = None
    genre_ids: list[uuid.UUID] = Field(default_factory=list)
    authors: list[WorkAuthorIn] = Field(default_factory=list)


class WorkAuthorOut(ORM):
    author_id: uuid.UUID | None
    role: str
    attribution_status: str
    confidence_note: str | None
    author_slug: str | None = None
    author_name_ta: str | None = None
    author_name_en: str | None = None


class WorkAdminOut(ORM):
    id: uuid.UUID
    slug: str
    title_ta: str
    title_en: str | None
    alternate_titles: list[str]
    short_description_ta: str | None
    short_description_en: str | None
    detailed_description_ta: str | None
    detailed_description_en: str | None
    work_type: str
    literary_period_id: uuid.UUID | None
    original_language: str
    structure_type: str
    content_status: str
    attribution_status: str
    historical_context: str | None
    cover_image: str | None
    is_featured: bool
    featured_rank: int
    publication_status: str
    verification_status: str
    content_origin: str
    published_at: datetime | None
    created_by_id: uuid.UUID | None
    updated_by_id: uuid.UUID | None
    created_at: datetime
    updated_at: datetime
    deleted_at: datetime | None
    category_ids: list[uuid.UUID] = []
    genre_ids: list[uuid.UUID] = []
    authors: list[WorkAuthorOut] = []


class Availability(ORM):
    has_original_text: bool = False
    translation_languages: list[str] = []
    explanation_languages: list[str] = []
    has_commentary: bool = False
    has_glossary: bool = False
    has_sources: bool = False


class WorkListItem(ORM):
    id: uuid.UUID
    slug: str
    title: str | None
    title_language: str | None
    title_ta: str
    title_en: str | None
    short_description: str | None
    short_description_language: str | None
    work_type: str
    content_status: str
    attribution_status: str
    verification_status: str
    literary_period_slug: str | None = None
    category_slugs: list[str] = []
    cover_image: str | None
    published_at: datetime | None


class WorkDetail(WorkListItem):
    alternate_titles: list[str]
    short_description_ta: str | None
    short_description_en: str | None
    detailed_description_ta: str | None
    detailed_description_en: str | None
    historical_context: str | None
    original_language: str
    structure_type: str
    period: dict | None = None
    categories: list[dict] = []
    genres: list[dict] = []
    authors: list[WorkAuthorOut] = []
    collections: list[dict] = []
    unit_count: int = 0
    section_count: int = 0
    availability: Availability = Availability()


class AuthorCreate(InModel):
    slug: str | None = SLUG
    name_ta: str = Field(min_length=1, max_length=255)
    name_en: str | None = Field(default=None, max_length=255)
    alternate_names: list[str] = Field(default_factory=list, max_length=30)
    biography_ta: str | None = None
    biography_en: str | None = None
    period_id: uuid.UUID | None = None
    period_note: str | None = None
    verification_status: EDITABLE_VERIFICATION = "needs_review"
    content_origin: ORIGIN = "editorial"


class AuthorAdminOut(ORM):
    id: uuid.UUID
    slug: str
    name_ta: str
    name_en: str | None
    alternate_names: list[str]
    biography_ta: str | None
    biography_en: str | None
    period_id: uuid.UUID | None
    period_note: str | None
    publication_status: str
    verification_status: str
    content_origin: str
    published_at: datetime | None
    created_at: datetime
    updated_at: datetime
    deleted_at: datetime | None


class AuthorOut(ORM):
    id: uuid.UUID
    slug: str
    name_ta: str
    name_en: str | None
    alternate_names: list[str]
    biography_ta: str | None
    biography_en: str | None
    period_note: str | None
    verification_status: str


class CollectionCreate(InModel):
    slug: str | None = SLUG
    name_ta: str = Field(min_length=1, max_length=255)
    name_en: str = Field(min_length=1, max_length=255)
    description_ta: str | None = None
    description_en: str | None = None
    category_id: uuid.UUID | None = None
    sort_order: int = 0
    publication_status: Literal["draft", "published", "archived"] = "draft"


class CollectionOut(ORM):
    id: uuid.UUID
    slug: str
    name_ta: str
    name_en: str
    description_ta: str | None
    description_en: str | None
    category_id: uuid.UUID | None
    sort_order: int
    publication_status: str | None = None
    work_count: int = 0


class CollectionWorkIn(InModel):
    work_id: uuid.UUID
    sequence: int = 0


class CollectionWorksIn(InModel):
    works: list[CollectionWorkIn] = Field(max_length=500)


class SectionCreate(InModel):
    work_id: uuid.UUID
    parent_id: uuid.UUID | None = None
    sequence: int = 0
    title_ta: str = Field(min_length=1, max_length=255)
    title_en: str | None = Field(default=None, max_length=255)
    description_ta: str | None = None
    description_en: str | None = None
    structure_type: Literal[SECTION_TYPES] = "section"  # type: ignore[valid-type]
    content_status: CONTENT_STATUS = "complete"
    source_edition_id: uuid.UUID | None = None
    source_locator: str | None = Field(default=None, max_length=255)
    verification_status: EDITABLE_VERIFICATION = "needs_review"
    content_origin: ORIGIN = "editorial"


class SectionAdminOut(ORM):
    id: uuid.UUID
    work_id: uuid.UUID
    parent_id: uuid.UUID | None
    sequence: int
    title_ta: str
    title_en: str | None
    description_ta: str | None
    description_en: str | None
    structure_type: str
    content_status: str
    source_edition_id: uuid.UUID | None
    source_locator: str | None
    publication_status: str
    verification_status: str
    content_origin: str
    created_at: datetime
    updated_at: datetime


class SectionOut(ORM):
    id: uuid.UUID
    work_id: uuid.UUID
    parent_id: uuid.UUID | None
    sequence: int
    title_ta: str
    title_en: str | None
    description_ta: str | None
    description_en: str | None
    structure_type: str
    content_status: str
    child_section_count: int = 0
    unit_count: int = 0


class UnitCreate(InModel):
    work_id: uuid.UUID
    section_id: uuid.UUID | None = None
    sequence: int = 0
    unit_number: str | None = Field(default=None, max_length=32)
    unit_type: Literal[UNIT_TYPES] = "verse"  # type: ignore[valid-type]
    title_ta: str | None = Field(default=None, max_length=255)
    title_en: str | None = Field(default=None, max_length=255)
    description_ta: str | None = None
    description_en: str | None = None
    content_status: CONTENT_STATUS = "complete"
    source_edition_id: uuid.UUID | None = None
    source_locator: str | None = Field(default=None, max_length=255)
    verification_status: EDITABLE_VERIFICATION = "needs_review"
    content_origin: ORIGIN = "editorial"


class UnitAdminOut(ORM):
    id: uuid.UUID
    work_id: uuid.UUID
    section_id: uuid.UUID | None
    sequence: int
    unit_number: str | None
    unit_type: str
    title_ta: str | None
    title_en: str | None
    description_ta: str | None
    description_en: str | None
    content_status: str
    source_edition_id: uuid.UUID | None
    source_locator: str | None
    publication_status: str
    verification_status: str
    content_origin: str
    published_at: datetime | None
    created_at: datetime
    updated_at: datetime
    deleted_at: datetime | None


class UnitOut(ORM):
    id: uuid.UUID
    work_id: uuid.UUID
    work_slug: str | None = None
    section_id: uuid.UUID | None
    sequence: int
    unit_number: str | None
    unit_type: str
    title_ta: str | None
    title_en: str | None
    description_ta: str | None
    description_en: str | None
    content_status: str
    verification_status: str
    breadcrumbs: list[dict] = []
    previous_unit_id: uuid.UUID | None = None
    next_unit_id: uuid.UUID | None = None
    availability: Availability = Availability()


WorkUpdate = partial(WorkCreate, "WorkUpdate")
AuthorUpdate = partial(AuthorCreate, "AuthorUpdate")
CollectionUpdate = partial(CollectionCreate, "CollectionUpdate")
SectionUpdate = partial(SectionCreate, "SectionUpdate")
UnitUpdate = partial(UnitCreate, "UnitUpdate")
