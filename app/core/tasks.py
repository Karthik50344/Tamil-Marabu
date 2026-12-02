"""Minimal background-task abstraction (in-process). Swap for a queue (e.g. Celery/ARQ) if volume demands it."""
import asyncio
import logging
from collections.abc import Awaitable, Callable

log = logging.getLogger("app.tasks")
_running: set[asyncio.Task] = set()


def run_in_background(name: str, fn: Callable[..., Awaitable[None]], *args, **kwargs) -> asyncio.Task:
    async def runner() -> None:
        try:
            await fn(*args, **kwargs)
        except Exception:
            log.exception("background_task_failed", extra={"task": name})

    task = asyncio.create_task(runner(), name=name)
    _running.add(task)
    task.add_done_callback(_running.discard)
    return task


async def drain_background_tasks(timeout: float = 10.0) -> None:
    if _running:
        await asyncio.wait(list(_running), timeout=timeout)
