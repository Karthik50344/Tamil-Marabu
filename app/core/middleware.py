"""Pure-ASGI middleware: request context/logging, body size limit, security headers."""
import logging
import re
import time
import uuid

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.exceptions import PayloadTooLargeError, _body
from app.core.logging import correlation_id_var, request_id_var, user_id_var

log = logging.getLogger("app.request")
_ID_RE = re.compile(r"^[A-Za-z0-9\-_.]{8,64}$")


class RequestContextMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = {k.decode().lower(): v.decode() for k, v in scope["headers"]}
        rid = headers.get("x-request-id", "")
        rid = rid if _ID_RE.match(rid) else uuid.uuid4().hex
        cid = headers.get("x-correlation-id", "")
        rt, ct, ut = request_id_var.set(rid), correlation_id_var.set(cid if _ID_RE.match(cid) else None), user_id_var.set(None)
        scope.setdefault("state", {})["request_id"] = rid
        start = time.perf_counter()
        status = {"code": 500}
        started = {"v": False}

        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                status["code"] = message["status"]
                started["v"] = True
                message.setdefault("headers", [])
                message["headers"].append((b"x-request-id", rid.encode()))
            await send(message)

        try:
            try:
                await self.app(scope, receive, send_wrapper)
            except Exception as exc:  # last line of defence: generic 500 that still carries the request id
                log.error("unhandled_exception", exc_info=exc)
                if status["code"] == 500 and not started["v"]:
                    import json
                    body = json.dumps(_body("Internal server error", "INTERNAL_ERROR")).encode()
                    await send_wrapper({"type": "http.response.start", "status": 500,
                                        "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
                    await send_wrapper({"type": "http.response.body", "body": body})
        finally:
            path = scope["path"]
            if not path.startswith("/health"):
                log.info(
                    "request_completed",
                    extra={"http_method": scope["method"], "path": path, "status": status["code"],
                           "duration_ms": round((time.perf_counter() - start) * 1000, 2)},
                )
            request_id_var.reset(rt); correlation_id_var.reset(ct); user_id_var.reset(ut)


class BodySizeLimitMiddleware:
    def __init__(self, app: ASGIApp, max_bytes: int) -> None:
        self.app, self.max_bytes = app, max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = {k.decode().lower(): v.decode() for k, v in scope["headers"]}
        cl = headers.get("content-length")
        if cl and cl.isdigit() and int(cl) > self.max_bytes:
            await self._reject(send)
            return
        received = 0

        async def limited_receive() -> Message:
            nonlocal received
            msg = await receive()
            if msg["type"] == "http.request":
                received += len(msg.get("body", b""))
                if received > self.max_bytes:
                    raise PayloadTooLargeError()
            return msg

        try:
            await self.app(scope, limited_receive, send)
        except PayloadTooLargeError:
            await self._reject(send)

    @staticmethod
    async def _reject(send: Send) -> None:
        import json
        body = json.dumps(_body("Request body too large", "PAYLOAD_TOO_LARGE")).encode()
        await send({"type": "http.response.start", "status": 413,
                    "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
        await send({"type": "http.response.body", "body": body})


class SecurityHeadersMiddleware:
    HEADERS = [
        (b"x-content-type-options", b"nosniff"),
        (b"x-frame-options", b"DENY"),
        (b"referrer-policy", b"no-referrer"),
        (b"cache-control", b"no-store"),
    ]

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                existing = {k.lower() for k, _ in message.get("headers", [])}
                message.setdefault("headers", [])
                for k, v in self.HEADERS:
                    if k not in existing:
                        message["headers"].append((k, v))
            await send(message)

        await self.app(scope, receive, wrapper)
