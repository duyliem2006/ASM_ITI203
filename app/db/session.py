from collections.abc import AsyncIterator
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import settings


def make_async_database_url(url: str) -> tuple[str, bool]:
    """Chuẩn hóa chuỗi kết nối DB sang async driver (asyncpg cho PostgreSQL, aiosqlite cho SQLite).

    Trả về (async_url, require_ssl). Tự động tách tham số sslmode khỏi query string
    vì asyncpg không nhận sslmode qua URL.
    """
    cleaned = url.strip()
    if cleaned.startswith("postgres://"):
        cleaned = "postgresql+asyncpg://" + cleaned[len("postgres://") :]
    elif cleaned.startswith("postgresql://"):
        cleaned = "postgresql+asyncpg://" + cleaned[len("postgresql://") :]
    elif cleaned.startswith("postgresql+psycopg2://"):
        cleaned = "postgresql+asyncpg://" + cleaned[len("postgresql+psycopg2://") :]
    elif cleaned.startswith("postgresql+psycopg://"):
        cleaned = "postgresql+asyncpg://" + cleaned[len("postgresql+psycopg://") :]
    elif cleaned == "sqlite://" or cleaned.startswith("sqlite:///"):
        cleaned = "sqlite+aiosqlite://" + cleaned[len("sqlite://") :]

    require_ssl = False
    if cleaned.startswith("postgresql+asyncpg://"):
        parts = urlsplit(cleaned)
        if parts.query:
            filtered_query: list[tuple[str, str]] = []
            for key, value in parse_qsl(parts.query, keep_blank_values=True):
                if key.lower() == "sslmode":
                    if value.lower() in {"require", "verify-ca", "verify-full"}:
                        require_ssl = True
                    continue
                filtered_query.append((key, value))
            cleaned = urlunsplit(parts._replace(query=urlencode(filtered_query)))

    return cleaned, require_ssl


ASYNC_DATABASE_URL, _REQUIRE_SSL = make_async_database_url(settings.database_url)
IS_SQLITE = ASYNC_DATABASE_URL.startswith("sqlite")

_engine_kwargs: dict = {}
if not IS_SQLITE:
    _connect_args: dict = {
        # Bắt buộc tắt statement cache khi kết nối qua Supabase Supavisor Transaction Pooler (cổng 6543)
        "statement_cache_size": 0,
        "prepared_statement_cache_size": 0,
    }
    if _REQUIRE_SSL or "supabase.com" in ASYNC_DATABASE_URL or "supabase.co" in ASYNC_DATABASE_URL:
        _connect_args["ssl"] = "require"

    _engine_kwargs = {
        # Dùng NullPool cho môi trường Serverless (Vercel) để tránh giữ kết nối nhàn rỗi
        "poolclass": NullPool,
        "connect_args": _connect_args,
    }

engine: AsyncEngine = create_async_engine(
    ASYNC_DATABASE_URL,
    **_engine_kwargs,
)

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    autoflush=False,
    expire_on_commit=False,
)


async def get_db() -> AsyncIterator[AsyncSession]:
    async with AsyncSessionLocal() as db:
        yield db
