import os
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import declarative_base

DATABASE_URL = os.getenv("DATABASE_URL")
SQLITE_FALLBACK = os.getenv("SQLITE_FALLBACK", "true").lower() == "true"

if not DATABASE_URL or SQLITE_FALLBACK:
    DATABASE_URL = "sqlite+aiosqlite:///./devops_assistant.db"

connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}

engine = create_async_engine(DATABASE_URL, echo=False, connect_args=connect_args)

# async_session_maker is the canonical factory used throughout the app
async_session_maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

# Legacy alias kept for backwards compatibility
AsyncSessionLocal = async_session_maker

Base = declarative_base()


async def get_db():
    """FastAPI dependency that yields an async DB session."""
    async with async_session_maker() as session:
        yield session


async def init_db():
    """Create all tables on startup (idempotent)."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
