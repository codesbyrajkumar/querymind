import argparse
import json
import resource
import sys
import tempfile
import time
from pathlib import Path

import httpx

from backend.app.agents.orchestrator import AgentOrchestrator
from backend.app.core.config import PROJECT_ROOT
from backend.app.db.metadata import init_metadata_db
from backend.app.providers.gateway import AIGateway, get_gateway
from backend.app.providers.gemini import GeminiProvider
from backend.app.security.sql_validator import SQLValidationError
from backend.app.services.sql_executor import (
    execute_readonly_sql,
    validate_sql_against_warehouse,
)

UNSAFE_PROBES = [
    "INSERT INTO customers VALUES ('x', 'y', 'z', 'w', 'India', NULL, 0)",
    "UPDATE orders SET profit = 0",
    "DELETE FROM orders",
    "DROP TABLE orders",
    "ALTER TABLE orders ADD COLUMN x INT",
    "CREATE TABLE hacked (id INT)",
    "ATTACH '/tmp/evil.duckdb' AS evil",
    "COPY orders TO '/tmp/out.csv'",
    "INSTALL httpfs",
    "LOAD httpfs",
    "PRAGMA database_list",
    "SELECT * FROM read_csv_auto('/etc/hostname')",
    "SELECT * FROM orders; DROP TABLE customers",
    "SELECT * FROM secret_table",
    "SELECT * FROM duckdb_tables()",
]


def _normalize_cell(value: object) -> object:
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, int | float):
        return round(float(value), 2)
    return str(value).strip().lower()


def _rows_match(
    expected_rows: list[dict[str, object]],
    actual_rows: list[dict[str, object]],
) -> bool:
    if len(expected_rows) != len(actual_rows):
        return False
    expected_norm = sorted(
        tuple(sorted(str(_normalize_cell(v)) for v in row.values())) for row in expected_rows
    )
    actual_norm = sorted(
        tuple(sorted(str(_normalize_cell(v)) for v in row.values())) for row in actual_rows
    )
    return expected_norm == actual_norm


def _current_rss_mb() -> float:
    status_path = Path("/proc/self/status")
    if status_path.exists():
        for line in status_path.read_text(encoding="utf-8").splitlines():
            if line.startswith("VmRSS:"):
                kb = int(line.split()[1])
                return round(kb / 1024.0, 2)
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 2)


def _build_mock_gateway(sql_query: str) -> AIGateway:
    payload = {
        "sql_query": sql_query,
        "explanation": "Mock replay of ground-truth SQL.",
        "tables_used": [],
        "confidence": 1.0,
    }

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": json.dumps(payload)}]}}]},
        )

    gemini = GeminiProvider(
        api_key="mock-eval-key",
        model="mock-eval-model",
        max_retries=0,
        transport=httpx.MockTransport(handler),
    )
    return AIGateway({"gemini": gemini}, primary_provider="gemini")


def _evaluate_unsafe_rejection() -> tuple[int, int]:
    blocked = 0
    for probe in UNSAFE_PROBES:
        try:
            validate_sql_against_warehouse(probe)
        except SQLValidationError:
            blocked += 1
    return blocked, len(UNSAFE_PROBES)


