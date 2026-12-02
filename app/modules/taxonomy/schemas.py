import uuid
from typing import Literal

from pydantic import Field

from app.core.constants import DatingCertainty
from app.utils.schemas import ORM, InModel, partial

SLUG = Field(default=None, min_length=1, max_length=160, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


class CategoryCreate(InModel):
    slug: str | None = SLUG
    parent_id: uuid.UUID | None = None
    name_ta: str = Field(min_length=1, max_length=255)
    name_en: str = Field(min_length=1, max_length=255)
    description_ta: str | None = None
    description_en: str | None = None
    sort_order: int = 0
    is_active: bool = True


class CategoryAdminOut(ORM):
    id: uuid.UUID
    parent_id: uuid.UUID | None
    slug: str
    name_ta: str
    name_en: str
    description_ta: str | None
    description_en: str | None
    sort_order: int
    is_active: bool


class CategoryOut(CategoryAdminOut):
    parent_slug: str | None = None
    work_count: int = 0


class PeriodCreate(InModel):
    slug: str | None = SLUG
    name_ta: str = Field(min_length=1, max_length=255)
    name_en: str = Field(min_length=1, max_length=255)
    description_ta: str | None = None
    description_en: str | None = None
    start_year: int | None = Field(default=None, ge=-3000, le=2200, description="Approximate; negative = BCE")
    end_year: int | None = Field(default=None, ge=-3000, le=2200)
    dating_notes: str | None = None
    dating_certainty: Literal[tuple(e.value for e in DatingCertainty)] = "uncertain"  # type: ignore[valid-type]
    sort_order: int = 0


class PeriodOut(ORM):
    id: uuid.UUID
    slug: str
    name_ta: str
    name_en: str
    description_ta: str | None
    description_en: str | None
    start_year: int | None
    end_year: int | None
    dating_notes: str | None
    dating_certainty: str
    sort_order: int
    work_count: int = 0


class GenreCreate(InModel):
    slug: str | None = SLUG
    name_ta: str = Field(min_length=1, max_length=255)
    name_en: str = Field(min_length=1, max_length=255)
    description_ta: str | None = None
    description_en: str | None = None


class GenreOut(ORM):
    id: uuid.UUID
    slug: str
    name_ta: str
    name_en: str
    description_ta: str | None
    description_en: str | None
    work_count: int = 0


CategoryUpdate = partial(CategoryCreate, "CategoryUpdate")
PeriodUpdate = partial(PeriodCreate, "PeriodUpdate")
GenreUpdate = partial(GenreCreate, "GenreUpdate")
