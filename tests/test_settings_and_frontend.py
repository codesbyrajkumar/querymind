import py_compile
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.app.core.config import PROJECT_ROOT
from backend.app.main import app
from frontend.client import APIClientError, QueryMindClient
from frontend.components import build_chart_figure, rows_to_csv_bytes


def test_settings_api_update_validation_and_reset() -> None:
    with TestClient(app) as client:
        try:
            r_get = client.get("/api/settings")
            assert r_get.status_code == 200
            initial = r_get.json()
            assert "gemini_api_key" not in initial
            assert "groq_api_key" not in initial
            assert "system_info" in initial

            r_put = client.put(
                "/api/settings",
                json={
                    "primary_provider": "manual",
                    "max_query_rows": 250,
                    "max_llm_calls_per_run": 3,
                    "max_tool_calls_per_run": 5,
                    "query_timeout_seconds": 4.0,
                },
            )
            assert r_put.status_code == 200
            updated = r_put.json()
            assert updated["primary_provider"] == "manual"
            assert updated["max_query_rows"] == 250
            assert updated["max_llm_calls_per_run"] == 3
            assert updated["max_tool_calls_per_run"] == 5

            r_bad = client.put(
                "/api/settings",
                json={"max_llm_calls_per_run": 9},
            )
            assert r_bad.status_code == 422
        finally:
            r_reset = client.post("/api/settings/reset")
            assert r_reset.status_code == 200


def test_frontend_api_client_success_and_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/datasets":
            return httpx.Response(200, json=[{"table_name": "orders", "row_count": 10}])
        if request.url.path == "/api/sql/execute":
            return httpx.Response(400, json={"detail": "SQL blocked"})
        return httpx.Response(404, json={"detail": "not found"})

    client = QueryMindClient(
        base_url="http://testserver",
        transport=httpx.MockTransport(handler),
    )
    datasets = client.list_datasets()
    assert len(datasets) == 1
    assert datasets[0]["table_name"] == "orders"

    with pytest.raises(APIClientError) as exc_info:
        client.execute_sql("DROP TABLE orders")
    assert exc_info.value.status_code == 400
    assert "SQL blocked" in str(exc_info.value)


def test_frontend_chart_renderer_and_csv_helper() -> None:
    rows = [
        {"region": "North", "revenue": 100.0},
        {"region": "South", "revenue": 80.0},
    ]
    bar = build_chart_figure(
        {"chart_type": "bar", "title": "Rev", "x_column": "region", "y_column": "revenue"},
        rows,
    )
    assert bar is not None and len(bar.data) == 1

    missing_col = build_chart_figure(
        {"chart_type": "bar", "title": "Bad", "x_column": "nope", "y_column": "revenue"},
        rows,
    )
    assert missing_col is None

    csv_bytes = rows_to_csv_bytes(rows, ["region", "revenue"])
    text = csv_bytes.decode("utf-8")
    assert text.startswith("region,revenue")
    assert "North,100.0" in text


def test_all_streamlit_pages_compile() -> None:
    frontend_dir = PROJECT_ROOT / "frontend"
    files = [
        frontend_dir / "app.py",
        frontend_dir / "client.py",
        frontend_dir / "components.py",
        *sorted((frontend_dir / "pages").glob("*.py")),
    ]
    assert len(files) == 9
    for file_path in files:
        assert Path(file_path).exists()
        py_compile.compile(str(file_path), doraise=True)