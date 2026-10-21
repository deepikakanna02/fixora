"""
conftest.py
-----------
Shared pytest fixtures for the LLM DevOps Assistant test suite.
Uses an in-memory SQLite database so no external services are needed.
"""

import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker

from app.main import app
from app.db import Base, get_db

TEST_DATABASE_URL = "sqlite+aiosqlite:///:memory:"


@pytest_asyncio.fixture
async def db_session():
    """Create an isolated in-memory SQLite database for each test."""
    engine = create_async_engine(
        TEST_DATABASE_URL,
        connect_args={"check_same_thread": False},
        echo=False,
    )

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with factory() as session:
        yield session

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)

    await engine.dispose()


@pytest_asyncio.fixture
async def client(db_session: AsyncSession):
    """FastAPI test client with the real DB dependency overridden."""
    async def _override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://testserver",
    ) as ac:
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
        "chain_of_thought": "The log shows COMPILATION ERROR and 'cannot find symbol: class UserRepository'.",
    }
