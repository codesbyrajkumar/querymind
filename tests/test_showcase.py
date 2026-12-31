import json
from pathlib import Path

import numpy as np

from backend.app.db.metadata import init_metadata_db
from backend.app.db.warehouse import init_warehouse
from backend.app.services.ingestion import ingest_dataframe
from frontend.showcase import load_showcase_runs
from scripts.build_showcase_runs import build_showcase_runs
from scripts.generate_dataset import (
    SEED,
    generate_customers,
    generate_orders_items_payments,
    generate_products,
)


def _create_orders_warehouse(tmp_path: Path) -> Path:
    wh_path = tmp_path / "warehouse.duckdb"
    md_path = tmp_path / "metadata.duckdb"
    init_warehouse(wh_path)
    init_metadata_db(md_path)
    rng = np.random.default_rng(SEED)
    customers = generate_customers(rng)
    products = generate_products(rng)
    orders, _, _ = generate_orders_items_payments(rng, customers, products)
    ingest_dataframe(
        df=orders,
        table_name="orders",
        original_filename="orders.csv",
        source_type="synthetic",
        size_bytes=1024,
        warehouse_path=wh_path,
        metadata_path=md_path,
    )
    return wh_path


def test_build_showcase_runs_deterministic_outputs(tmp_path: Path) -> None:
    wh_path = _create_orders_warehouse(tmp_path)
    runs = build_showcase_runs(warehouse_path=wh_path, mode="deterministic")
    assert len(runs) == 3

    by_id = {str(item["showcase_id"]): item for item in runs}
    assert set(by_id.keys()) == {
        "discount_margin_anomaly",
        "regional_sales_profit",
        "monthly_profit_growth",
    }

    for rec in runs:
        assert rec["status"] == "completed"
        assert rec["showcase"] is True
        assert rec["llm_calls"] == 0
        assert rec["tool_calls"] == 5
        assert len(rec["tool_traces"]) == 5
        assert rec["analysis"] is not None
        assert rec["chart_spec"] is not None

    anomaly = by_id["discount_margin_anomaly"]
    assert anomaly["row_count"] == 120
    assert anomaly["chart_spec"]["chart_type"] == "line"
    assert anomaly["chart_spec"]["color_column"] == "region"
    assert anomaly["stats"]["numeric_summary"][0]["outlier_count"] >= 1
    east_july = [
        row
        for row in anomaly["rows"]
        if row["order_month"] == "2025-07" and row["region"] == "East"
    ]
    assert len(east_july) == 1
    assert float(east_july[0]["discount_pct"]) > 25.0

    regional = by_id["regional_sales_profit"]
    assert regional["row_count"] == 5
    assert regional["chart_spec"]["chart_type"] == "bar"

    growth = by_id["monthly_profit_growth"]
    assert growth["row_count"] == 24
    assert growth["chart_spec"]["chart_type"] == "line"


def test_load_showcase_runs_reads_json_and_handles_missing(tmp_path: Path) -> None:
    missing = tmp_path / "missing.json"
    assert load_showcase_runs(path=missing, allow_live_build=False) == []

    sample = [{"showcase_id": "demo", "question": "Test", "status": "completed"}]
    json_path = tmp_path / "showcase.json"
    json_path.write_text(json.dumps(sample), encoding="utf-8")
    loaded = load_showcase_runs(path=json_path, allow_live_build=False)
    assert len(loaded) == 1
    assert loaded[0]["showcase_id"] == "demo"