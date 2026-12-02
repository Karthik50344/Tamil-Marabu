import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import Field

from app.core.constants import CITABLE_ENTITIES, PermissionStatus
from app.utils.schemas import ORM, InModel, partial

PERM = Literal[tuple(e.value for e in PermissionStatus)]  # type: ignore[valid-type]


class SourceCreate(InModel):
    title: str = Field(min_length=1, max_length=500)
    author_editor: str | None = Field(default=None, max_length=500)
    publisher: str | None = Field(default=None, max_length=255)
    publication_year: int | None = Field(default=None, ge=1, le=2200)
    edition_details: str | None = Field(default=None, max_length=255)
    url: str | None = Field(default=None, max_length=1000, pattern=r"^https?://")
    isbn: str | None = Field(default=None, max_length=32)
    other_identifier: str | None = Field(default=None, max_length=255)
    copyright_owner: str | None = Field(default=None, max_length=255)
    license_type: str | None = Field(default=None, max_length=100)
    permission_status: PERM = "unknown"
    access_date: date | None = None
    bibliographic_notes: str | None = None


class SourceOut(ORM):
    id: uuid.UUID
    title: str
    author_editor: str | None
    publisher: str | None
    publication_year: int | None
    edition_details: str | None
    url: str | None
    isbn: str | None
    other_identifier: str | None
    copyright_owner: str | None
    license_type: str | None
    permission_status: str
    access_date: date | None
    bibliographic_notes: str | None
    created_at: datetime


class CitationCreate(InModel):
    source_edition_id: uuid.UUID
    entity_type: Literal[CITABLE_ENTITIES]  # type: ignore[valid-type]
    entity_id: uuid.UUID
    page_number: str | None = Field(default=None, max_length=64)
    volume: str | None = Field(default=None, max_length=64)
    chapter: str | None = Field(default=None, max_length=128)
    poem_number: str | None = Field(default=None, max_length=64)
    manuscript_identifier: str | None = Field(default=None, max_length=255)
    url: str | None = Field(default=None, max_length=1000, pattern=r"^https?://")
    note: str | None = None


class CitationOut(ORM):
    id: uuid.UUID
    source_edition_id: uuid.UUID
    entity_type: str
    entity_id: uuid.UUID
    page_number: str | None
    volume: str | None
    chapter: str | None
    poem_number: str | None
    manuscript_identifier: str | None
    url: str | None
    note: str | None
    created_at: datetime


class PublicCitationOut(CitationOut):
    source: SourceOut | None = None


SourceUpdate = partial(SourceCreate, "SourceUpdate")
CitationUpdate = partial(CitationCreate, "CitationUpdate")
