import uuid
from datetime import date

from sqlalchemy import Date, ForeignKey, Index, String, Text, Uuid, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.constants import PublicationStatus
from app.core.database import Base, Timestamps, UUIDPrimaryKey
from app.modules.common import enum_check


class DailyPoem(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "daily_poems"
    unit_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("literary_units.id", ondelete="CASCADE"), index=True)
    text_version_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("text_versions.id", ondelete="SET NULL"))
    scheduled_date: Mapped[date] = mapped_column(Date, index=True)
    publication_status: Mapped[str] = mapped_column(String(20), default=PublicationStatus.DRAFT.value)
    editorial_note_ta: Mapped[str | None] = mapped_column(Text)
    editorial_note_en: Mapped[str | None] = mapped_column(Text)
    scheduled_by_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"))
    __table_args__ = (
        enum_check("publication_status", PublicationStatus),
        Index("uq_daily_poems_one_published_per_date", "scheduled_date", unique=True,
              postgresql_where=text("publication_status = 'published'")),
    )
