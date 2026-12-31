from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "QueryMind"
    app_env: str = "development"
    log_level: str = "INFO"
    api_host: str = "127.0.0.1"
    api_port: int = 8000
    frontend_origin: str = "http://localhost:8501"

    primary_provider: Literal["gemini", "groq", "manual"] = "gemini"
    gemini_api_key: str = ""
    gemini_model: str = ""
    groq_api_key: str = ""
    groq_model: str = ""

    llm_timeout_seconds: float = Field(default=25.0, gt=0, le=120)
    llm_max_retries: int = Field(default=1, ge=0, le=3)
    max_llm_calls_per_run: int = Field(default=4, ge=1, le=4)
    max_tool_calls_per_run: int = Field(default=6, ge=1, le=6)

    max_upload_mb: int = Field(default=25, ge=1, le=100)
    max_query_rows: int = Field(default=500, ge=1, le=5000)
    query_timeout_seconds: float = Field(default=5.0, gt=0, le=30)

    warehouse_db_path: str = "data/warehouse.duckdb"
    metadata_db_path: str = "data/metadata.duckdb"

    @property
    def resolved_warehouse_path(self) -> Path:
        path = Path(self.warehouse_db_path)
        return path if path.is_absolute() else PROJECT_ROOT / path

    @property
    def resolved_metadata_path(self) -> Path:
        path = Path(self.metadata_db_path)
        return path if path.is_absolute() else PROJECT_ROOT / path

    @property
    def allowed_origins(self) -> list[str]:
        origins = {
            self.frontend_origin,
            "http://localhost:8501",
            "http://127.0.0.1:8501",
        }
        return sorted(origins)

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()