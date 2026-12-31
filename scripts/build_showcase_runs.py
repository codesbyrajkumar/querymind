import argparse
import json
import sys
import tempfile
import time
import uuid
from pathlib import Path

import numpy as np

from backend.app.agents.orchestrator import AgentOrchestrator
from backend.app.agents.viz_agent import choose_deterministic_chart
from backend.app.core.config import PROJECT_ROOT, get_settings
from backend.app.db.metadata import init_metadata_db
from backend.app.db.warehouse import init_warehouse, list_warehouse_tables
from backend.app.providers.gateway import get_gateway
from backend.app.schemas.agent import AgentRunResponse, AnalysisOutput, RunContext
from backend.app.schemas.chart import ChartSpec
from backend.app.services.ingestion import ingest_dataframe
from backend.app.services.sql_executor import SQLExecutionResult
from backend.app.services.stats import build_deterministic_analysis
from backend.app.tools.registry import build_default_registry
from scripts.generate_dataset import (
    SEED,
    generate_customers,
    generate_orders_items_payments,
    generate_products,
)

SHOWCASE_OUTPUT_PATH = PROJECT_ROOT / "docs" / "showcase_runs.json"

SHOWCASE_SPECS: list[dict[str, str]] = [
    {
        "id": "discount_margin_anomaly",
        "label": "Discount & Margin Anomaly",
        "question": "Identify unusual discount and margin patterns by month and region.",
        "explanation": (
            "Computes monthly discount percentage and profit margin per region across "
            "active orders to surface pricing or margin anomalies."
        ),
        "sql_query": (
            "SELECT order_month, region, "
            "ROUND(SUM(discount_amount) * 100.0 / NULLIF(SUM(gross_amount), 0), 2) "
            "AS discount_pct, "
            "ROUND(SUM(profit) * 100.0 / NULLIF(SUM(net_amount), 0), 2) "
            "AS profit_margin_pct "
            "FROM orders "
            "WHERE status IN ('Completed', 'Pending') "
            "GROUP BY order_month, region "
            "ORDER BY order_month, region"
        ),
    },
    {
        "id": "regional_sales_profit",
        "label": "Regional Sales & Profit",
        "question": "Compare sales and profit across regions.",
        "explanation": (
            "Aggregates net revenue, total profit, order count, and profit margin "
            "by region for completed and pending orders."
        ),
        "sql_query": (
            "SELECT region, "
            "ROUND(SUM(net_amount), 2) AS total_revenue, "
            "ROUND(SUM(profit), 2) AS total_profit, "
            "COUNT(*) AS order_count, "
            "ROUND(SUM(profit) * 100.0 / NULLIF(SUM(net_amount), 0), 2) AS margin_pct "
            "FROM orders "
            "WHERE status IN ('Completed', 'Pending') "
            "GROUP BY region "
            "ORDER BY total_revenue DESC"
        ),
    },
    {
        "id": "monthly_profit_growth",
        "label": "Monthly Profit Growth",
        "question": "What is our monthly profit growth?",
        "explanation": (
            "Calculates monthly total profit, total revenue, and month-over-month "
            "profit growth percentage using a DuckDB LAG window function."
        ),
        "sql_query": (
            "WITH monthly AS ("
            "SELECT order_month, "
            "ROUND(SUM(profit), 2) AS total_profit, "
            "ROUND(SUM(net_amount), 2) AS total_revenue "
            "FROM orders "
            "WHERE status IN ('Completed', 'Pending') "
            "GROUP BY order_month"
            ") "
            "SELECT order_month, total_profit, total_revenue, "
            "ROUND((total_profit - LAG(total_profit) OVER (ORDER BY order_month)) * 100.0 / "
            "NULLIF(ABS(LAG(total_profit) OVER (ORDER BY order_month)), 0), 2) "
            "AS mom_growth_pct "
            "FROM monthly "
            "ORDER BY order_month"
        ),
    },
]


