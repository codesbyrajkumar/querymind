import os
import platform
import shutil
import sys
import tempfile
import time
import uuid
from pathlib import Path

import duckdb
import numpy as np
import streamlit as st

from backend.app.agents.orchestrator import AgentOrchestrator
from backend.app.db.metadata import get_metadata_counts, init_metadata_db
from backend.app.db.warehouse import init_warehouse, list_warehouse_tables
from backend.app.providers.base import BaseLLMProvider
from backend.app.providers.gateway import AIGateway
from backend.app.providers.gemini import GeminiProvider
from backend.app.providers.groq import GroqProvider
from backend.app.security.file_validator import PayloadTooLargeError
from backend.app.security.sql_validator import SQLValidationError
from backend.app.services.agent_history import get_agent_run_detail, list_agent_runs
from backend.app.services.history import get_query_metrics, list_query_history
from backend.app.services.ingestion import (
    delete_dataset,
    get_dataset_detail,
    get_schema_overview,
    ingest_dataframe,
    ingest_uploaded_file,
    list_datasets,
    preview_dataset,
    register_existing_warehouse_tables,
)
from backend.app.services.sql_executor import (
    QueryExecutionError,
    QueryTimeoutError,
    execute_readonly_sql,
    validate_sql_against_warehouse,
)
from frontend.client import APIClientError
from scripts.generate_dataset import (
    SEED,
    generate_customers,
    generate_orders_items_payments,
    generate_products,
)

DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
DEFAULT_GROQ_MODEL = ""
MAX_UPLOAD_BYTES = 25 * 1024 * 1024
SESSION_BASE_DIR = Path(tempfile.gettempdir()) / "querymind_sessions"
SESSION_TTL_SECONDS = 6 * 3600


def default_session_settings() -> dict[str, object]:
    return {
        "primary_provider": "gemini",
        "gemini_model": DEFAULT_GEMINI_MODEL,
        "groq_model": DEFAULT_GROQ_MODEL,
        "max_query_rows": 500,
        "max_llm_calls_per_run": 4,
        "max_tool_calls_per_run": 6,
        "query_timeout_seconds": 5.0,
    }


def ensure_session_state() -> None:
    if "qm_session_id" not in st.session_state:
        st.session_state["qm_session_id"] = uuid.uuid4().hex
    if "byok_gemini_key" not in st.session_state:
        st.session_state["byok_gemini_key"] = ""
    if "byok_groq_key" not in st.session_state:
        st.session_state["byok_groq_key"] = ""
    if "qm_settings" not in st.session_state:
        st.session_state["qm_settings"] = default_session_settings()


@st.cache_resource
def _build_seed_databases() -> tuple[str, str]:
    seed_dir = Path(tempfile.gettempdir()) / "querymind_seed_v1"
    seed_dir.mkdir(parents=True, exist_ok=True)
    wh_path = seed_dir / "warehouse.duckdb"
    md_path = seed_dir / "metadata.duckdb"
    if wh_path.exists() and md_path.exists():
        return str(wh_path), str(md_path)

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
    return str(wh_path), str(md_path)


def _prune_old_sessions(active_dir: Path) -> None:
    if not SESSION_BASE_DIR.exists():
        return
    cutoff = time.time() - SESSION_TTL_SECONDS
    for entry in SESSION_BASE_DIR.iterdir():
        if entry == active_dir or not entry.is_dir():
            continue
        try:
            if entry.stat().st_mtime < cutoff:
                shutil.rmtree(entry, ignore_errors=True)
        except OSError:
            continue


def _get_session_paths() -> tuple[Path, Path]:
    ensure_session_state()
    session_id = str(st.session_state["qm_session_id"])
    session_dir = SESSION_BASE_DIR / session_id
    wh_path = session_dir / "warehouse.duckdb"
    md_path = session_dir / "metadata.duckdb"
    if not wh_path.exists() or not md_path.exists():
        session_dir.mkdir(parents=True, exist_ok=True)
        _prune_old_sessions(session_dir)
        seed_wh, seed_md = _build_seed_databases()
        shutil.copy2(seed_wh, wh_path)
        shutil.copy2(seed_md, md_path)
    return wh_path, md_path


