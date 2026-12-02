import uuid
from datetime import datetime

from sqlalchemy import Computed, DateTime, Index, String, Text, Uuid
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, UUIDPrimaryKey, utcnow
from app.modules.common import enum_check

DOC_TYPES = ("work", "author", "unit", "glossary")


class SearchDocument(UUIDPrimaryKey, Base):
    """Denormalized, published-only search representation. Display fields keep original text;
    `search_text`/`title_norm` are normalized forms used only for matching."""
    __tablename__ = "search_documents"
    doc_type: Mapped[str] = mapped_column(String(12))
    ref_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    work_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, index=True)
    slug: Mapped[str | None] = mapped_column(String(160))
    title: Mapped[str] = mapped_column(String(500))
    subtitle: Mapped[str | None] = mapped_column(String(500))
    snippet: Mapped[str | None] = mapped_column(Text)
    unit_number: Mapped[str | None] = mapped_column(String(32))
    title_norm: Mapped[str] = mapped_column(Text, default="")
    search_text: Mapped[str] = mapped_column(Text, default="")
    tsv = mapped_column(TSVECTOR, Computed("to_tsvector('simple', search_text)", persisted=True))
    category_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(Uuid), default=list)
    author_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(Uuid), default=list)
    period_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    work_type: Mapped[str | None] = mapped_column(String(32))
    language: Mapped[str] = mapped_column(String(8), default="ta")
    extra: Mapped[dict] = mapped_column(JSONB, default=dict)
    indexed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    __table_args__ = (
        enum_check("doc_type", DOC_TYPES),
        Index("uq_search_documents_ref", "doc_type", "ref_id", unique=True),
        Index("ix_search_documents_tsv", "tsv", postgresql_using="gin"),
        Index("ix_search_documents_text_trgm", "search_text", postgresql_using="gin", postgresql_ops={"search_text": "gin_trgm_ops"}),
        Index("ix_search_documents_title_trgm", "title_norm", postgresql_using="gin", postgresql_ops={"title_norm": "gin_trgm_ops"}),
        Index("ix_search_documents_categories", "category_ids", postgresql_using="gin"),
        Index("ix_search_documents_authors", "author_ids", postgresql_using="gin"),
    )
