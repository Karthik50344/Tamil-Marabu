from fastapi import APIRouter

from app.api.v1.endpoints import (
    admin_content, admin_io, admin_system, auth, discovery, literature, personal, reading, search, system,
)

api_router = APIRouter()
for module in (auth, discovery, literature, reading, search, personal):
    api_router.include_router(module.router)
api_router.include_router(system.api)
for module in (admin_content, admin_system, admin_io):
    api_router.include_router(module.router)
