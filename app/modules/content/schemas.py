import uuid
from datetime import datetime
from typing import Literal

from pydantic import Field

from app.core.constants import EXPLANATION_LEVELS, PermissionStatus, TextVersionType
from app.modules.literature.schemas import EDITABLE_VERIFICATION, ORIGIN
from app.utils.schemas import ORM, InModel, partial

VTYPE = Literal[tuple(e.value for e in TextVersionType)]  # type: ignore[valid-type]
PERM = Literal[tuple(e.value for e in PermissionStatus)]  # type: ignore[valid-type]
LANG = Literal["ta", "en"]


class TextVersionCreate(InModel):
    unit_id: uuid.UUID
    version_name: str | None = Field(default=None, max_length=255)
    edition_name: str | None = Field(default=None, max_length=255)
    version_type: VTYPE = "original_transcription"
    original_text: str = Field(min_length=1, max_length=100_000, description="Exact source transcription. Immutable once saved.")
    normalized_text: str | None = Field(default=None, max_length=100_000)
    editor_name: str | None = Field(default=None, max_length=255)
    editor_author_id: uuid.UUID | None = None
    source_edition_id: uuid.UUID | None = None
    source_locator: str | None = Field(default=None, max_length=255)
    version_number: int = Field(default=1, ge=1)
    supersedes_id: uuid.UUID | None = None
    is_primary: bool = False
    verification_status: EDITABLE_VERIFICATION = "needs_review"
    content_origin: ORIGIN = "editorial"


class TextVersionUpdate(InModel):
    """original_text is deliberately absent: corrections are new versions (also enforced by a DB trigger)."""
    version_name: str | None = Field(default=None, max_length=255)
    normalized_text: str | None = Field(default=None, max_length=100_000)
    editor_name: str | None = Field(default=None, max_length=255)
    editor_author_id: uuid.UUID | None = None
    source_edition_id: uuid.UUID | None = None
    source_locator: str | None = Field(default=None, max_length=255)
    is_primary: bool | None = None
    verification_status: EDITABLE_VERIFICATION | None = None


class TextVersionAdminOut(ORM):
    id: uuid.UUID
    unit_id: uuid.UUID
    version_name: str | None
    edition_name: str | None
    version_type: str
    original_text: str
    original_text_sha256: str
    normalized_text: str | None
    editor_name: str | None
    editor_author_id: uuid.UUID | None
    source_edition_id: uuid.UUID | None
    source_locator: str | None
    version_number: int
    supersedes_id: uuid.UUID | None
    is_primary: bool
    publication_status: str
    verification_status: str
    content_origin: str
    published_at: datetime | None
    created_at: datetime
    updated_at: datetime


class TextVersionOut(ORM):
    id: uuid.UUID
    unit_id: uuid.UUID
    version_name: str | None
    edition_name: str | None
    version_type: str
    original_text: str
    normalized_text: str | None
    editor_name: str | None
    source_edition_id: uuid.UUID | None
    source_locator: str | None
    version_number: int
    is_primary: bool
    verification_status: str


class TranslationCreate(InModel):
    unit_id: uuid.UUID
    text_version_id: uuid.UUID | None = None
    target_language: LANG
    text: str = Field(min_length=1, max_length=100_000)
    translator_name: str | None = Field(default=None, max_length=255)
    translator_author_id: uuid.UUID | None = None
    edition_name: str | None = Field(default=None, max_length=255)
    source_edition_id: uuid.UUID | None = None
    source_locator: str | None = Field(default=None, max_length=255)
    license_type: str | None = Field(default=None, max_length=100)
    copyright_notice: str | None = None
    permission_status: PERM = "unknown"
    version_number: int = Field(default=1, ge=1)
    verification_status: EDITABLE_VERIFICATION = "needs_review"
    content_origin: ORIGIN = "editorial"


class TranslationAdminOut(ORM):
    id: uuid.UUID
    unit_id: uuid.UUID
    text_version_id: uuid.UUID | None
    target_language: str
    text: str
    translator_name: str | None
    translator_author_id: uuid.UUID | None
    edition_name: str | None
    source_edition_id: uuid.UUID | None
    source_locator: str | None
    license_type: str | None
    copyright_notice: str | None
    permission_status: str
    version_number: int
    publication_status: str
    verification_status: str
    content_origin: str
    published_at: datetime | None
    created_at: datetime
    updated_at: datetime


class TranslationOut(ORM):
    id: uuid.UUID
    unit_id: uuid.UUID
    text_version_id: uuid.UUID | None
    target_language: str
    text: str
    translator_name: str | None
    edition_name: str | None
    source_edition_id: uuid.UUID | None
    license_type: str | None
    copyright_notice: str | None
    verification_status: str


