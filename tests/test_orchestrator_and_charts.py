import json
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from backend.app.agents.orchestrator import AgentOrchestrator
from backend.app.agents.viz_agent import (
    build_plotly_figure,
    choose_deterministic_chart,
    validate_llm_chart_candidate,
)
from backend.app.main import app
from backend.app.providers.gateway import AIGateway
from backend.app.providers.gemini import GeminiProvider
from backend.app.schemas.agent import RunContext
from backend.app.schemas.chart import LLMChartCandidate
from backend.app.services.agent_history import get_agent_run_detail, list_agent_runs
from backend.app.services.stats import compute_result_statistics
from backend.app.tools.registry import build_default_registry


def _make_gateway(responses: list[tuple[int, dict[str, object]]]) -> AIGateway:
    cursor = {"idx": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        idx = min(cursor["idx"], len(responses) - 1)
        cursor["idx"] += 1
        code, body = responses[idx]
        if code >= 400:
            return httpx.Response(code, text="provider error")
        return httpx.Response(
            code,
            json={"candidates": [{"content": {"parts": [{"text": json.dumps(body)}]}}]},
        )

    gemini = GeminiProvider(
        api_key="mock-gemini-key",
        model="mock-gemini-model",
        max_retries=0,
        transport=httpx.MockTransport(handler),
    )
    return AIGateway({"gemini": gemini}, primary_provider="gemini")


def test_tool_registry_lists_six_tools_and_enforces_budget(
    isolated_dbs: tuple[Path, Path],
) -> None:
    warehouse_path, metadata_path = isolated_dbs
    registry = build_default_registry(
        chart_generator=choose_deterministic_chart,
        warehouse_path=warehouse_path,
        metadata_path=metadata_path,
    )
    names = {item["name"] for item in registry.list_tools()}
    assert names == {
        "inspect_schema",
        "profile_dataset",
        "validate_sql",
        "execute_readonly_sql",
        "calculate_statistics",
        "generate_chart",
    }

    context = RunContext(run_id="r-budget", question="test", max_tool_calls=1)
    first = registry.call(context, "test", "profile_dataset", {"table_name": "customers"})
    assert first.ok is True
    assert context.tool_calls_used == 1

    second = registry.call(context, "test", "inspect_schema", {})
    assert second.ok is False
    assert second.error_type == "ToolBudgetExceeded"
    assert second.trace.status == "blocked"

    unknown = registry.call(context, "test", "shell_exec", {"cmd": "ls"})
    assert unknown.ok is False
    assert unknown.error_type == "UnknownTool"


def test_statistics_detects_outlier_trend_and_concentration() -> None:
    rows = [
        {"order_month": "2025-01", "profit": 100.0},
        {"order_month": "2025-02", "profit": 110.0},
        {"order_month": "2025-03", "profit": 105.0},
        {"order_month": "2025-04", "profit": 112.0},
        {"order_month": "2025-05", "profit": 108.0},
        {"order_month": "2025-06", "profit": 260.0},
    ]
    stats = compute_result_statistics(["order_month", "profit"], rows)
    assert stats["row_count"] == 6
    assert stats["numeric_summary"][0]["outlier_count"] == 1
    assert stats["trend"]["direction"] == "upward"

    cat_rows = [
        {"region": "North", "revenue": 700.0},
        {"region": "South", "revenue": 200.0},
        {"region": "East", "revenue": 100.0},
    ]
    cat_stats = compute_result_statistics(["region", "revenue"], cat_rows)
    assert cat_stats["concentration"]["top_label"] == "North"
    assert cat_stats["concentration"]["top_share_pct"] == 70.0


def test_deterministic_charts_and_plotly_figures() -> None:
    bar_spec = choose_deterministic_chart(
        "Compare sales across regions",
        ["region", "revenue"],
        [{"region": "North", "revenue": 100.0}, {"region": "East", "revenue": 50.0}],
    )
    assert bar_spec is not None and bar_spec.chart_type == "bar"
    assert len(build_plotly_figure(bar_spec, [{"region": "North", "revenue": 100.0}]).data) == 1

    line_spec = choose_deterministic_chart(
        "Monthly revenue trend",
        ["order_month", "revenue"],
        [
            {"order_month": "2025-01", "revenue": 100.0},
            {"order_month": "2025-02", "revenue": 120.0},
        ],
    )
    assert line_spec is not None and line_spec.chart_type == "line"
    assert len(build_plotly_figure(line_spec, [{"order_month": "2025-01", "revenue": 100.0}]).data)

    pie_spec = choose_deterministic_chart(
        "Show revenue share by region",
        ["region", "revenue"],
        [{"region": "North", "revenue": 70.0}, {"region": "South", "revenue": 30.0}],
    )
    assert pie_spec is not None and pie_spec.chart_type == "pie"
    assert len(build_plotly_figure(pie_spec, [{"region": "North", "revenue": 70.0}]).data) == 1

    scatter_spec = choose_deterministic_chart(
        "Scatter relationship of revenue vs profit",
        ["revenue", "profit"],
        [
            {"revenue": 10.0, "profit": 2.0},
            {"revenue": 20.0, "profit": 5.0},
            {"revenue": 30.0, "profit": 9.0},
        ],
    )
    assert scatter_spec is not None and scatter_spec.chart_type == "scatter"
    assert len(build_plotly_figure(scatter_spec, [{"revenue": 10.0, "profit": 2.0}]).data) == 1

    hist_spec = choose_deterministic_chart(
        "Show distribution of profit",
        ["profit"],
        [{"profit": 10.0}, {"profit": 15.0}, {"profit": 20.0}, {"profit": 25.0}],
    )
    assert hist_spec is not None and hist_spec.chart_type == "histogram"
    assert len(build_plotly_figure(hist_spec, [{"profit": 10.0}, {"profit": 20.0}]).data) == 1

    invalid_llm = LLMChartCandidate(
        chart_type="bar",
        title="Bad",
        x_column="hallucinated_col",
        y_column="revenue",
    )
    assert validate_llm_chart_candidate(
        invalid_llm,
        ["region", "revenue"],
        [{"region": "North", "revenue": 100.0}],
    ) is None


def test_orchestrator_happy_path_and_trace_persistence(
    isolated_dbs: tuple[Path, Path],
) -> None:
    warehouse_path, metadata_path = isolated_dbs
    gateway = _make_gateway(
        [
            (
                200,
                {
                    "sql_query": (
                        "SELECT region, SUM(profit) AS total_profit FROM orders "
                        "WHERE status IN ('Completed', 'Pending') "
                        "GROUP BY region ORDER BY total_profit DESC"
                    ),
                    "explanation": "Aggregates profit by region.",
                    "tables_used": ["orders"],
                    "confidence": 0.95,
                },
            ),
            (
                200,
                {
                    "summary": "North leads profit at 1,020.00 compared to East at 180.00.",
                    "insights": ["North accounts for 85.00% of returned profit."],
                    "anomalies": [],
                    "recommendations": ["Review East segment mix."],
                    "caveats": ["Based on 4-row sample fixture."],
                },
            ),
        ]
    )
    orchestrator = AgentOrchestrator(
        gateway=gateway,
        warehouse_path=warehouse_path,
        metadata_path=metadata_path,
    )
    resp = orchestrator.run(question="Compare profit across regions")
    assert resp.status == "completed"
    assert resp.llm_calls == 2
    assert resp.tool_calls == 5
    assert resp.row_count == 2
    assert resp.rows[0]["region"] == "North"
    assert resp.analysis is not None and resp.analysis.generated_by == "llm"
    assert resp.chart_spec is not None and resp.chart_spec.chart_type == "bar"

    runs = list_agent_runs(limit=10, metadata_path=metadata_path)
    assert len(runs) == 1
    detail = get_agent_run_detail(resp.run_id, metadata_path=metadata_path)
    assert len(detail["tool_traces"]) == 5


def test_orchestrator_sql_validation_repair_stays_within_budget(
    isolated_dbs: tuple[Path, Path],
) -> None:
    warehouse_path, metadata_path = isolated_dbs
    gateway = _make_gateway(
        [
            (
                200,
                {
                    "sql_query": "SELECT * FROM non_existent_table",
                    "explanation": "bad first try",
                    "tables_used": ["non_existent_table"],
                    "confidence": 0.4,
                },
            ),
            (
                200,
                {
                    "sql_query": (
                        "SELECT region, SUM(net_amount) AS rev FROM orders GROUP BY region"
                    ),
                    "explanation": "repaired",
                    "tables_used": ["orders"],
                    "confidence": 0.9,
                },
            ),
            (500, {}),
        ]
    )
    orchestrator = AgentOrchestrator(
        gateway=gateway,
        warehouse_path=warehouse_path,
        metadata_path=metadata_path,
    )
    resp = orchestrator.run(question="Total revenue by region")
    assert resp.status == "completed"
    assert resp.sql_attempts == 2
    assert resp.llm_calls == 3
    assert resp.tool_calls == 6
    assert resp.analysis is not None and resp.analysis.generated_by == "deterministic"


def test_orchestrator_sql_execution_repair_stays_within_budget(
    isolated_dbs: tuple[Path, Path],
) -> None:
    warehouse_path, metadata_path = isolated_dbs
    gateway = _make_gateway(
        [
            (
                200,
                {
                    "sql_query": "SELECT SUM(region) AS broken FROM orders",
                    "explanation": "type error in runtime",
                    "tables_used": ["orders"],
                    "confidence": 0.5,
                },
            ),
            (
                200,
                {
                    "sql_query": "SELECT region, COUNT(*) AS cnt FROM orders GROUP BY region",
                    "explanation": "repaired runtime error",
                    "tables_used": ["orders"],
                    "confidence": 0.9,
                },
            ),
        ]
    )
    orchestrator = AgentOrchestrator(
        gateway=gateway,
        warehouse_path=warehouse_path,
        metadata_path=metadata_path,
    )
    resp = orchestrator.run(
        question="Order count by region",
        use_llm_for_analysis=False,
    )
    assert resp.status == "completed"
    assert resp.sql_attempts == 2
    assert resp.llm_calls == 2
    assert resp.tool_calls == 6
    assert resp.row_count == 3


def test_orchestrator_manual_mode_returns_error_and_persists_trace(
    isolated_dbs: tuple[Path, Path],
) -> None:
    warehouse_path, metadata_path = isolated_dbs
    gateway = _make_gateway([])
    orchestrator = AgentOrchestrator(
        gateway=gateway,
        warehouse_path=warehouse_path,
        metadata_path=metadata_path,
    )
    resp = orchestrator.run(question="Revenue by region", provider_override="manual")
    assert resp.status == "error"
    assert resp.fallback_mode == "manual_sql"
    assert resp.llm_calls == 0
    assert resp.tool_calls == 1
    assert len(list_agent_runs(limit=5, metadata_path=metadata_path)) == 1


def test_agent_api_endpoints() -> None:
    with TestClient(app) as client:
        r_tools = client.get("/api/agent/tools")
        assert r_tools.status_code == 200
        assert len(r_tools.json()["tools"]) == 6

        r_runs = client.get("/api/agent/runs?limit=5")
        assert r_runs.status_code == 200
        assert "items" in r_runs.json()

        r_missing = client.get("/api/agent/runs/non-existent-id")
        assert r_missing.status_code == 404