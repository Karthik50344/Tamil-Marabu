import logging

from fastapi import APIRouter, Response
from sqlalchemy import text

from app.core.config import get_settings
from app.core.database import get_engine
from app.core.responses import ok

log = logging.getLogger("app.health")
health = APIRouter(tags=["System"])
api = APIRouter(tags=["System"])


@health.get("/health", summary="Basic status")
async def health_root():
    return {"status": "ok"}


@health.get("/health/live", summary="Liveness probe (process is up)")
async def live():
    return {"status": "alive"}


@health.get("/health/ready", summary="Readiness probe (database reachable and migrated)")
async def ready(response: Response):
    checks = {"database": "ok"}
    try:
        async with get_engine().connect() as conn:
            await conn.execute(text("SELECT 1"))
            rev = (await conn.execute(text("SELECT version_num FROM alembic_version"))).scalar_one_or_none()
            if rev is None:
                checks["database"] = "not_migrated"
    except Exception as exc:
        log.error("readiness_database_failed", extra={"error": type(exc).__name__})
        checks["database"] = "unavailable"
    s = get_settings()
    if s.redis_url:  # optional dependency: degraded, not failed
        try:
            import redis.asyncio as redis
            await redis.from_url(s.redis_url, socket_connect_timeout=1).ping()
            checks["redis"] = "ok"
        except Exception:
            checks["redis"] = "unavailable (optional)"
    healthy = checks["database"] == "ok"
    response.status_code = 200 if healthy else 503
    return {"status": "ready" if healthy else "not_ready", "checks": checks}


@api.get("/system/version", summary="API version information")
async def version():
    s = get_settings()
    return ok({"name": s.app_name, "version": s.app_version, "api_version": "v1", "environment": s.app_env}, "Version retrieved")
