"""Application error hierarchy and centralized exception handlers."""
import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DBAPIError, IntegrityError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.logging import request_id_var

log = logging.getLogger("app.errors")


class AppError(Exception):
    status_code = 400
    code = "BAD_REQUEST"
    default_message = "Bad request"

    def __init__(self, message: str | None = None, *, details: list[Any] | None = None, code: str | None = None):
        self.message = message or self.default_message
        self.details = details or []
        if code:
            self.code = code
        super().__init__(self.message)


class BadRequestError(AppError):
    pass


class UnauthorizedError(AppError):
    status_code, code, default_message = 401, "UNAUTHORIZED", "Authentication required"


class ForbiddenError(AppError):
    status_code, code, default_message = 403, "FORBIDDEN", "You do not have permission to perform this action"


class NotFoundError(AppError):
    status_code, code, default_message = 404, "NOT_FOUND", "Resource not found"


class ConflictError(AppError):
    status_code, code, default_message = 409, "CONFLICT", "Resource conflict"


class ValidationFailedError(AppError):
    status_code, code, default_message = 422, "VALIDATION_ERROR", "Validation failed"


class WorkflowError(AppError):
    """Publication / review rule violated."""
    status_code, code, default_message = 409, "WORKFLOW_VIOLATION", "Content workflow rule violated"


class PayloadTooLargeError(AppError):
    status_code, code, default_message = 413, "PAYLOAD_TOO_LARGE", "Request body too large"


class RateLimitedError(AppError):
    status_code, code, default_message = 429, "RATE_LIMITED", "Too many requests"


def _body(message: str, code: str, details: list[Any] | None = None) -> dict[str, Any]:
    err: dict[str, Any] = {"code": code, "details": details or []}
    rid = request_id_var.get()
    if rid:
        err["request_id"] = rid
    return {"success": False, "message": message, "error": err}


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(_: Request, exc: AppError):
        headers = {"WWW-Authenticate": "Bearer"} if exc.status_code == 401 else None
        return JSONResponse(_body(exc.message, exc.code, exc.details), status_code=exc.status_code, headers=headers)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError):
        details = [
            {"field": ".".join(str(p) for p in e["loc"] if p != "body"), "message": e["msg"], "type": e["type"]}
            for e in exc.errors()
        ]
        return JSONResponse(_body("Validation failed", "VALIDATION_ERROR", details), status_code=422)

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException):
        codes = {404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED", 401: "UNAUTHORIZED", 403: "FORBIDDEN"}
        return JSONResponse(
            _body(str(exc.detail), codes.get(exc.status_code, "HTTP_ERROR")),
            status_code=exc.status_code, headers=getattr(exc, "headers", None),
        )

    @app.exception_handler(IntegrityError)
    async def _integrity(_: Request, exc: IntegrityError):
        log.warning("integrity_error", extra={"db_error_class": type(exc.orig).__name__})
        return JSONResponse(_body("The request conflicts with existing data", "CONFLICT"), status_code=409)

    @app.exception_handler(DBAPIError)
    async def _dbapi(_: Request, exc: DBAPIError):
        log.error("database_error", exc_info=exc)
        return JSONResponse(_body("A database error occurred", "DATABASE_ERROR"), status_code=503)

    @app.exception_handler(Exception)
    async def _unhandled(_: Request, exc: Exception):
        log.error("unhandled_exception", exc_info=exc)
        return JSONResponse(_body("Internal server error", "INTERNAL_ERROR"), status_code=500)
