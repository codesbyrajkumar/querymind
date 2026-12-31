import platform
import resource
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

from backend.app.agents.viz_agent import choose_deterministic_chart
from backend.app.core.config import PROJECT_ROOT, get_settings
from backend.app.db.metadata import init_metadata_db
from backend.app.db.warehouse import init_warehouse
from backend.app.services.ingestion import ingest_uploaded_file
from backend.app.services.sql_executor import (
    execute_readonly_sql,
    validate_sql_against_warehouse,
)
from backend.app.services.stats import compute_result_statistics

BENCHMARK_QUERIES = {
    "regional_sales": (
        "SELECT region, SUM(net_amount) AS rev, SUM(profit) AS profit "
        "FROM orders WHERE status IN ('Completed', 'Pending') GROUP BY region"
    ),
    "top_products": (
        "SELECT p.product_name, SUM(oi.line_revenue) AS rev "
        "FROM order_items oi JOIN products p ON oi.product_id = p.product_id "
        "JOIN orders o ON oi.order_id = o.order_id "
        "WHERE o.status IN ('Completed', 'Pending') "
        "GROUP BY p.product_name ORDER BY rev DESC LIMIT 10"
    ),
    "monthly_profit": (
        "SELECT order_month, SUM(profit) AS total_profit FROM orders "
        "WHERE status IN ('Completed', 'Pending') "
        "GROUP BY order_month ORDER BY order_month"
    ),
    "outstanding_customers": (
        "SELECT c.customer_name, SUM(p.outstanding_balance) AS bal "
        "FROM payments p JOIN customers c ON p.customer_id = c.customer_id "
        "GROUP BY c.customer_name HAVING SUM(p.outstanding_balance) > 0 "
        "ORDER BY bal DESC LIMIT 10"
    ),
}


def _rss_mb() -> float:
    status_path = Path("/proc/self/status")
    if status_path.exists():
        for line in status_path.read_text(encoding="utf-8").splitlines():
            if line.startswith("VmRSS:"):
                return round(int(line.split()[1]) / 1024.0, 2)
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 2)


def _file_size_mb(path: Path) -> float:
    if not path.exists():
        return 0.0
    return round(path.stat().st_size / (1024 * 1024), 2)


def _stats_ms(values: list[float]) -> dict[str, float]:
    arr = np.asarray(values, dtype=float)
    return {
        "min_ms": round(float(np.min(arr)), 2),
        "p50_ms": round(float(np.percentile(arr, 50)), 2),
        "p95_ms": round(float(np.percentile(arr, 95)), 2),
        "mean_ms": round(float(np.mean(arr)), 2),
        "max_ms": round(float(np.max(arr)), 2),
    }


def _benchmark_ingestion(orders_csv: Path, runs: int = 3) -> dict[str, object]:
    csv_bytes = orders_csv.read_bytes()
    timings: list[float] = []
    row_count = 0
    for idx in range(runs):
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            wh = tmp_path / f"wh_{idx}.duckdb"
            md = tmp_path / f"md_{idx}.duckdb"
            init_warehouse(wh)
            init_metadata_db(md)
            start = time.perf_counter()
            record = ingest_uploaded_file(
                filename="orders.csv",
                content=csv_bytes,
                table_name_override="bench_orders",
                warehouse_path=wh,
                metadata_path=md,
            )
            timings.append((time.perf_counter() - start) * 1000.0)
            row_count = int(record["row_count"])
    stats = _stats_ms(timings)
    return {
        "file_size_kb": round(len(csv_bytes) / 1024.0, 1),
        "row_count": row_count,
        "runs": runs,
        **stats,
    }


def _benchmark_queries(
    iterations: int = 10,
) -> tuple[list[dict[str, object]], list[dict[str, object]], list[dict[str, object]]]:
    val_rows: list[dict[str, object]] = []
    exec_rows: list[dict[str, object]] = []
    post_rows: list[dict[str, object]] = []

    for name, sql in BENCHMARK_QUERIES.items():
        validate_sql_against_warehouse(sql)
        warmup_res = execute_readonly_sql(sql, source="bench", record_history=False)

        val_times: list[float] = []
        for _ in range(iterations):
            start = time.perf_counter()
            validate_sql_against_warehouse(sql)
            val_times.append((time.perf_counter() - start) * 1000.0)
        val_rows.append({"query": name, **_stats_ms(val_times)})

        exec_times: list[float] = []
        for _ in range(iterations):
            res = execute_readonly_sql(sql, source="bench", record_history=False)
            exec_times.append(res.latency_ms)
        exec_rows.append(
            {
                "query": name,
                "rows": warmup_res.row_count,
                **_stats_ms(exec_times),
            }
        )

        post_times: list[float] = []
        for _ in range(iterations):
            start = time.perf_counter()
            compute_result_statistics(warmup_res.columns, warmup_res.rows)
            choose_deterministic_chart(name.replace("_", " "), warmup_res.columns, warmup_res.rows)
            post_times.append((time.perf_counter() - start) * 1000.0)
        post_rows.append({"query": name, **_stats_ms(post_times)})

    return val_rows, exec_rows, post_rows


