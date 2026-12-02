"""Uniform success envelope."""
from typing import Any, Generic, TypeVar

from pydantic import BaseModel

T = TypeVar("T")


class PageMeta(BaseModel):
    page: int
    page_size: int
    total: int
    total_pages: int


class ErrorBody(BaseModel):
    code: str
    details: list[Any] = []
    request_id: str | None = None


class Envelope(BaseModel, Generic[T]):
    success: bool = True
    message: str = "OK"
    data: T | None = None
    meta: PageMeta | None = None


class ErrorEnvelope(BaseModel):
    success: bool = False
    message: str
    error: ErrorBody


ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    400: {"model": ErrorEnvelope, "description": "Bad request"},
    401: {"model": ErrorEnvelope, "description": "Authentication required or token invalid"},
    403: {"model": ErrorEnvelope, "description": "Missing permission"},
    404: {"model": ErrorEnvelope, "description": "Not found"},
    409: {"model": ErrorEnvelope, "description": "Conflict or workflow violation"},
    422: {"model": ErrorEnvelope, "description": "Validation failed"},
}


def ok(data: Any = None, message: str = "OK", meta: PageMeta | None = None) -> dict[str, Any]:
    return {"success": True, "message": message, "data": data, "meta": meta}
