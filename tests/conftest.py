"""Test harness. Runs against a real PostgreSQL database (TEST_DATABASE_URL), built fresh from the Alembic
migrations once per session, then reset between tests."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TEST_URL = os.environ.get("TEST_DATABASE_URL") or "postgresql+asyncpg://marabu:marabu_dev@localhost:5432/tamil_marabu_test"
os.environ.update({
    "APP_ENV": "testing", "DEBUG": "false", "DATABASE_URL": TEST_URL, "JWT_SECRET_KEY": "test-secret-key-for-pytest-only-0123456789",
    "EMAIL_BACKEND": "outbox", "RATE_LIMIT_ENABLED": "false", "LOG_LEVEL": "WARNING", "LOG_FORMAT": "text",
    "REDIS_URL": "", "STORAGE_LOCAL_PATH": str(ROOT / ".test_storage"),
})
os.environ.pop("ALEMBIC_DATABASE_URL", None)

import httpx  # noqa: E402
from argon2 import PasswordHasher, Type  # noqa: E402

from app.core import security  # noqa: E402
# Cheaper Argon2id parameters keep the suite fast; the algorithm (Argon2id) is unchanged.
security._hasher = PasswordHasher(type=Type.ID, time_cost=1, memory_cost=8 * 1024, parallelism=1)
security._DUMMY_HASH = security._hasher.hash("timing-equalisation-placeholder")

from sqlalchemy import text  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.database import dispose_engine, get_sessionmaker, init_engine  # noqa: E402
from app.core.rate_limit import reset_rate_limits  # noqa: E402
from app.integrations.email import outbox  # noqa: E402
from app.main import app  # noqa: E402
from app.modules.auth.models import Role, User, UserProfile  # noqa: E402
from sqlalchemy import select  # noqa: E402

PASSWORD = "Correct-Horse-9"
MUTABLE_TABLES = (
    "users", "authors", "literary_works", "literary_sections", "literary_units", "source_editions", "content_citations", "audit_logs",
    "search_documents", "import_jobs", "daily_poems", "glossary_entries", "content_review_tasks", "content_revisions",
    "literary_collections", "system_settings", "reading_history", "literature_categories", "literary_periods", "genres",
)


def _sync_url(url: str) -> str:
    return url.replace("+asyncpg", "")


@pytest.fixture(scope="session", autouse=True)
def _database():
    import psycopg2
    conn = psycopg2.connect(_sync_url(TEST_URL))
    conn.autocommit = True
    with conn.cursor() as cur:
        cur.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
    conn.close()
    env = {**os.environ, "ALEMBIC_DATABASE_URL": TEST_URL}
    r = subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=ROOT, env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-2000:]
    init_engine(TEST_URL)
    yield


@pytest.fixture(autouse=True)
async def _reset():
    """Empty all mutable tables, then restore reference data (idempotent seeds)."""
    from seeds.seed import seed_reference
    sm = get_sessionmaker()
    async with sm() as s:
        await s.execute(text("TRUNCATE " + ", ".join(MUTABLE_TABLES) + " RESTART IDENTITY CASCADE"))
        await s.execute(text("DELETE FROM roles WHERE NOT is_system"))
        await seed_reference(s)
        await s.commit()
    outbox.messages.clear()
    reset_rate_limits()
    settings = get_settings()
    settings.rate_limit_enabled = False
    yield


@pytest.fixture
async def client():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        yield c


@pytest.fixture
async def db():
    async with get_sessionmaker()() as s:
        yield s


async def make_user(email: str, role: str = "reader", password: str = PASSWORD, active: bool = True) -> User:
    from app.utils.text import normalize_email
    async with get_sessionmaker()() as s:
        r = (await s.execute(select(Role).where(Role.code == role))).scalar_one()
        u = User(email=email, email_normalized=normalize_email(email), password_hash=security.hash_password(password), is_active=active,
                 is_email_verified=True)
        u.roles = [r]
        u.profile = UserProfile(display_name=email.split("@")[0])
        s.add(u)
        await s.commit()
        return u


async def login(client: httpx.AsyncClient, email: str, password: str = PASSWORD) -> dict:
    r = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return r.json()["data"]


async def auth(client: httpx.AsyncClient, email: str, role: str = "reader") -> dict[str, str]:
    await make_user(email, role)
    tokens = await login(client, email)
    return {"Authorization": f"Bearer {tokens['access_token']}"}


@pytest.fixture
async def editor(client):
    return await auth(client, "editor@example.com", "editor")


@pytest.fixture
async def manager(client):
    return await auth(client, "manager@example.com", "content_manager")


@pytest.fixture
async def reviewer(client):
    return await auth(client, "reviewer@example.com", "reviewer")


@pytest.fixture
async def superadmin(client):
    return await auth(client, "super@example.com", "super_admin")


@pytest.fixture
async def reader(client):
    return await auth(client, "reader@example.com", "reader")