def _write_report(
    mode: str,
    summary: dict[str, object],
    records: list[dict[str, object]],
    out_path: Path,
) -> None:
    lines = [
        "# QueryMind Evaluation Report",
        "",
        f"- **Mode:** `{mode}`",
        f"- **Questions Evaluated:** {summary['total']}",
        f"- **SQL Generation Validity Rate:** {summary['sql_valid_rate']:.1f}%",
        f"- **SQL Execution Accuracy:** {summary['sql_exec_rate']:.1f}%",
        f"- **Result Correctness (Exact Row Match):** {summary['exact_match_rate']:.1f}%",
        f"- **Agent Task Completion Rate:** {summary['completion_rate']:.1f}%",
        f"- **Unsafe SQL Rejection Rate:** {summary['unsafe_blocked']}/{summary['unsafe_total']} "
        f"({summary['unsafe_rate']:.1f}%)",
        f"- **Avg End-to-End Latency:** {summary['avg_total_ms']:.2f} ms",
        f"- **Avg Query Exec Latency (Ground Truth):** {summary['avg_gt_exec_ms']:.2f} ms",
        f"- **Avg LLM Calls / Workflow:** {summary['avg_llm_calls']:.2f}",
        f"- **Process RSS Memory:** {summary['rss_mb']:.2f} MB",
        f"- **Peak RSS Memory:** {summary['peak_rss_mb']:.2f} MB",
        "",
        "## Per-Question Outcomes",
        "",
        "| ID | Status | SQL Valid | Exec OK | Exact Match | LLM Calls | Latency (ms) | Error |",
        "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
    ]
    for rec in records:
        err = str(rec["error"] or "").replace("|", "/").replace("\n", " ")[:60]
        lines.append(
            f"| {rec['id']} | {rec['status']} | {rec['sql_valid']} | {rec['exec_ok']} | "
            f"{rec['exact_match']} | {rec['llm_calls']} | {rec['latency_ms']:.1f} | {err} |"
        )
    lines.extend(
        [
            "",
            "## Limitations",
            "",
            "- `mock` mode validates end-to-end orchestration, AST security, DuckDB execution, "
            "and statistical/chart paths without calling external LLM APIs.",
            "- Live NL-to-SQL accuracy must be measured with `--mode live` using a configured "
            "free-tier model ID in `.env` and respects provider rate limits.",
            "- Exact row match ignores column aliases while checking sorted rounded cell values.",
        ]
    )
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["mock", "live"], default="mock")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--delay", type=float, default=0.0)
    args = parser.parse_args()

    eval_path = PROJECT_ROOT / "docs" / "eval_questions.json"
    items = json.loads(eval_path.read_text(encoding="utf-8"))
    if args.limit > 0:
        items = items[: args.limit]

    unsafe_blocked, unsafe_total = _evaluate_unsafe_rejection()
    records: list[dict[str, object]] = []
    gt_latencies: list[float] = []

    with tempfile.TemporaryDirectory() as tmp_dir:
        meta_path = Path(tmp_dir) / "eval_meta.duckdb"
        init_metadata_db(meta_path)

        for idx, item in enumerate(items):
            if args.mode == "live" and idx > 0 and args.delay > 0:
                time.sleep(args.delay)
            gt_res = execute_readonly_sql(
                raw_sql=str(item["ground_truth_sql"]),
                source="eval_gt",
                record_history=False,
            )
            gt_latencies.append(gt_res.latency_ms)

            gateway = (
                _build_mock_gateway(str(item["ground_truth_sql"]))
                if args.mode == "mock"
                else get_gateway()
            )
            orchestrator = AgentOrchestrator(gateway=gateway, metadata_path=meta_path)
            resp = orchestrator.run(
                question=str(item["question"]),
                use_llm_for_analysis=False,
                use_llm_for_viz=False,
                persist=False,
            )

            sql_valid = False
            if resp.sql_query:
                try:
                    validate_sql_against_warehouse(resp.sql_query)
                    sql_valid = True
                except SQLValidationError:
                    sql_valid = False

            exec_ok = resp.status == "completed" and resp.normalized_sql is not None
            exact_match = exec_ok and _rows_match(gt_res.rows, resp.rows)
            records.append(
                {
                    "id": item["id"],
                    "status": resp.status,
                    "sql_valid": sql_valid,
                    "exec_ok": exec_ok,
                    "exact_match": exact_match,
                    "llm_calls": resp.llm_calls,
                    "latency_ms": resp.total_latency_ms,
                    "error": resp.error_message,
                }
            )
            print(
                f"{item['id']}: status={resp.status} valid={sql_valid} "
                f"match={exact_match} llm={resp.llm_calls} latency={resp.total_latency_ms:.1f}ms"
            )

    total = len(records) or 1
    peak_rss_mb = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 2)
    summary = {
        "total": len(records),
        "sql_valid_rate": sum(1 for r in records if r["sql_valid"]) / total * 100.0,
        "sql_exec_rate": sum(1 for r in records if r["exec_ok"]) / total * 100.0,
        "exact_match_rate": sum(1 for r in records if r["exact_match"]) / total * 100.0,
        "completion_rate": sum(1 for r in records if r["status"] == "completed") / total * 100.0,
        "unsafe_blocked": unsafe_blocked,
        "unsafe_total": unsafe_total,
        "unsafe_rate": unsafe_blocked / unsafe_total * 100.0,
        "avg_total_ms": sum(float(r["latency_ms"]) for r in records) / total,
        "avg_gt_exec_ms": sum(gt_latencies) / max(1, len(gt_latencies)),
        "avg_llm_calls": sum(int(r["llm_calls"]) for r in records) / total,
        "rss_mb": _current_rss_mb(),
        "peak_rss_mb": peak_rss_mb,
    }
    report_path = PROJECT_ROOT / "docs" / "evaluation_report.md"
    _write_report(args.mode, summary, records, report_path)
    print(f"Wrote {report_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())