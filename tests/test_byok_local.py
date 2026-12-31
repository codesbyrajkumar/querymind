import json
import py_compile
from pathlib import Path

import pandas as pd
import pytest

from backend.app.core.config import PROJECT_ROOT
from backend.app.db.metadata import init_metadata_db
from backend.app.db.warehouse import init_warehouse
from backend.app.services.ingestion import ingest_dataframe
from frontend import local_client
from frontend.client import APIClientError


def _make_seed(seed_dir: Path) -> tuple[str, str]:
    seed_dir.mkdir(parents=True, exist_ok=True)
    wh_path = seed_dir / "warehouse.duckdb"
    md_path = seed_dir / "metadata.duckdb"
    init_warehouse(wh_path)
    init_metadata_db(md_path)
    df = pd.DataFrame({"region": ["North", "South"], "revenue": [100.0, 200.0]})
    ingest_dataframe(
        df=df,
        table_name="orders",
        original_filename="orders.csv",
        source_type="synthetic",
        size_bytes=64,
        warehouse_path=wh_path,
        metadata_path=md_path,
    )
    return str(wh_path), str(md_path)


def test_byok_session_isolation_and_sql_security(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seed_paths = _make_seed(tmp_path / "seed")
    monkeypatch.setattr(local_client, "SESSION_BASE_DIR", tmp_path / "sessions")
    monkeypatch.setattr(local_client, "_build_seed_databases", lambda: seed_paths)

    state_a: dict[str, object] = {}
    monkeypatch.setattr(local_client.st, "session_state", state_a)
    client_a = local_client.LocalQueryMindClient()
    client_a.upload_dataset(
        filename="extra_a.csv",
        content=b"region,val\nEast,50\n",
        table_name="extra_a",
    )
    tables_a = {item["table_name"] for item in client_a.list_datasets()}
    assert tables_a == {"orders", "extra_a"}

    with pytest.raises(APIClientError, match="SQL blocked"):
        client_a.execute_sql("DROP TABLE orders")

    res = client_a.execute_sql("SELECT region, revenue FROM orders ORDER BY revenue DESC")
    assert res["row_count"] == 2
    assert res["rows"][0]["region"] == "South"

    state_b: dict[str, object] = {}
    monkeypatch.setattr(local_client.st, "session_state", state_b)
    client_b = local_client.LocalQueryMindClient()
    tables_b = {item["table_name"] for item in client_b.list_datasets()}
    assert tables_b == {"orders"}


def test_byok_keys_stay_session_scoped_and_never_leak(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seed_paths = _make_seed(tmp_path / "seed")
    monkeypatch.setattr(local_client, "SESSION_BASE_DIR", tmp_path / "sessions")
    monkeypatch.setattr(local_client, "_build_seed_databases", lambda: seed_paths)

    state: dict[str, object] = {}
    monkeypatch.setattr(local_client.st, "session_state", state)
    client = local_client.LocalQueryMindClient()

    assert client.health()["providers"]["gemini_configured"] is False
    state["byok_gemini_key"] = "SECRET_BYOK_TEST_KEY_999"

    health = client.health()
    settings = client.get_settings()
    providers = client.get_providers()
    assert health["providers"]["gemini_configured"] is True
    assert providers["providers"]["gemini"]["configured"] is True
    assert "SECRET_BYOK_TEST_KEY_999" not in json.dumps(health)
    assert "SECRET_BYOK_TEST_KEY_999" not in json.dumps(settings)
    assert "SECRET_BYOK_TEST_KEY_999" not in json.dumps(providers)

    state["byok_gemini_key"] = ""
    cleared = client.get_providers()
    assert cleared["providers"]["gemini"]["configured"] is False
    assert cleared["providers"]["gemini"]["last_status"] == "unconfigured"


def test_streamlit_entrypoint_compiles() -> None:
    entry = PROJECT_ROOT / "streamlit_app.py"
    assert entry.exists()
    py_compile.compile(str(entry), doraise=True)