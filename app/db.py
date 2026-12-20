import os
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import declarative_base

DATABASE_URL = os.getenv("DATABASE_URL")
SQLITE_FALLBACK = os.getenv("SQLITE_FALLBACK", "true").lower() == "true"

# Where the SQLite file lives when no DATABASE_URL is used (the image sets
# /app/data/fixora.db, inside its volume, so history survives restarts).
SQLITE_PATH = os.getenv("SQLITE_PATH", "./devops_assistant.db")

if not DATABASE_URL or SQLITE_FALLBACK:
    DATABASE_URL = f"sqlite+aiosqlite:///{SQLITE_PATH}"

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


def _add_missing_columns(sync_conn) -> list[str]:
    """
    Additive schema migration: create_all() makes new tables but never adds
    columns to an existing one, so a database created by an older version
    would fail on the first query. Every column added since is nullable or
    has a default, so ALTER TABLE ... ADD COLUMN is safe on SQLite and Postgres.
    """
    from sqlalchemy import inspect

    inspector = inspect(sync_conn)
    added = []
    for table in Base.metadata.sorted_tables:
        if not inspector.has_table(table.name):
            continue
        existing = {c["name"] for c in inspector.get_columns(table.name)}
        for column in table.columns:
            if column.name in existing:
                continue
            col_type = column.type.compile(dialect=sync_conn.dialect)
            default = ""
            if column.default is not None and getattr(column.default, "is_scalar", False):
                value = column.default.arg
                default = f" DEFAULT {int(value) if isinstance(value, bool) else repr(value)}"
            sync_conn.exec_driver_sql(f'ALTER TABLE {table.name} ADD COLUMN "{column.name}" {col_type}{default}')
            added.append(f"{table.name}.{column.name}")
        for index in table.indexes:
            index.create(sync_conn, checkfirst=True)
    return added


async def init_db():
    """Create tables and add any columns introduced since the database was made (idempotent)."""
    import logging

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        added = await conn.run_sync(_add_missing_columns)
    if added:
        logging.getLogger(__name__).info("Added columns: %s", ", ".join(added))
