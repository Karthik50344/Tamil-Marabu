import uuid
from datetime import date, datetime
from typing import Literal

from app.utils.schemas import ORM, InModel, partial


class DailyPoemCreate(InModel):
    unit_id: uuid.UUID
    text_version_id: uuid.UUID | None = None
    scheduled_date: date
    editorial_note_ta: str | None = None
    editorial_note_en: str | None = None


class DailyPoemAdminOut(ORM):
    id: uuid.UUID
    unit_id: uuid.UUID
    text_version_id: uuid.UUID | None
    scheduled_date: date
    publication_status: str
    editorial_note_ta: str | None
    editorial_note_en: str | None
    scheduled_by_id: uuid.UUID | None
    created_at: datetime


class DailyPoemStatusIn(InModel):
    publication_status: Literal["draft", "approved", "published", "archived"]


DailyPoemUpdate = partial(DailyPoemCreate, "DailyPoemUpdate")
