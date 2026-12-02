import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy import text

from app.core.config import get_settings
from app.core.database import dispose_engine, get_engine
from app.core.tasks import drain_background_tasks

log = logging.getLogger("app.lifespan")


@asynccontextmanager
async def lifespan(app: FastAPI):
    s = get_settings()
    log.info("application_starting", extra={"environment": s.app_env, "version": s.app_version})
    try:
        async with get_engine().connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # start anyway: /health/ready will report the problem
        log.critical("database_unreachable_at_startup", extra={"error": type(exc).__name__})
    yield
    await drain_background_tasks()
    await dispose_engine()
    log.info("application_stopped")
