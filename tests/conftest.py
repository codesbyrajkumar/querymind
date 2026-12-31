from pathlib import Path

import pandas as pd
import pytest

from backend.app.db.metadata import init_metadata_db
from backend.app.db.warehouse import init_warehouse
from backend.app.services.ingestion import ingest_dataframe


@pytest.fixture()
def isolated_dbs(tmp_path: Path) -> tuple[Path, Path]:
    warehouse_path = tmp_path / "warehouse.duckdb"
    metadata_path = tmp_path / "metadata.duckdb"
    init_warehouse(warehouse_path)
    init_metadata_db(metadata_path)

    customers = pd.DataFrame(
        {
            "customer_id": ["CUST-0001", "CUST-0002", "CUST-0003"],
            "customer_name": ["Apex Alpha", "Nova Beta", "Orbit Gamma"],
            "segment": ["Enterprise", "SMB", "Mid-Market"],
            "region": ["North", "East", "West"],
            "credit_limit": [100000.0, 20000.0, 50000.0],
        }
    )
    orders = pd.DataFrame(
        {
            "order_id": ["ORD-00001", "ORD-00002", "ORD-00003", "ORD-00004"],
            "customer_id": ["CUST-0001", "CUST-0002", "CUST-0001", "CUST-0003"],
            "order_month": ["2025-01", "2025-01", "2025-02", "2025-02"],
            "region": ["North", "East", "North", "West"],
            "status": ["Completed", "Completed", "Pending", "Cancelled"],
            "net_amount": [1000.0, 600.0, 1500.0, 400.0],
            "profit": [400.0, 180.0, 620.0, 0.0],
        }
    )
    ingest_dataframe(
        customers,
        "customers",
        "customers.csv",
        "synthetic",
        120,
        warehouse_path,
        metadata_path,
    )
    ingest_dataframe(
        orders,
        "orders",
        "orders.csv",
        "synthetic",
        160,
        warehouse_path,
        metadata_path,
    )
    return warehouse_path, metadata_path