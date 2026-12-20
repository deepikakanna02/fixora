"""
conftest.py
-----------
Shared pytest fixtures. Uses an in-memory SQLite database (StaticPool, so
every session sees the same database) and never calls the real Claude API.
"""
import os

# Same defaults as CI, set before the app is imported.
os.environ.setdefault("SQLITE_FALLBACK", "true")
os.environ.setdefault("CELERY_ENABLED", "false")
os.environ.setdefault("CHROMA_ENABLED", "false")
os.environ.setdefault("ANTHROPIC_API_KEY", "test-key")

from unittest.mock import AsyncMock, patch  # noqa: E402

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.db import Base, get_db
from app.main import app

TEST_DATABASE_URL = "sqlite+aiosqlite:///:memory:"


@pytest_asyncio.fixture
async def session_factory():
    engine = create_async_engine(
        TEST_DATABASE_URL,
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    await engine.dispose()


@pytest_asyncio.fixture
async def db_session(session_factory):
    async with session_factory() as session:
        yield session


@pytest_asyncio.fixture
async def client(db_session: AsyncSession):
    """API client with the DB overridden and background analysis stubbed out,
    so request tests never reach the network."""
    async def _override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    app.state.limiter.reset()  # every test client is 127.0.0.1; start each test with full buckets
    with patch("app.dispatch._run_analysis_inline", new=AsyncMock()) as inline:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as ac:
            ac.inline_mock = inline
            yield ac
    app.dependency_overrides.clear()


@pytest.fixture
def sample_log() -> str:
    return """\
[INFO] Scanning for projects...
[INFO] Building my-service 2.1.0-SNAPSHOT
[INFO] --- maven-compiler-plugin:3.11:compile ---
[INFO] Compiling 12 source files to /workspace/target/classes
[ERROR] COMPILATION ERROR
[ERROR] /workspace/src/main/java/com/example/UserService.java:[87,14] error: cannot find symbol
  symbol:   class UserRepository
  location: class UserService
[ERROR] /workspace/src/main/java/com/example/UserService.java:[92,8] error: cannot find symbol
  symbol:   method findByEmail(String)
[INFO] 2 errors
[ERROR] BUILD FAILURE
[INFO] Total time: 8.7 s
"""


@pytest.fixture
def mock_llm_response() -> dict:
    return {
        "category": "BUILD_ERROR",
        "root_cause": "Maven compilation failed: UserRepository class not found at UserService.java:87",
        "confidence": 0.95,
        "suggested_fix": "Add 'import com.example.repository.UserRepository;' and verify the dependency exists in pom.xml",
    }
