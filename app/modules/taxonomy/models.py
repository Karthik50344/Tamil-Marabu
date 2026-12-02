import uuid

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Integer, SmallInteger, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.constants import DatingCertainty
from app.core.database import Base, Timestamps, UUIDPrimaryKey
from app.modules.common import enum_check


class Language(Base):
    __tablename__ = "languages"
    code: Mapped[str] = mapped_column(String(5), primary_key=True)
    name: Mapped[str] = mapped_column(String(50))
    native_name: Mapped[str] = mapped_column(String(50))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class LiteratureCategory(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "literature_categories"
    parent_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("literature_categories.id", ondelete="RESTRICT"), index=True)
    slug: Mapped[str] = mapped_column(String(160), unique=True)
    name_ta: Mapped[str] = mapped_column(String(255))
    name_en: Mapped[str] = mapped_column(String(255))
    description_ta: Mapped[str | None] = mapped_column(Text)
    description_en: Mapped[str | None] = mapped_column(Text)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    __table_args__ = (CheckConstraint("parent_id IS NULL OR parent_id <> id", name="no_self_parent"),)


class LiteraryPeriod(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "literary_periods"
    slug: Mapped[str] = mapped_column(String(160), unique=True)
    name_ta: Mapped[str] = mapped_column(String(255))
    name_en: Mapped[str] = mapped_column(String(255))
    description_ta: Mapped[str | None] = mapped_column(Text)
    description_en: Mapped[str | None] = mapped_column(Text)
    start_year: Mapped[int | None] = mapped_column(SmallInteger)  # negative = BCE; approximate
    end_year: Mapped[int | None] = mapped_column(SmallInteger)
    dating_notes: Mapped[str | None] = mapped_column(Text)
    dating_certainty: Mapped[str] = mapped_column(String(24), default=DatingCertainty.UNCERTAIN.value)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    __table_args__ = (
        enum_check("dating_certainty", DatingCertainty),
        CheckConstraint("start_year IS NULL OR end_year IS NULL OR start_year <= end_year", name="year_order"),
    )


class Genre(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "genres"
    slug: Mapped[str] = mapped_column(String(160), unique=True)
    name_ta: Mapped[str] = mapped_column(String(255))
    name_en: Mapped[str] = mapped_column(String(255))
    description_ta: Mapped[str | None] = mapped_column(Text)
    description_en: Mapped[str | None] = mapped_column(Text)
