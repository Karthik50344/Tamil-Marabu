"""Shared enums and constants. Enum values are stored as strings in the database."""
from enum import StrEnum


class PublicationStatus(StrEnum):
    DRAFT = "draft"
    UNDER_REVIEW = "under_review"
    APPROVED = "approved"
    PUBLISHED = "published"
    ARCHIVED = "archived"


class VerificationStatus(StrEnum):
    VERIFIED = "verified"
    REVIEWED = "reviewed"
    NEEDS_REVIEW = "needs_review"
    FRAGMENTARY = "fragmentary"
    DISPUTED = "disputed"
    AWAITING_SOURCE = "awaiting_source"


class ContentStatus(StrEnum):
    COMPLETE = "complete"
    PARTIAL = "partial"
    FRAGMENTARY = "fragmentary"
    LOST = "lost"
    DISPUTED = "disputed"


class TextVersionType(StrEnum):
    ORIGINAL_TRANSCRIPTION = "original_transcription"
    NORMALIZED_TEXT = "normalized_text"
    CORRECTED_EDITION = "corrected_edition"
    MANUSCRIPT_TRANSCRIPTION = "manuscript_transcription"
    FRAGMENT_TRANSCRIPTION = "fragment_transcription"


class AuthorRole(StrEnum):
    AUTHOR = "author"
    POET = "poet"
    TRANSLATOR = "translator"
    COMMENTATOR = "commentator"
    EDITOR = "editor"
    COMPILER = "compiler"
    ATTRIBUTED_AUTHOR = "attributed_author"
    UNKNOWN_AUTHOR = "unknown_author"


class AttributionStatus(StrEnum):
    CONFIRMED = "confirmed"
    TRADITIONAL = "traditional"
    ATTRIBUTED = "attributed"
    DISPUTED = "disputed"
    UNKNOWN = "unknown"


class DatingCertainty(StrEnum):
    ESTABLISHED = "established"
    SCHOLARLY_ESTIMATE = "scholarly_estimate"
    DISPUTED = "disputed"
    UNCERTAIN = "uncertain"


class ContentOrigin(StrEnum):
    """Marks provenance of a record. Demo content can never be published."""
    EDITORIAL = "editorial"
    IMPORTED = "imported"
    DEMO = "demo"


class ReviewTaskStatus(StrEnum):
    OPEN = "open"
    APPROVED = "approved"
    REJECTED = "rejected"
    CANCELLED = "cancelled"


class PermissionStatus(StrEnum):
    PUBLIC_DOMAIN = "public_domain"
    PERMISSION_GRANTED = "permission_granted"
    LICENSED = "licensed"
    PENDING = "pending"
    NOT_GRANTED = "not_granted"
    UNKNOWN = "unknown"


class ContentEntity(StrEnum):
    """Entity types that go through review/revision/citation machinery."""
    LITERARY_WORK = "literary_work"
    LITERARY_UNIT = "literary_unit"
    TEXT_VERSION = "text_version"
    TRANSLATION = "translation"
    EXPLANATION = "explanation"
    COMMENTARY = "commentary"
    GLOSSARY_ENTRY = "glossary_entry"
    AUTHOR = "author"
    LITERARY_SECTION = "literary_section"


REVIEWABLE_ENTITIES = tuple(e.value for e in ContentEntity)
SUPPORTED_LANGUAGES = {"ta": "Tamil", "en": "English"}
SLUG_MAX = 160

# Entities that can carry citations (reviewable entities plus reference records).
CITABLE_ENTITIES = REVIEWABLE_ENTITIES + ("literary_period", "literary_collection")
WORK_TYPES = (
    "single_poem", "poem_collection", "epic", "didactic_work", "grammar_work",
    "devotional_work", "prose", "drama", "fragment_collection", "anthology",
)
STRUCTURE_TYPES = ("flat", "hierarchical", "collection", "cantos", "fragments", "unstructured")
UNIT_TYPES = ("couplet", "verse", "poem", "fragment", "prose_passage", "canto_verse", "other")
SECTION_TYPES = ("book", "part", "chapter", "canto", "decad", "group", "section", "other")
EXPLANATION_LEVELS = ("simple", "detailed")
ACCEPTABLE_PERMISSIONS = ("public_domain", "permission_granted", "licensed")