def _seed_temp_warehouse(temp_dir: Path) -> Path:
    wh_path = temp_dir / "warehouse.duckdb"
    md_path = temp_dir / "metadata.duckdb"
    init_warehouse(wh_path)
    init_metadata_db(md_path)
    rng = np.random.default_rng(SEED)
    customers = generate_customers(rng)
    products = generate_products(rng)
    orders, order_items, payments = generate_orders_items_payments(rng, customers, products)
    tables = {
        "customers": customers,
        "products": products,
        "orders": orders,
        "order_items": order_items,
        "payments": payments,
    }
    for name, df in tables.items():
        ingest_dataframe(
            df=df,
            table_name=name,
            original_filename=f"{name}.csv",
            source_type="synthetic",
            size_bytes=int(df.memory_usage(deep=True).sum()),
            warehouse_path=wh_path,
            metadata_path=md_path,
        )
    return wh_path


def _run_deterministic_spec(
    spec: dict[str, str],
    warehouse_path: Path,
    metadata_path: Path,
) -> dict[str, object]:
    registry = build_default_registry(
        chart_generator=choose_deterministic_chart,
        warehouse_path=warehouse_path,
        metadata_path=metadata_path,
    )
    context = RunContext(
        run_id=f"showcase-{spec['id']}-{uuid.uuid4().hex[:6]}",
        question=spec["question"],
        max_rows=500,
        max_llm_calls=4,
        max_tool_calls=6,
    )
    started = time.perf_counter()

    schema_out = registry.call(context, "orchestrator", "inspect_schema", {})
    table_count = len(schema_out.output) if isinstance(schema_out.output, list) else 0
    context.set_agent_status(
        "orchestrator",
        "success" if schema_out.ok else "error",
        schema_out.latency_ms,
        f"discovered {table_count} tables",
    )

    sql_query = spec["sql_query"]
    val_out = registry.call(
        context,
        "sql_agent",
        "validate_sql",
        {"sql_query": sql_query, "max_rows": 500, "question": spec["question"]},
    )
    if not val_out.ok:
        raise RuntimeError(
            f"Showcase SQL failed validation for {spec['id']}: {val_out.error_message}"
        )

    exec_out = registry.call(
        context,
        "sql_agent",
        "execute_readonly_sql",
        {
            "sql_query": sql_query,
            "max_rows": 500,
            "question": spec["question"],
            "provider": "showcase",
            "model": "deterministic-replay",
        },
    )
    if not exec_out.ok or not isinstance(exec_out.output, SQLExecutionResult):
        raise RuntimeError(
            f"Showcase SQL failed execution for {spec['id']}: {exec_out.error_message}"
        )

    res = exec_out.output
    context.sql_query = sql_query
    context.normalized_sql = res.normalized_sql
    context.sql_explanation = spec["explanation"]
    context.tables_used = res.tables_used
    context.sql_attempts = 1
    context.columns = res.columns
    context.rows = res.rows
    context.row_count = res.row_count
    context.truncated = res.truncated
    context.set_agent_status(
        "sql_agent",
        "fallback",
        val_out.latency_ms + exec_out.latency_ms,
        f"precomputed verified SQL ({res.row_count} rows)",
    )

    stats_out = registry.call(
        context,
        "analysis_agent",
        "calculate_statistics",
        {"columns": res.columns, "rows": res.rows},
    )
    context.stats = stats_out.output if isinstance(stats_out.output, dict) else {}
    analysis_dict = build_deterministic_analysis(
        question=spec["question"],
        stats=context.stats,
        truncated=res.truncated,
    )
    context.analysis = AnalysisOutput(**analysis_dict, generated_by="deterministic")
    context.set_agent_status(
        "analysis_agent",
        "fallback",
        stats_out.latency_ms,
        "deterministic statistical insights generated",
    )

    chart_out = registry.call(
        context,
        "viz_agent",
        "generate_chart",
        {"question": spec["question"], "columns": res.columns, "rows": res.rows},
    )
    chart_spec = chart_out.output if isinstance(chart_out.output, ChartSpec) else None
    context.chart_spec = chart_spec
    context.set_agent_status(
        "viz_agent",
        "fallback" if chart_spec is not None else "skipped",
        chart_out.latency_ms,
        (
            f"deterministic chart spec: {chart_spec.chart_type}"
            if chart_spec is not None
            else "result shape not chartable"
        ),
    )

    total_latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
    response = AgentRunResponse(
        run_id=context.run_id,
        question=context.question,
        status="completed",
        sql_query=context.sql_query,
        normalized_sql=context.normalized_sql,
        sql_explanation=context.sql_explanation,
        tables_used=context.tables_used,
        sql_attempts=context.sql_attempts,
        columns=context.columns,
        rows=context.rows,
        row_count=context.row_count,
        truncated=context.truncated,
        stats=context.stats,
        analysis=context.analysis,
        chart_spec=context.chart_spec,
        provider="showcase",
        model="deterministic-replay",
        llm_calls=0,
        tool_calls=context.tool_calls_used,
        max_llm_calls=context.max_llm_calls,
        max_tool_calls=context.max_tool_calls,
        total_latency_ms=total_latency_ms,
        fallback_mode="precomputed_showcase",
        agent_statuses=context.agent_statuses,
        tool_traces=context.tool_traces,
    )
    payload = response.model_dump()
    payload["showcase"] = True
    payload["showcase_id"] = spec["id"]
    payload["showcase_label"] = spec["label"]
    return payload


