"""init_db adds columns introduced after a database was created."""
import sqlite3

import pytest
from sqlalchemy.ext.asyncio import create_async_engine

from app import db as db_module


@pytest.mark.asyncio
async def test_init_db_adds_missing_columns(tmp_path, monkeypatch):
    path = tmp_path / "old.db"
    con = sqlite3.connect(path)
    # The failure_records table as Phase 1 shipped it (no evidence/signature/source).
    con.execute("""CREATE TABLE failure_records (
        id INTEGER PRIMARY KEY AUTOINCREMENT, job_name VARCHAR(255), build_number INTEGER,
        timestamp DATETIME, raw_log_url VARCHAR(1024), cleaned_log_snippet TEXT,
        log_hash VARCHAR(64), is_duplicate BOOLEAN, duplicate_of_id INTEGER,
        category VARCHAR(100), root_cause TEXT, confidence FLOAT, suggested_fix TEXT,
        chain_of_thought TEXT, model_used VARCHAR(100), prompt_tokens INTEGER,
        completion_tokens INTEGER, estimated_cost_usd FLOAT, similar_failures TEXT,
        status VARCHAR(50), error_message TEXT)""")
    con.execute("INSERT INTO failure_records (job_name, build_number, status) VALUES ('old', 1, 'completed')")
    con.commit()
    con.close()

    engine = create_async_engine(f"sqlite+aiosqlite:///{path}")
    monkeypatch.setattr(db_module, "engine", engine)
    await db_module.init_db()
    await db_module.init_db()  # idempotent
    await engine.dispose()

    con = sqlite3.connect(path)
    cols = {r[1] for r in con.execute("PRAGMA table_info(failure_records)")}
    indexes = {r[1] for r in con.execute("PRAGMA index_list(failure_records)")}
    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    row = con.execute("SELECT job_name, signature FROM failure_records").fetchone()
    con.close()
    assert {"evidence", "signature", "signature_text", "source", "source_url", "external_id"} <= cols
    assert "ix_failure_records_signature" in indexes
    assert "connected_repos" in tables
    assert row == ("old", None)
