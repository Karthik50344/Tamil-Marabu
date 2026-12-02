from copy import copy
from typing import Any

from pydantic import BaseModel, ConfigDict, create_model


class InModel(BaseModel):
    """Base for request bodies: unknown fields are rejected (mass-assignment protection)."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


def partial(model: type[BaseModel], name: str | None = None) -> type[BaseModel]:
    """Derive an all-optional PATCH/PUT schema from a create schema, keeping validation constraints."""
    fields: dict[str, Any] = {}
    for fname, info in model.model_fields.items():
        new = copy(info)
        new.default, new.default_factory = None, None
        fields[fname] = (info.annotation | None, new)
    return create_model(name or f"{model.__name__}Update", __base__=InModel, **fields)


def localized(ta: str | None, en: str | None, lang: str) -> tuple[str | None, str | None]:
    """Pick text for a preferred language. Returns (text, language_actually_used); never invents content."""
    first, second = (("ta", ta), ("en", en)) if lang == "ta" else (("en", en), ("ta", ta))
    for code, val in (first, second):
        if val:
            return val, code
    return None, None