def _file_size_mb(path: Path) -> float:
    if not path.exists():
        return 0.0
    return round(path.stat().st_size / (1024 * 1024), 2)


class LocalQueryMindClient:
    def __init__(self) -> None:
        ensure_session_state()
        self.warehouse_path, self.metadata_path = _get_session_paths()

    def _settings(self) -> dict[str, object]:
        return dict(st.session_state["qm_settings"])

    def _gemini_key(self) -> str:
        return str(st.session_state.get("byok_gemini_key", "")).strip()

    def _groq_key(self) -> str:
        return str(st.session_state.get("byok_groq_key", "")).strip()

    def _build_gateway(self) -> AIGateway:
        cfg = self._settings()
        primary = str(cfg.get("primary_provider", "gemini"))
        if primary not in {"gemini", "groq", "manual"}:
            primary = "gemini"
        gemini_key = self._gemini_key()
        groq_key = self._groq_key()
        gemini_model = str(cfg.get("gemini_model", DEFAULT_GEMINI_MODEL)).strip()
        groq_model = str(cfg.get("groq_model", DEFAULT_GROQ_MODEL)).strip()

        gateway = st.session_state.get("qm_session_gateway")
        if not isinstance(gateway, AIGateway):
            providers: dict[str, BaseLLMProvider] = {
                "gemini": GeminiProvider(
                    api_key=gemini_key,
                    model=gemini_model,
                    timeout_seconds=25.0,
                    max_retries=1,
                ),
                "groq": GroqProvider(
                    api_key=groq_key,
                    model=groq_model,
                    timeout_seconds=25.0,
                    max_retries=1,
                ),
            }
            gateway = AIGateway(providers=providers, primary_provider=primary)
            st.session_state["qm_session_gateway"] = gateway
            return gateway

        gateway.set_primary_provider(primary)
        for name, key, model in (
            ("gemini", gemini_key, gemini_model),
            ("groq", groq_key, groq_model),
        ):
            provider = gateway._providers.get(name)
            if provider is None:
                continue
            if provider.api_key != key or provider.model != model:
                provider.api_key = key
                gateway.set_provider_model(name, model)
        return gateway

    def _build_orchestrator(self, gateway: AIGateway | None = None) -> AgentOrchestrator:
        cfg = self._settings()
        return AgentOrchestrator(
            gateway=gateway if gateway is not None else self._build_gateway(),
            warehouse_path=self.warehouse_path,
            metadata_path=self.metadata_path,
            max_llm_calls=int(cfg.get("max_llm_calls_per_run", 4)),
            max_tool_calls=int(cfg.get("max_tool_calls_per_run", 6)),
        )

    def health(self) -> dict[str, object]:
        cfg = self._settings()
        tables = list_warehouse_tables(self.warehouse_path)
        counts = get_metadata_counts(self.metadata_path)
        return {
            "status": "ok",
            "app": "QueryMind",
            "env": "streamlit-byok",
            "warehouse_tables": len(tables),
            "metadata_counts": counts,
            "providers": {
                "primary": str(cfg.get("primary_provider", "gemini")),
                "gemini_configured": bool(self._gemini_key()),
                "gemini_model_set": bool(str(cfg.get("gemini_model", "")).strip()),
                "groq_configured": bool(self._groq_key()),
                "groq_model_set": bool(str(cfg.get("groq_model", "")).strip()),
            },
            "limits": {
                "max_llm_calls_per_run": int(cfg.get("max_llm_calls_per_run", 4)),
                "max_tool_calls_per_run": int(cfg.get("max_tool_calls_per_run", 6)),
                "max_query_rows": int(cfg.get("max_query_rows", 500)),
                "max_upload_mb": MAX_UPLOAD_BYTES // (1024 * 1024),
            },
        }

    def list_datasets(self) -> list[dict[str, object]]:
        return list_datasets(metadata_path=self.metadata_path)

    def get_schema(self) -> dict[str, object]:
        return {"tables": get_schema_overview(warehouse_path=self.warehouse_path)}

    def get_dataset(self, table_name: str) -> dict[str, object]:
        try:
            return get_dataset_detail(table_name, metadata_path=self.metadata_path)
        except ValueError as exc:
            raise APIClientError(str(exc), status_code=400) from exc
        except KeyError as exc:
            raise APIClientError(f"Dataset '{table_name}' not found", status_code=404) from exc

    def preview_dataset(self, table_name: str, limit: int = 25) -> dict[str, object]:
        try:
            return preview_dataset(table_name, limit=limit, warehouse_path=self.warehouse_path)
        except ValueError as exc:
            raise APIClientError(str(exc), status_code=400) from exc
        except KeyError as exc:
            raise APIClientError(f"Dataset '{table_name}' not found", status_code=404) from exc

    def upload_dataset(
        self,
        filename: str,
        content: bytes,
        content_type: str = "application/octet-stream",
        table_name: str | None = None,
        sheet_name: str | None = None,
    ) -> dict[str, object]:
        try:
            dataset = ingest_uploaded_file(
                filename=filename,
                content=content,
                table_name_override=table_name,
                sheet_name=sheet_name,
                warehouse_path=self.warehouse_path,
                metadata_path=self.metadata_path,
            )
        except PayloadTooLargeError as exc:
            raise APIClientError(str(exc), status_code=413) from exc
        except ValueError as exc:
            raise APIClientError(str(exc), status_code=400) from exc
        return {
            "dataset": dataset,
            "message": f"Ingested table '{dataset['table_name']}' ({dataset['row_count']} rows)",
        }

    def delete_dataset(self, table_name: str) -> dict[str, object]:
        try:
            deleted = delete_dataset(
                table_name,
                warehouse_path=self.warehouse_path,
                metadata_path=self.metadata_path,
            )
        except ValueError as exc:
            raise APIClientError(str(exc), status_code=400) from exc
        if not deleted:
            raise APIClientError(f"Dataset '{table_name}' not found", status_code=404)
        clean = table_name.strip().lower()
        return {"table_name": clean, "deleted": True, "message": f"Deleted dataset '{clean}'"}

    def sync_datasets(self) -> dict[str, object]:
        registered = register_existing_warehouse_tables(
            warehouse_path=self.warehouse_path,
            metadata_path=self.metadata_path,
        )
        total = len(list_datasets(metadata_path=self.metadata_path))
        return {"registered_tables": registered, "total_tables": total}

    def get_providers(self) -> dict[str, object]:
        return self._build_gateway().get_status()

    def validate_sql(
        self,
        sql_query: str,
        max_rows: int | None = None,
    ) -> dict[str, object]:
        cfg = self._settings()
        limit = max_rows if max_rows is not None else int(cfg.get("max_query_rows", 500))
        try:
            validated = validate_sql_against_warehouse(
                raw_sql=sql_query,
                max_rows=limit,
                warehouse_path=self.warehouse_path,
            )
        except SQLValidationError as exc:
            return {"valid": False, "error_message": str(exc), "rule": exc.rule}
        return {
            "valid": True,
            "normalized_sql": validated.normalized_sql,
            "tables_used": validated.tables_used,
            "applied_limit": validated.applied_limit,
            "was_limit_capped": validated.was_limit_capped,
        }

    def execute_sql(
        self,
        sql_query: str,
        max_rows: int | None = None,
    ) -> dict[str, object]:
        cfg = self._settings()
        limit = max_rows if max_rows is not None else int(cfg.get("max_query_rows", 500))
        timeout = float(cfg.get("query_timeout_seconds", 5.0))
        try:
            result = execute_readonly_sql(
                raw_sql=sql_query,
                source="manual",
                max_rows=limit,
                timeout_seconds=timeout,
                warehouse_path=self.warehouse_path,
                metadata_path=self.metadata_path,
            )
        except SQLValidationError as exc:
            raise APIClientError(f"SQL blocked ({exc.rule}): {exc}", status_code=400) from exc
        except QueryTimeoutError as exc:
            raise APIClientError(str(exc), status_code=408) from exc
        except QueryExecutionError as exc:
            raise APIClientError(f"Query execution failed: {exc}", status_code=400) from exc
        return {
            "query_id": result.query_id,
            "normalized_sql": result.normalized_sql,
            "tables_used": result.tables_used,
            "columns": result.columns,
            "rows": result.rows,
            "row_count": result.row_count,
            "truncated": result.truncated,
            "latency_ms": result.latency_ms,
            "applied_limit": result.applied_limit,
        }

    def get_query_history(
        self,
        limit: int = 50,
        status: str | None = None,
    ) -> dict[str, object]:
        status_val = status if status and status != "all" else None
        return {
            "metrics": get_query_metrics(metadata_path=self.metadata_path),
            "items": list_query_history(
                limit=limit,
                status_filter=status_val,
                metadata_path=self.metadata_path,
            ),
        }

    def ask_agent(
        self,
        question: str,
        max_rows: int | None = None,
        provider: str | None = None,
        use_llm_for_analysis: bool = True,
        use_llm_for_viz: bool = False,
    ) -> dict[str, object]:
        if not get_schema_overview(warehouse_path=self.warehouse_path):
            raise APIClientError("No datasets are loaded in this session", status_code=400)
        cfg = self._settings()
        limit = max_rows if max_rows is not None else int(cfg.get("max_query_rows", 500))
        override = provider if provider and provider != "auto" else None
        orchestrator = self._build_orchestrator()
        response = orchestrator.run(
            question=question,
            max_rows=limit,
            provider_override=override,
            use_llm_for_analysis=use_llm_for_analysis,
            use_llm_for_viz=use_llm_for_viz,
        )
        return response.model_dump()

    def list_agent_runs(
        self,
        limit: int = 50,
        status: str | None = None,
    ) -> dict[str, object]:
        status_val = status if status and status != "all" else None
        return {
            "items": list_agent_runs(
                limit=limit,
                status_filter=status_val,
                metadata_path=self.metadata_path,
            )
        }

    def get_agent_run(self, run_id: str) -> dict[str, object]:
        try:
            return get_agent_run_detail(run_id, metadata_path=self.metadata_path)
        except KeyError as exc:
            raise APIClientError(f"Agent run '{run_id}' not found", status_code=404) from exc

    def list_tools(self) -> list[dict[str, object]]:
        return self._build_orchestrator().registry.list_tools()

    def get_settings(self) -> dict[str, object]:
        cfg = self._settings()
        disk = shutil.disk_usage(self.warehouse_path.parent)
        return {
            "primary_provider": str(cfg.get("primary_provider", "gemini")),
            "gemini_model": str(cfg.get("gemini_model", DEFAULT_GEMINI_MODEL)),
            "groq_model": str(cfg.get("groq_model", DEFAULT_GROQ_MODEL)),
            "gemini_key_configured": bool(self._gemini_key()),
            "groq_key_configured": bool(self._groq_key()),
            "max_query_rows": int(cfg.get("max_query_rows", 500)),
            "max_llm_calls_per_run": int(cfg.get("max_llm_calls_per_run", 4)),
            "max_tool_calls_per_run": int(cfg.get("max_tool_calls_per_run", 6)),
            "query_timeout_seconds": float(cfg.get("query_timeout_seconds", 5.0)),
            "gateway_status": self._build_gateway().get_status(),
            "system_info": {
                "app_env": "streamlit-byok",
                "python_version": sys.version.split()[0],
                "platform": platform.platform(),
                "cpu_count": os.cpu_count() or 1,
                "duckdb_version": duckdb.__version__,
                "disk_total_gb": round(disk.total / (1024**3), 2),
                "disk_free_gb": round(disk.free / (1024**3), 2),
                "warehouse_size_mb": _file_size_mb(self.warehouse_path),
                "metadata_size_mb": _file_size_mb(self.metadata_path),
                "max_upload_mb": MAX_UPLOAD_BYTES // (1024 * 1024),
            },
        }

    def update_settings(self, payload: dict[str, object]) -> dict[str, object]:
        cfg = self._settings()
        for key in (
            "primary_provider",
            "gemini_model",
            "groq_model",
            "max_query_rows",
            "max_llm_calls_per_run",
            "max_tool_calls_per_run",
            "query_timeout_seconds",
        ):
            if key in payload and payload[key] is not None:
                val = payload[key]
                cfg[key] = val.strip() if isinstance(val, str) else val
        st.session_state["qm_settings"] = cfg
        return self.get_settings()

    def reset_settings(self) -> dict[str, object]:
        st.session_state["qm_settings"] = default_session_settings()
        return self.get_settings()