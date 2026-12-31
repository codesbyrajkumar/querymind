from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from threading import Lock

import duckdb

from backend.app.core.config import get_settings

_warehouse_lock = Lock()


def _resolve_path(db_path: Path | None = None) -> Path:
    return db_path if db_path is not None else get_settings().resolved_warehouse_path


def init_warehouse(db_path: Path | None = None) -> Path:
    path = _resolve_path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with _warehouse_lock:
        conn = duckdb.connect(str(path), read_only=False)
        try:
            conn.execute("SELECT 1").fetchone()
            conn.execute("CHECKPOINT")
        finally:
            conn.close()
    return path


@contextmanager
def get_warehouse_write_conn(
    db_path: Path | None = None,
) -> Generator[duckdb.DuckDBPyConnection, None, None]:
    path = _resolve_path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with _warehouse_lock:
        conn = duckdb.connect(str(path), read_only=False)
        try:
            yield conn
        finally:
            conn.close()


@contextmanager
def get_warehouse_read_conn(
    db_path: Path | None = None,
) -> Generator[duckdb.DuckDBPyConnection, None, None]:
    path = _resolve_path(db_path)
    if not path.exists():
        init_warehouse(path)
    with _warehouse_lock:
        conn = duckdb.connect(
            str(path),
            read_only=True,
            config={
                "enable_external_access": "false",
                "autoinstall_known_extensions": "false",
                "autoload_known_extensions": "false",
            },
        )
        try:
            yield conn
        finally:
            conn.close()


def list_warehouse_tables(db_path: Path | None = None) -> list[str]:
    with get_warehouse_read_conn(db_path) as conn:
        rows = conn.execute(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = 'main' ORDER BY table_name"
        ).fetchall()
    return [row[0] for row in rows]