import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import Field, model_validator

from app.utils.schemas import ORM, InModel


class BookmarkIn(InModel):
    work_id: uuid.UUID | None = None
    unit_id: uuid.UUID | None = None
    label: str | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def _one_target(self):
        if not self.work_id and not self.unit_id:
            raise ValueError("Provide work_id or unit_id")
        return self


class BookmarkOut(ORM):
    id: uuid.UUID
    work_id: uuid.UUID
    unit_id: uuid.UUID | None
    label: str | None
    created_at: datetime
    work_slug: str | None = None
    work_title_ta: str | None = None
    work_title_en: str | None = None
    unit_number: str | None = None
    unit_title_ta: str | None = None


class ProgressIn(InModel):
    work_id: uuid.UUID
    last_unit_id: uuid.UUID | None = None
    last_section_id: uuid.UUID | None = None
    progress_percent: Decimal = Field(default=0, ge=0, le=100)
    completed: bool = False
    client_updated_at: datetime | None = Field(
        default=None, description="Device timestamp for last-write-wins sync; older writes are ignored")


class ProgressOut(ORM):
    id: uuid.UUID
    work_id: uuid.UUID
    last_unit_id: uuid.UUID | None
    last_section_id: uuid.UUID | None
    progress_percent: Decimal
    completed: bool
    last_read_at: datetime
    updated_at: datetime
    applied: bool = True
    work_slug: str | None = None
    work_title_ta: str | None = None
    work_title_en: str | None = None
    unit_number: str | None = None
    unit_title_ta: str | None = None


class HistoryOut(ORM):
    work_id: uuid.UUID
    unit_id: uuid.UUID | None
    read_at: datetime
    work_slug: str | None = None
    work_title_ta: str | None = None
    work_title_en: str | None = None
    unit_number: str | None = None
    unit_title_ta: str | None = None


class NoteIn(InModel):
    work_id: uuid.UUID
    unit_id: uuid.UUID | None = None
    body: str = Field(min_length=1, max_length=10000)


class NoteUpdate(InModel):
    body: str = Field(min_length=1, max_length=10000)


class NoteOut(ORM):
    id: uuid.UUID
    work_id: uuid.UUID
    unit_id: uuid.UUID | None
    body: str
    created_at: datetime
    updated_at: datetime
    work_slug: str | None = None
    work_title_ta: str | None = None
    work_title_en: str | None = None
    unit_number: str | None = None
    unit_title_ta: str | None = None
