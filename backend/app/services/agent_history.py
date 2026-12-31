import json
from pathlib import Path

from backend.app.db.metadata import get_metadata_conn
from backend.app.schemas.agent import AgentRunResponse


def save_agent_run(
    response: AgentRunResponse,
    metadata_path: Path | None = None,
) -> None:
    insights_payload = response.analysis.model_dump() if response.analysis else None
    chart_payload = response.chart_spec.model_dump() if response.chart_spec else None
    answer_summary = response.analysis.summary if response.analysis else None

    with get_metadata_conn(metadata_path) as conn:
        conn.execute(
            "INSERT INTO agent_runs ("
            "run_id, question, status, sql_query, answer_summary, "
            "insights_json, chart_spec_json, provider, model, "
            "llm_calls, tool_calls, total_latency_ms, error_message"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                response.run_id,
                response.question,
                response.status,
                response.normalized_sql or response.sql_query,
                answer_summary,
                json.dumps(insights_payload) if insights_payload is not None else None,
                json.dumps(chart_payload) if chart_payload is not None else None,
                response.provider,
                response.model,
                int(response.llm_calls),
                int(response.tool_calls),
                round(float(response.total_latency_ms), 2),
                response.error_message[:500] if response.error_message else None,
            ],
        )
        for trace in response.tool_traces:
            call_id = f"{response.run_id}-{trace.step_order}"
            conn.execute(
                "INSERT INTO tool_calls ("
                "call_id, run_id, step_order, agent_name, tool_name, status, "
                "input_summary, output_summary, latency_ms, error_message"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    call_id,
                    response.run_id,
                    int(trace.step_order),
                    trace.agent_name,
                    trace.tool_name,
                    trace.status,
                    trace.input_summary,
                    trace.output_summary,
                    round(float(trace.latency_ms), 2),
                    trace.error_message,
                ],
            )
        conn.execute("CHECKPOINT")


def list_agent_runs(
    limit: int = 50,
    status_filter: str | None = None,
    metadata_path: Path | None = None,
) -> list[dict[str, object]]:
    bounded_limit = max(1, min(int(limit), 200))
    with get_metadata_conn(metadata_path) as conn:
        if status_filter:
            rows = conn.execute(
                "SELECT run_id, question, status, sql_query, answer_summary, "
                "provider, model, llm_calls, tool_calls, total_latency_ms, "
                "error_message, CAST(created_at AS VARCHAR) "
                "FROM agent_runs WHERE status = ? "
                "ORDER BY created_at DESC LIMIT ?",
                [status_filter, bounded_limit],
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT run_id, question, status, sql_query, answer_summary, "
                "provider, model, llm_calls, tool_calls, total_latency_ms, "
                "error_message, CAST(created_at AS VARCHAR) "
                "FROM agent_runs ORDER BY created_at DESC LIMIT ?",
                [bounded_limit],
            ).fetchall()
    return [
        {
            "run_id": str(row[0]),
            "question": str(row[1]),
            "status": str(row[2]),
            "sql_query": str(row[3]) if row[3] is not None else None,
            "answer_summary": str(row[4]) if row[4] is not None else None,
            "provider": str(row[5]) if row[5] is not None else None,
            "model": str(row[6]) if row[6] is not None else None,
            "llm_calls": int(row[7] or 0),
            "tool_calls": int(row[8] or 0),
            "total_latency_ms": float(row[9] or 0.0),
            "error_message": str(row[10]) if row[10] is not None else None,
            "created_at": str(row[11]),
        }
        for row in rows
    ]


def get_agent_run_detail(
    run_id: str,
    metadata_path: Path | None = None,
) -> dict[str, object]:
    with get_metadata_conn(metadata_path) as conn:
        row = conn.execute(
            "SELECT run_id, question, status, sql_query, answer_summary, "
            "insights_json, chart_spec_json, provider, model, llm_calls, "
            "tool_calls, total_latency_ms, error_message, CAST(created_at AS VARCHAR) "
            "FROM agent_runs WHERE run_id = ?",
            [run_id],
        ).fetchone()
        if row is None:
            raise KeyError(run_id)
        trace_rows = conn.execute(
            "SELECT step_order, agent_name, tool_name, status, input_summary, "
            "output_summary, latency_ms, error_message "
            "FROM tool_calls WHERE run_id = ? ORDER BY step_order ASC",
            [run_id],
        ).fetchall()
    traces = [
        {
            "step_order": int(tr[0]),
            "agent_name": str(tr[1]),
            "tool_name": str(tr[2]),
            "status": str(tr[3]),
            "input_summary": str(tr[4] or ""),
            "output_summary": str(tr[5] or ""),
            "latency_ms": float(tr[6] or 0.0),
            "error_message": str(tr[7]) if tr[7] is not None else None,
        }
        for tr in trace_rows
    ]
    return {
        "run_id": str(row[0]),
        "question": str(row[1]),
        "status": str(row[2]),
        "sql_query": str(row[3]) if row[3] is not None else None,
        "answer_summary": str(row[4]) if row[4] is not None else None,
        "insights": json.loads(row[5]) if row[5] else None,
        "chart_spec": json.loads(row[6]) if row[6] else None,
        "provider": str(row[7]) if row[7] is not None else None,
        "model": str(row[8]) if row[8] is not None else None,
        "llm_calls": int(row[9] or 0),
        "tool_calls": int(row[10] or 0),
        "total_latency_ms": float(row[11] or 0.0),
        "error_message": str(row[12]) if row[12] is not None else None,
        "created_at": str(row[13]),
        "tool_traces": traces,
    }