def build_showcase_runs(
    warehouse_path: Path | None = None,
    mode: str = "deterministic",
    delay_seconds: float = 0.0,
) -> list[dict[str, object]]:
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        meta_path = tmp_path / "showcase_meta.duckdb"
        init_metadata_db(meta_path)

        active_wh = warehouse_path
        if active_wh is None or not active_wh.exists():
            default_wh = get_settings().resolved_warehouse_path
            if default_wh.exists() and "orders" in list_warehouse_tables(default_wh):
                active_wh = default_wh
            else:
                active_wh = _seed_temp_warehouse(tmp_path)

        runs: list[dict[str, object]] = []
        for idx, spec in enumerate(SHOWCASE_SPECS):
            if mode == "live":
                if idx > 0 and delay_seconds > 0:
                    time.sleep(delay_seconds)
                orchestrator = AgentOrchestrator(
                    gateway=get_gateway(),
                    warehouse_path=active_wh,
                    metadata_path=meta_path,
                )
                resp = orchestrator.run(
                    question=spec["question"],
                    max_rows=500,
                    use_llm_for_analysis=True,
                    use_llm_for_viz=False,
                    persist=False,
                )
                if resp.status != "completed":
                    raise RuntimeError(
                        f"Live showcase run failed for {spec['id']}: {resp.error_message}"
                    )
                payload = resp.model_dump()
                payload["showcase"] = True
                payload["showcase_id"] = spec["id"]
                payload["showcase_label"] = spec["label"]
                runs.append(payload)
            else:
                runs.append(_run_deterministic_spec(spec, active_wh, meta_path))
        return runs


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["deterministic", "live"], default="deterministic")
    parser.add_argument("--delay", type=float, default=3.0)
    parser.add_argument("--output", type=str, default=str(SHOWCASE_OUTPUT_PATH))
    args = parser.parse_args()

    runs = build_showcase_runs(mode=args.mode, delay_seconds=args.delay)
    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(runs, indent=2) + "\n", encoding="utf-8")

    for rec in runs:
        chart = rec.get("chart_spec") or {}
        chart_type = chart.get("chart_type") if isinstance(chart, dict) else None
        print(
            f"{rec['showcase_id']}: rows={rec['row_count']} chart={chart_type} "
            f"llm={rec['llm_calls']} tools={rec['tool_calls']} "
            f"latency={rec['total_latency_ms']:.1f}ms"
        )
    print(f"Wrote {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())