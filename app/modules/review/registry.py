"""Maps reviewable entity types to models and resolves their parent work."""
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import ContentEntity
from app.core.exceptions import NotFoundError, ValidationFailedError
from app.modules.content.models import Commentary, Explanation, GlossaryEntry, Translation, TextVersion
from app.modules.literature.models import Author, LiterarySection, LiteraryUnit, LiteraryWork


@dataclass(frozen=True)
class EntityInfo:
    model: type
    label: str
    approve_permission: str | None = None   # extra permission needed to approve this type
    needs_provenance: bool = False
    restricted_rights: bool = False          # has permission_status / copyright semantics


ENTITIES: dict[str, EntityInfo] = {
    ContentEntity.LITERARY_WORK.value: EntityInfo(LiteraryWork, "Literary work"),
    ContentEntity.LITERARY_SECTION.value: EntityInfo(LiteraryUnit.__mro__[0] and LiteraryUnit, "Section"),
    ContentEntity.LITERARY_UNIT.value: EntityInfo(LiteraryUnit, "Literary unit"),
    ContentEntity.TEXT_VERSION.value: EntityInfo(TextVersion, "Text version", needs_provenance=True),
    ContentEntity.TRANSLATION.value: EntityInfo(Translation, "Translation", "translation.approve", True, True),
    ContentEntity.EXPLANATION.value: EntityInfo(Explanation, "Explanation", None, True, True),
    ContentEntity.COMMENTARY.value: EntityInfo(Commentary, "Commentary", "commentary.approve", True, True),
    ContentEntity.GLOSSARY_ENTRY.value: EntityInfo(GlossaryEntry, "Glossary entry", None, True),
    ContentEntity.AUTHOR.value: EntityInfo(Author, "Author"),
}
ENTITIES[ContentEntity.LITERARY_SECTION.value] = EntityInfo(LiterarySection, "Section")


def entity_info(entity_type: str) -> EntityInfo:
    info = ENTITIES.get(entity_type)
    if info is None:
        raise ValidationFailedError(f"Unknown content type '{entity_type}'", details=sorted(ENTITIES))
    return info


async def get_entity(session: AsyncSession, entity_type: str, entity_id: uuid.UUID, *, for_update: bool = False) -> Any:
    info = entity_info(entity_type)
    obj = await session.get(info.model, entity_id, with_for_update=for_update)
    if obj is None or getattr(obj, "deleted_at", None) is not None:
        raise NotFoundError(f"{info.label} not found")
    return obj


async def resolve_work_id(session: AsyncSession, entity_type: str, obj: Any) -> uuid.UUID | None:
    if entity_type == ContentEntity.LITERARY_WORK.value:
        return obj.id
    if entity_type in (ContentEntity.LITERARY_SECTION.value, ContentEntity.LITERARY_UNIT.value):
        return obj.work_id
    unit_id = getattr(obj, "unit_id", None)
    if unit_id is not None:
        unit = await session.get(LiteraryUnit, unit_id)
        return unit.work_id if unit else None
    return None
