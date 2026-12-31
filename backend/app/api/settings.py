import os
import platform
import shutil
import sys
from pathlib import Path
from typing import Literal

import duckdb
from fastapi import APIRouter
from pydantic import BaseModel, Field

from backend.app.core.config import PROJECT_ROOT, get_settings
from backend.app.core.runtime import (
    get_runtime_settings,
    reset_runtime_settings,
    update_runtime_settings,
)
from backend.app.providers.gateway import get_gateway

router = APIRouter(prefix="/api/settings", tags=["settings"])


class SettingsUpdateRequest(BaseModel):
    primary_provider: Literal["gemini", "groq", "manual"] | None = None
    gemini_model: str | None = Field(default=None, max_length=120)
    groq_model: str | None = Field(default=None, max_length=120)
    max_query_rows: int | None = Field(default=None, ge=1, le=5000)
    max_llm_calls_per_run: int | None = Field(default=None, ge=1, le=4)
    max_tool_calls_per_run: int | None = Field(default=None, ge=1, le=6)
    query_timeout_seconds: float | None = Field(default=None, ge=1.0, le=30.0)


def _file_size_mb(path: Path) -> float:
    if not path.exists():
        return 0.0
    return round(path.stat().st_size / (1024 * 1024), 2)


def _build_system_info() -> dict[str, object]:
    settings = get_settings()
    disk = shutil.disk_usage(PROJECT_ROOT)
    return {
        "app_env": settings.app_env,
        "python_version": sys.version.split()[0],
        "platform": platform.platform(),
        "cpu_count": os.cpu_count() or 1,
        "duckdb_version": duckdb.__version__,
        "disk_total_gb": round(disk.total / (1024**3), 2),
        "disk_free_gb": round(disk.free / (1024**3), 2),
        "warehouse_size_mb": _file_size_mb(settings.resolved_warehouse_path),
        "metadata_size_mb": _file_size_mb(settings.resolved_metadata_path),
        "max_upload_mb": settings.max_upload_mb,
    }


def _build_settings_payload() -> dict[str, object]:
    settings = get_settings()
    runtime = get_runtime_settings()
    gateway_status = get_gateway().get_status()
    return {
        "primary_provider": runtime.primary_provider,
        "gemini_model": runtime.gemini_model,
        "groq_model": runtime.groq_model,
        "gemini_key_configured": bool(settings.gemini_api_key),
        "groq_key_configured": bool(settings.groq_api_key),
        "max_query_rows": runtime.max_query_rows,
        "max_llm_calls_per_run": runtime.max_llm_calls_per_run,
        "max_tool_calls_per_run": runtime.max_tool_calls_per_run,
        "query_timeout_seconds": runtime.query_timeout_seconds,
        "gateway_status": gateway_status,
        "system_info": _build_system_info(),
    }


@router.get("")
def api_get_settings() -> dict[str, object]:
    return _build_settings_payload()


@router.put("")
def api_update_settings(payload: SettingsUpdateRequest) -> dict[str, object]:
    updated = update_runtime_settings(
        primary_provider=payload.primary_provider,
        gemini_model=payload.gemini_model,
        groq_model=payload.groq_model,
        max_query_rows=payload.max_query_rows,
        max_llm_calls_per_run=payload.max_llm_calls_per_run,
        max_tool_calls_per_run=payload.max_tool_calls_per_run,
        query_timeout_seconds=payload.query_timeout_seconds,
    )
    gateway = get_gateway()
    gateway.set_primary_provider(updated.primary_provider)
    if payload.gemini_model is not None:
        gateway.set_provider_model("gemini", updated.gemini_model)
    if payload.groq_model is not None:
        gateway.set_provider_model("groq", updated.groq_model)
    return _build_settings_payload()


@router.post("/reset")
def api_reset_settings() -> dict[str, object]:
    defaults = reset_runtime_settings()
    gateway = get_gateway()
    gateway.set_primary_provider(defaults.primary_provider)
    gateway.set_provider_model("gemini", defaults.gemini_model)
    gateway.set_provider_model("groq", defaults.groq_model)
    return _build_settings_payload()