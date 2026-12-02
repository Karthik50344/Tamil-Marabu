from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.endpoints import system
from app.api.v1.router import api_router
from app.core.config import get_settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import configure_logging
from app.core.middleware import BodySizeLimitMiddleware, RequestContextMiddleware, SecurityHeadersMiddleware
from app.lifespan import lifespan

DESCRIPTION = """
**தமிழ் மரபு (Tamil Marabu)** — a free digital Tamil literature library. *Discover. Read. Understand. Preserve.*

* Public reading APIs need **no login**; only bookmarks, notes and progress require an account.
* Every response uses the envelope `{success, message, data, meta}`; errors use `{success:false, message, error:{code, details, request_id}}`.
* Collections are paginated with `?page=1&page_size=20` (max 100).
* Authenticate with `Authorization: Bearer <access_token>` from `POST /api/v1/auth/login`.
* Admin endpoints live under `/api/v1/admin` and each documents the permission it needs.
* Original Tamil text is returned exactly as stored, separately from normalized text, translations and explanations.
"""


def create_app() -> FastAPI:
    s = get_settings()
    configure_logging(s.log_level, s.log_format, s.app_name, s.app_env)
    app = FastAPI(title=s.app_name, version=s.app_version, description=DESCRIPTION, lifespan=lifespan,
                  docs_url="/docs" if not s.is_production or s.debug else None,
                  redoc_url="/redoc" if not s.is_production or s.debug else None,
                  openapi_url=f"{s.api_v1_prefix}/openapi.json" if not s.is_production or s.debug else None)
    register_exception_handlers(app)
    # Order: last added runs first (outermost).
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(CORSMiddleware, allow_origins=s.cors_origins, allow_credentials=False,
                       allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
                       allow_headers=["Authorization", "Content-Type", "X-Request-ID", "X-Correlation-ID"],
                       expose_headers=["X-Request-ID"])
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=s.max_request_bytes)
    app.add_middleware(RequestContextMiddleware)
    app.include_router(system.health)
    app.include_router(api_router, prefix=s.api_v1_prefix)
    return app


app = create_app()
