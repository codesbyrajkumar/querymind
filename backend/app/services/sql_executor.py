import threading
import time
from dataclasses import dataclass
from pathlib import Path

import duckdb

from backend.app.core.runtime import get_runtime_settings
from backend.app.db.warehouse import get_warehouse_read_conn
from backend.app.security.sql_validator import SQLValidationError, ValidatedSQL, validate_sql
from backend.app.services.history import record_query_history
from backend.app.services.profiling import df_to_records


class QueryTimeoutError(TimeoutError):
    pass


class QueryExecutionError(RuntimeError):
    pass


@dataclass(frozen=True)
class SQLExecutionResult:
    query_id: str
    sql_query: str
    normalized_sql: str
    tables_used: list[str]
    columns: list[str]
    rows: list[dict[str, object]]
    row_count: int
    truncated: bool
    latency_ms: float
    applied_limit: int


def get_schema_allowlist(warehouse_path: Path | None = None) -> dict[str, set[str]]:
    allowlist: dict[str, set[str]] = {}
    with get_warehouse_read_conn(warehouse_path) as conn:
        rows = conn.execute(
            "SELECT table_name, column_name FROM information_schema.columns "
            "WHERE table_schema = 'main' ORDER BY table_name, ordinal_position"
        ).fetchall()
    for table_name, column_name in rows:
        t_key = str(table_name).lower()
        allowlist.setdefault(t_key, set()).add(str(column_name).lower())
    return allowlist


def validate_sql_against_warehouse(
    raw_sql: str,
    max_rows: int | None = None,
    warehouse_path: Path | None = None,
) -> ValidatedSQL:
    runtime = get_runtime_settings()
    allowlist = get_schema_allowlist(warehouse_path=warehouse_path)
    limit = max_rows if max_rows is not None else runtime.max_query_rows
    return validate_sql(raw_sql=raw_sql, schema_allowlist=allowlist, max_rows=limit)


def _interrupt_if_running(
    conn: duckdb.DuckDBPyConnection,
    finished: threading.Event,
    timed_out: threading.Event,
) -> None:
    if finished.is_set():
        return
    timed_out.set()
    try:
        conn.interrupt()
    except Exception:
        pass


def execute_readonly_sql(
    raw_sql: str,
    source: str = "manual",
    question: str | None = None,
    max_rows: int | None = None,
    timeout_seconds: float | None = None,
    provider: str | None = None,
    model: str | None = None,
    warehouse_path: Path | None = None,
    metadata_path: Path | None = None,
    record_history: bool = True,
) -> SQLExecutionResult:
    runtime = get_runtime_settings()
    row_limit = max_rows if max_rows is not None else runtime.max_query_rows
    query_timeout = (
        timeout_seconds if timeout_seconds is not None else runtime.query_timeout_seconds
    )

    try:
        validated = validate_sql_against_warehouse(
            raw_sql=raw_sql,
            max_rows=row_limit,
            warehouse_path=warehouse_path,
        )
    except SQLValidationError as exc:
        if record_history:
            record_query_history(
                source=source,
                sql_query=raw_sql,
                status="rejected",
                question=question,
                provider=provider,
                model=model,
                error_message=str(exc),
                metadata_path=metadata_path,
            )
        raise

    finished = threading.Event()
    timed_out = threading.Event()
    start = time.perf_counter()

    try:
        with get_warehouse_read_conn(warehouse_path) as conn:
            timer = threading.Timer(
                query_timeout,
                _interrupt_if_running,
                args=(conn, finished, timed_out),
            )
            timer.daemon = True
            timer.start()
            try:
                df = conn.execute(validated.bounded_sql).df()
            finally:
                finished.set()
                timer.cancel()
        latency_ms = round((time.perf_counter() - start) * 1000.0, 2)
    except Exception as exc:
        latency_ms = round((time.perf_counter() - start) * 1000.0, 2)
        if timed_out.is_set() or isinstance(exc, duckdb.InterruptException):
            err_msg = f"Query exceeded timeout of {query_timeout:.1f}s"
            if record_history:
                record_query_history(
                    source=source,
                    sql_query=validated.normalized_sql,
                    status="timeout",
                    question=question,
                    latency_ms=latency_ms,
                    provider=provider,
                    model=model,
                    error_message=err_msg,
                    metadata_path=metadata_path,
                )
            raise QueryTimeoutError(err_msg) from exc
        if record_history:
            record_query_history(
                source=source,
                sql_query=validated.normalized_sql,
                status="error",
                question=question,
                latency_ms=latency_ms,
                provider=provider,
                model=model,
                error_message=str(exc),
                metadata_path=metadata_path,
            )
        raise QueryExecutionError(str(exc)) from exc

    truncated = len(df) > validated.applied_limit or validated.was_limit_capped
    if len(df) > validated.applied_limit:
        df = df.iloc[: validated.applied_limit]

    columns = [str(col) for col in df.columns]
    rows = df_to_records(df)
    query_id = ""
    if record_history:
        query_id = record_query_history(
            source=source,
            sql_query=validated.normalized_sql,
            status="success",
            question=question,
            row_count=len(rows),
            latency_ms=latency_ms,
            provider=provider,
            model=model,
            metadata_path=metadata_path,
        )

    return SQLExecutionResult(
        query_id=query_id,
        sql_query=validated.original_sql,
        normalized_sql=validated.normalized_sql,
        tables_used=validated.tables_used,
        columns=columns,
        rows=rows,
        row_count=len(rows),
        truncated=truncated,
        latency_ms=latency_ms,
        applied_limit=validated.applied_limit,
    )