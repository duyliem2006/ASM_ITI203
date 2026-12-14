import asyncio
import os
from collections.abc import AsyncIterator
from pathlib import Path

TEST_DB_PATH = Path(__file__).resolve().parent.parent / "test.db"

os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{TEST_DB_PATH.as_posix()}"
os.environ["SECRET_KEY"] = "test-secret-key-test-secret-key-123"
os.environ["API_KEY"] = "test-api-key-2026"

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.pool import NullPool
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import settings
from app.core.security import create_access_token
from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.models import order, user  # noqa: F401
from app.schemas.user import UserCreate
from app.services import user_service

engine_test = create_async_engine(
    f"sqlite+aiosqlite:///{TEST_DB_PATH.as_posix()}",
    connect_args={"check_same_thread": False},
    poolclass=NullPool,
)
TestingAsyncSession = async_sessionmaker(
    bind=engine_test,
    class_=AsyncSession,
    autoflush=False,
    expire_on_commit=False,
)


async def _reset_schema(create: bool) -> None:
    async with engine_test.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        if create:
            await conn.run_sync(Base.metadata.create_all)


@pytest.fixture(autouse=True)
def setup_test_db():
    asyncio.run(_reset_schema(True))
    yield
    asyncio.run(_reset_schema(False))


@pytest.fixture(scope="session", autouse=True)
def cleanup_test_db_file():
    yield
    if TEST_DB_PATH.exists():
        TEST_DB_PATH.unlink(missing_ok=True)


@pytest.fixture()
def client():
    async def override_get_db() -> AsyncIterator[AsyncSession]:
        async with TestingAsyncSession() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def _create_user_sync(email: str, role: str) -> dict[str, str]:
    async def _inner():
        async with TestingAsyncSession() as session:
            u = await user_service.create(session, UserCreate(email=email, password="Matkhau123"), role=role)
            token = create_access_token(str(u.id), u.role)
            return {"Authorization": f"Bearer {token}"}

    return asyncio.run(_inner())


@pytest.fixture()
def user_headers():
    return _create_user_sync("sv@demo.com", "user")


@pytest.fixture()
def admin_headers():
    return _create_user_sync("admin_test@demo.com", "admin")


@pytest.fixture()
def api_key_headers():
    return {"X-API-Key": settings.api_key}