class ExplanationCreate(InModel):
    unit_id: uuid.UUID
    language: LANG
    level: Literal[EXPLANATION_LEVELS] = "simple"  # type: ignore[valid-type]
    text: str = Field(min_length=1, max_length=100_000)
    author_name: str | None = Field(default=None, max_length=255)
    author_id: uuid.UUID | None = None
    source_edition_id: uuid.UUID | None = None
    source_locator: str | None = Field(default=None, max_length=255)
    license_type: str | None = Field(default=None, max_length=100)
    permission_status: PERM = "unknown"
    version_number: int = Field(default=1, ge=1)
    verification_status: EDITABLE_VERIFICATION = "needs_review"
    content_origin: ORIGIN = "editorial"


class ExplanationAdminOut(ORM):
    id: uuid.UUID
    unit_id: uuid.UUID
    language: str
    level: str
    text: str
    author_name: str | None
    author_id: uuid.UUID | None
    source_edition_id: uuid.UUID | None
    source_locator: str | None
    license_type: str | None
    permission_status: str
    version_number: int
    publication_status: str
    verification_status: str
    content_origin: str
    published_at: datetime | None
    created_at: datetime
    updated_at: datetime


class ExplanationOut(ORM):
    id: uuid.UUID
    unit_id: uuid.UUID
    language: str
    level: str
    text: str
    author_name: str | None
    source_edition_id: uuid.UUID | None
    verification_status: str


class CommentaryCreate(InModel):
    unit_id: uuid.UUID
    title: str | None = Field(default=None, max_length=255)
    text: str = Field(min_length=1, max_length=200_000)
    language: LANG
    commentator_name: str | None = Field(default=None, max_length=255)
    commentator_author_id: uuid.UUID | None = None
    source_edition_id: uuid.UUID | None = None
    source_locator: str | None = Field(default=None, max_length=255)
    attribution_note: str | None = None
    license_type: str | None = Field(default=None, max_length=100)
    copyright_notice: str | None = None
    permission_status: PERM = "unknown"
    version_number: int = Field(default=1, ge=1)
    verification_status: EDITABLE_VERIFICATION = "needs_review"
    content_origin: ORIGIN = "editorial"


class CommentaryAdminOut(ORM):
    id: uuid.UUID
    unit_id: uuid.UUID
    title: str | None
    text: str
    language: str
    commentator_name: str | None
    commentator_author_id: uuid.UUID | None
    source_edition_id: uuid.UUID | None
    source_locator: str | None
    attribution_note: str | None
    license_type: str | None
    copyright_notice: str | None
    permission_status: str
    version_number: int
    publication_status: str
    verification_status: str
    content_origin: str
    published_at: datetime | None
    created_at: datetime
    updated_at: datetime


class CommentaryOut(ORM):
    id: uuid.UUID
    unit_id: uuid.UUID
    title: str | None
    text: str
    language: str
    commentator_name: str | None
    source_edition_id: uuid.UUID | None
    attribution_note: str | None
    license_type: str | None
    copyright_notice: str | None
    verification_status: str


class GlossaryCreate(InModel):
    word: str = Field(min_length=1, max_length=255)
    meaning_en: str | None = None
    meaning_ta_simple: str | None = None
    part_of_speech: str | None = Field(default=None, max_length=64)
    source_edition_id: uuid.UUID | None = None
    source_locator: str | None = Field(default=None, max_length=255)
    verification_status: EDITABLE_VERIFICATION = "needs_review"
    content_origin: ORIGIN = "editorial"


class GlossaryAdminOut(ORM):
    id: uuid.UUID
    word: str
    word_normalized: str
    meaning_en: str | None
    meaning_ta_simple: str | None
    part_of_speech: str | None
    source_edition_id: uuid.UUID | None
    source_locator: str | None
    publication_status: str
    verification_status: str
    content_origin: str
    published_at: datetime | None
    created_at: datetime


class GlossaryOut(ORM):
    id: uuid.UUID
    word: str
    meaning_en: str | None
    meaning_ta_simple: str | None
    part_of_speech: str | None
    verification_status: str
    contextual_meaning_en: str | None = None
    contextual_meaning_ta: str | None = None
    position: int = 0


class UnitGlossaryIn(InModel):
    unit_id: uuid.UUID
    glossary_entry_id: uuid.UUID
    position: int = 0
    contextual_meaning_en: str | None = None
    contextual_meaning_ta: str | None = None


class UnitGlossaryOut(ORM):
    id: uuid.UUID
    unit_id: uuid.UUID
    glossary_entry_id: uuid.UUID
    position: int
    contextual_meaning_en: str | None
    contextual_meaning_ta: str | None


_Upd = {}
TranslationUpdate = partial(TranslationCreate, "TranslationUpdate")
ExplanationUpdate = partial(ExplanationCreate, "ExplanationUpdate")
CommentaryUpdate = partial(CommentaryCreate, "CommentaryUpdate")
GlossaryUpdate = partial(GlossaryCreate, "GlossaryUpdate")