def _write_report(
    out_path: Path,
    env: dict[str, object],
    ingestion: dict[str, object],
    val_rows: list[dict[str, object]],
    exec_rows: list[dict[str, object]],
    post_rows: list[dict[str, object]],
) -> None:
    lines = [
        "# QueryMind Benchmark Report",
        "",
        "## Environment",
        "",
        f"- **Platform:** `{env['platform']}`",
        f"- **Python:** `{env['python']}`",
        f"- **Iterations per Query:** {env['iterations']}",
        f"- **Warehouse DB Size:** {env['warehouse_mb']:.2f} MB",
        f"- **Metadata DB Size:** {env['metadata_mb']:.2f} MB",
        f"- **Process RSS Memory:** {env['rss_mb']:.2f} MB",
        f"- **Peak RSS Memory:** {env['peak_rss_mb']:.2f} MB",
        "",
        "## CSV Ingestion (`orders.csv`)",
        "",
        "| Rows | File Size (KB) | Runs | Min (ms) | P50 (ms) | P95 (ms) | Mean (ms) | Max (ms) |",
        "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
        (
            f"| {ingestion['row_count']} | {ingestion['file_size_kb']:.1f} | "
            f"{ingestion['runs']} | {ingestion['min_ms']:.2f} | {ingestion['p50_ms']:.2f} | "
            f"{ingestion['p95_ms']:.2f} | {ingestion['mean_ms']:.2f} | {ingestion['max_ms']:.2f} |"
        ),
        "",
        "## SQL Validation (`sqlglot` AST + Schema Allowlist)",
        "",
        "| Query | Min (ms) | P50 (ms) | P95 (ms) | Mean (ms) | Max (ms) |",
        "| :--- | :--- | :--- | :--- | :--- | :--- |",
    ]
    for row in val_rows:
        lines.append(
            f"| {row['query']} | {row['min_ms']:.2f} | {row['p50_ms']:.2f} | "
            f"{row['p95_ms']:.2f} | {row['mean_ms']:.2f} | {row['max_ms']:.2f} |"
        )

    lines.extend(
        [
            "",
            "## Read-Only DuckDB Execution (Includes Validation)",
            "",
            "| Query | Rows | Min (ms) | P50 (ms) | P95 (ms) | Mean (ms) | Max (ms) |",
            "| :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
        ]
    )
    for row in exec_rows:
        lines.append(
            f"| {row['query']} | {row['rows']} | {row['min_ms']:.2f} | {row['p50_ms']:.2f} | "
            f"{row['p95_ms']:.2f} | {row['mean_ms']:.2f} | {row['max_ms']:.2f} |"
        )

    lines.extend(
        [
            "",
            "## Deterministic Stats + Chart Selection",
            "",
            "| Query | Min (ms) | P50 (ms) | P95 (ms) | Mean (ms) | Max (ms) |",
            "| :--- | :--- | :--- | :--- | :--- | :--- |",
        ]
    )
    for row in post_rows:
        lines.append(
            f"| {row['query']} | {row['min_ms']:.2f} | {row['p50_ms']:.2f} | "
            f"{row['p95_ms']:.2f} | {row['mean_ms']:.2f} | {row['max_ms']:.2f} |"
        )

    lines.extend(
        [
            "",
            "## Notes",
            "",
            "- All numbers above are measured locally with zero external LLM API calls.",
            "- End-to-end AI latency depends on network RTT and provider load; "
            "measure live runs with `uv run python -m scripts.run_eval --mode live`.",
        ]
    )
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    orders_csv = PROJECT_ROOT / "data" / "generated" / "orders.csv"
    if not orders_csv.exists():
        print("Missing data/generated/orders.csv; run uv run python -m scripts.generate_dataset")
        return 1

    iterations = 10
    ingestion = _benchmark_ingestion(orders_csv, runs=3)
    val_rows, exec_rows, post_rows = _benchmark_queries(iterations=iterations)

    settings = get_settings()
    env = {
        "platform": platform.platform(),
        "python": sys.version.split()[0],
        "iterations": iterations,
        "warehouse_mb": _file_size_mb(settings.resolved_warehouse_path),
        "metadata_mb": _file_size_mb(settings.resolved_metadata_path),
        "rss_mb": _rss_mb(),
        "peak_rss_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 2),
    }
    report_path = PROJECT_ROOT / "docs" / "benchmark_report.md"
    _write_report(report_path, env, ingestion, val_rows, exec_rows, post_rows)
    print(f"Ingestion P50: {ingestion['p50_ms']:.2f} ms ({ingestion['row_count']} rows)")
    for row in exec_rows:
        print(f"Exec {row['query']}: P50={row['p50_ms']:.2f} ms, P95={row['p95_ms']:.2f} ms")
    print(f"RSS: {env['rss_mb']:.2f} MB | Peak RSS: {env['peak_rss_mb']:.2f} MB")
    print(f"Wrote {report_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())