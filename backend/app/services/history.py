import uuid
from pathlib import Path

from backend.app.db.metadata import get_metadata_conn


def record_query_history(
    source: str,
    sql_query: str,
    status: str,
    question: str | None = None,
    row_count: int = 0,
    latency_ms: float = 0.0,
    provider: str | None = None,
    model: str | None = None,
    error_message: str | None = None,
    metadata_path: Path | None = None,
) -> str:
    query_id = str(uuid.uuid4())
    safe_error = error_message[:500] if error_message else None
    with get_metadata_conn(metadata_path) as conn:
        conn.execute(
            "INSERT INTO query_history ("
            "query_id, source, question, sql_query, status, row_count, "
            "latency_ms, provider, model, error_message"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                query_id,
                source,
                question,
                sql_query,
                status,
                int(row_count),
                round(float(latency_ms), 2),
                provider,
                model,
                safe_error,
            ],
        )
        conn.execute("CHECKPOINT")
    return query_id


def list_query_history(
    limit: int = 50,
    status_filter: str | None = None,
    metadata_path: Path | None = None,
) -> list[dict[str, object]]:
    bounded_limit = max(1, min(int(limit), 200))
    with get_metadata_conn(metadata_path) as conn:
        if status_filter:
            rows = conn.execute(
                "SELECT query_id, source, question, sql_query, status, row_count, "
                "latency_ms, provider, model, error_message, CAST(created_at AS VARCHAR) "
                "FROM query_history WHERE status = ? "
                "ORDER BY created_at DESC LIMIT ?",
                [status_filter, bounded_limit],
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT query_id, source, question, sql_query, status, row_count, "
                "latency_ms, provider, model, error_message, CAST(created_at AS VARCHAR) "
                "FROM query_history ORDER BY created_at DESC LIMIT ?",
                [bounded_limit],
            ).fetchall()
    return [
        {
            "query_id": str(row[0]),
            "source": str(row[1]),
            "question": str(row[2]) if row[2] is not None else None,
            "sql_query": str(row[3]),
            "status": str(row[4]),
            "row_count": int(row[5]),
            "latency_ms": float(row[6]),
            "provider": str(row[7]) if row[7] is not None else None,
            "model": str(row[8]) if row[8] is not None else None,
            "error_message": str(row[9]) if row[9] is not None else None,
            "created_at": str(row[10]),
        }
        for row in rows
    ]


def get_query_metrics(metadata_path: Path | None = None) -> dict[str, object]:
    with get_metadata_conn(metadata_path) as conn:
        row = conn.execute(
            "SELECT "
            "COUNT(*), "
            "SUM(CASE WHEN status = 'success' THEN 1 ELSE 0 END), "
            "SUM(CASE WHEN status = 'rejected' THEN 1 ELSE 0 END), "
            "SUM(CASE WHEN status IN ('error', 'timeout') THEN 1 ELSE 0 END), "
            "AVG(CASE WHEN status = 'success' THEN latency_ms ELSE NULL END) "
            "FROM query_history"
        ).fetchone()
    total = int(row[0] or 0)
    success = int(row[1] or 0)
    rejected = int(row[2] or 0)
    failed = int(row[3] or 0)
    avg_latency = round(float(row[4]), 2) if row[4] is not None else 0.0
    return {
        "total_queries": total,
        "successful_queries": success,
        "rejected_queries": rejected,
        "failed_queries": failed,
        "avg_latency_ms": avg_latency,
    }