from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from threading import Lock

import duckdb

from backend.app.core.config import get_settings

_metadata_lock = Lock()

METADATA_SCHEMA_SQL = [
    """
    CREATE TABLE IF NOT EXISTS datasets (
        dataset_id VARCHAR PRIMARY KEY,
        table_name VARCHAR UNIQUE NOT NULL,
        original_filename VARCHAR NOT NULL,
        source_type VARCHAR NOT NULL,
        row_count BIGINT NOT NULL,
        column_count INTEGER NOT NULL,
        size_bytes BIGINT NOT NULL,
        schema_json VARCHAR NOT NULL,
        profile_json VARCHAR NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS query_history (
        query_id VARCHAR PRIMARY KEY,
        source VARCHAR NOT NULL,
        question VARCHAR,
        sql_query VARCHAR NOT NULL,
        status VARCHAR NOT NULL,
        row_count INTEGER DEFAULT 0,
        latency_ms DOUBLE DEFAULT 0.0,
        provider VARCHAR,
        model VARCHAR,
        error_message VARCHAR,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS agent_runs (
        run_id VARCHAR PRIMARY KEY,
        question VARCHAR NOT NULL,
        status VARCHAR NOT NULL,
        sql_query VARCHAR,
        answer_summary VARCHAR,
        insights_json VARCHAR,
        chart_spec_json VARCHAR,
        provider VARCHAR,
        model VARCHAR,
        llm_calls INTEGER DEFAULT 0,
        tool_calls INTEGER DEFAULT 0,
        total_latency_ms DOUBLE DEFAULT 0.0,
        error_message VARCHAR,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS tool_calls (
        call_id VARCHAR PRIMARY KEY,
        run_id VARCHAR NOT NULL,
        step_order INTEGER NOT NULL,
        agent_name VARCHAR NOT NULL,
        tool_name VARCHAR NOT NULL,
        status VARCHAR NOT NULL,
        input_summary VARCHAR,
        output_summary VARCHAR,
        latency_ms DOUBLE DEFAULT 0.0,
        error_message VARCHAR,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """,
]


def _resolve_path(db_path: Path | None = None) -> Path:
    return db_path if db_path is not None else get_settings().resolved_metadata_path


def init_metadata_db(db_path: Path | None = None) -> Path:
    path = _resolve_path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with _metadata_lock:
        conn = duckdb.connect(str(path), read_only=False)
        try:
            for statement in METADATA_SCHEMA_SQL:
                conn.execute(statement)
            conn.execute("CHECKPOINT")
        finally:
            conn.close()
    return path


@contextmanager
def get_metadata_conn(
    db_path: Path | None = None,
) -> Generator[duckdb.DuckDBPyConnection, None, None]:
    path = _resolve_path(db_path)
    if not path.exists():
        init_metadata_db(path)
    with _metadata_lock:
        conn = duckdb.connect(str(path), read_only=False)
        try:
            yield conn
        finally:
            conn.close()


def get_metadata_counts(db_path: Path | None = None) -> dict[str, int]:
    with get_metadata_conn(db_path) as conn:
        datasets = conn.execute("SELECT COUNT(*) FROM datasets").fetchone()[0]
        queries = conn.execute("SELECT COUNT(*) FROM query_history").fetchone()[0]
        runs = conn.execute("SELECT COUNT(*) FROM agent_runs").fetchone()[0]
    return {
        "datasets": int(datasets),
        "queries": int(queries),
        "agent_runs": int(runs),
    }