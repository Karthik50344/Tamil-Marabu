"""Versioned JSON import/export document (schema_version 1.0). Original Tamil text is carried verbatim."""
import uuid
from typing import Literal

from pydantic import Field

from app.core.constants import (
    AttributionStatus, AuthorRole, ContentStatus, EXPLANATION_LEVELS, PermissionStatus, SECTION_TYPES, STRUCTURE_TYPES,
    TextVersionType, UNIT_TYPES, WORK_TYPES,
)
from app.utils.schemas import InModel

SCHEMA_VERSION = "1.0"
PERM = Literal[tuple(e.value for e in PermissionStatus)]  # type: ignore[valid-type]
CSTATUS = Literal[tuple(e.value for e in ContentStatus)]  # type: ignore[valid-type]


class ISource(InModel):
    key: str = Field(min_length=1, max_length=64)
    id: uuid.UUID | None = None
    title: str = Field(min_length=1, max_length=500)
    author_editor: str | None = None
    publisher: str | None = None
    publication_year: int | None = Field(default=None, ge=1, le=2200)
    edition_details: str | None = None
    url: str | None = None
    isbn: str | None = None
    other_identifier: str | None = None
    copyright_owner: str | None = None
    license_type: str | None = None
    permission_status: PERM = "unknown"
    bibliographic_notes: str | None = None


class IAuthor(InModel):
    id: uuid.UUID | None = None
    slug: str = Field(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$", max_length=160)
    name_ta: str
    name_en: str | None = None
    alternate_names: list[str] = []
    biography_ta: str | None = None
    biography_en: str | None = None
    period_note: str | None = None


class ITextVersion(InModel):
    id: uuid.UUID | None = None
    edition_name: str | None = None
    version_name: str | None = None
    version_type: Literal[tuple(e.value for e in TextVersionType)] = "original_transcription"  # type: ignore[valid-type]
    original_text: str = Field(min_length=1)
    normalized_text: str | None = None
    editor_name: str | None = None
    version_number: int = Field(default=1, ge=1)
    is_primary: bool = False
    source_key: str | None = None
    source_locator: str | None = None


class ITranslation(InModel):
    id: uuid.UUID | None = None
    target_language: Literal["ta", "en"]
    text: str = Field(min_length=1)
    translator_name: str | None = None
    edition_name: str | None = None
    source_key: str | None = None
    source_locator: str | None = None
    license_type: str | None = None
    copyright_notice: str | None = None
    permission_status: PERM = "unknown"
    version_number: int = Field(default=1, ge=1)


class IExplanation(InModel):
    id: uuid.UUID | None = None
    language: Literal["ta", "en"]
    level: Literal[EXPLANATION_LEVELS] = "simple"  # type: ignore[valid-type]
    text: str = Field(min_length=1)
    author_name: str | None = None
    source_key: str | None = None
    license_type: str | None = None
    permission_status: PERM = "unknown"
    version_number: int = Field(default=1, ge=1)


class ICommentary(InModel):
    id: uuid.UUID | None = None
    title: str | None = None
    text: str = Field(min_length=1)
    language: Literal["ta", "en"]
    commentator_name: str | None = None
    source_key: str | None = None
    attribution_note: str | None = None
    license_type: str | None = None
    copyright_notice: str | None = None
    permission_status: PERM = "unknown"
    version_number: int = Field(default=1, ge=1)


class IGlossary(InModel):
    word: str = Field(min_length=1, max_length=255)
    meaning_en: str | None = None
    meaning_ta_simple: str | None = None
    part_of_speech: str | None = None
    contextual_meaning_en: str | None = None
    contextual_meaning_ta: str | None = None
    position: int = 0


class IUnit(InModel):
    id: uuid.UUID | None = None
    key: str = Field(min_length=1, max_length=64)
    section_key: str | None = None
    sequence: int = 0
    unit_number: str | None = None
    unit_type: Literal[UNIT_TYPES] = "verse"  # type: ignore[valid-type]
    title_ta: str | None = None
    title_en: str | None = None
    content_status: CSTATUS = "complete"
    source_key: str | None = None
    source_locator: str | None = None
    text_versions: list[ITextVersion] = []
    translations: list[ITranslation] = []
    explanations: list[IExplanation] = []
    commentaries: list[ICommentary] = []
    glossary: list[IGlossary] = []


class ISection(InModel):
    id: uuid.UUID | None = None
    key: str = Field(min_length=1, max_length=64)
    parent_key: str | None = None
    sequence: int = 0
    title_ta: str
    title_en: str | None = None
    structure_type: Literal[SECTION_TYPES] = "section"  # type: ignore[valid-type]
    content_status: CSTATUS = "complete"


class IWorkAuthor(InModel):
    author_slug: str | None = None
    role: Literal[tuple(e.value for e in AuthorRole)] = "author"  # type: ignore[valid-type]
    attribution_status: Literal[tuple(e.value for e in AttributionStatus)] = "unknown"  # type: ignore[valid-type]
    confidence_note: str | None = None


class IWork(InModel):
    id: uuid.UUID | None = None
    slug: str = Field(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$", max_length=160)
    title_ta: str
    title_en: str | None = None
    alternate_titles: list[str] = []
    short_description_ta: str | None = None
    short_description_en: str | None = None
    work_type: Literal[WORK_TYPES] = "poem_collection"  # type: ignore[valid-type]
    structure_type: Literal[STRUCTURE_TYPES] = "hierarchical"  # type: ignore[valid-type]
    content_status: CSTATUS = "complete"
    attribution_status: Literal[tuple(e.value for e in AttributionStatus)] = "unknown"  # type: ignore[valid-type]
    historical_context: str | None = None
    period_slug: str | None = None
    category_slugs: list[str] = []
    genre_slugs: list[str] = []
    authors: list[IWorkAuthor] = []
    sections: list[ISection] = []
    units: list[IUnit] = []


class ImportDocument(InModel):
    schema_version: Literal["1.0"]
    source_editions: list[ISource] = []
    authors: list[IAuthor] = []
    works: list[IWork] = []


class ImportRequest(InModel):
    document: dict
    filename: str | None = Field(default=None, max_length=255)
    allow_updates: bool = Field(default=False, description="Allow adding missing children to works that already exist. "
                                                          "Existing verified text is never overwritten.")
