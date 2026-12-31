from dataclasses import dataclass
from threading import Lock
from typing import Literal

from backend.app.core.config import get_settings

ProviderMode = Literal["gemini", "groq", "manual"]


@dataclass(frozen=True)
class RuntimeSettings:
    primary_provider: ProviderMode
    gemini_model: str
    groq_model: str
    max_query_rows: int
    max_llm_calls_per_run: int
    max_tool_calls_per_run: int
    query_timeout_seconds: float


_runtime_lock = Lock()
_runtime_state: RuntimeSettings | None = None


def _default_runtime_settings() -> RuntimeSettings:
    settings = get_settings()
    return RuntimeSettings(
        primary_provider=settings.primary_provider,
        gemini_model=settings.gemini_model,
        groq_model=settings.groq_model,
        max_query_rows=settings.max_query_rows,
        max_llm_calls_per_run=settings.max_llm_calls_per_run,
        max_tool_calls_per_run=settings.max_tool_calls_per_run,
        query_timeout_seconds=settings.query_timeout_seconds,
    )


def get_runtime_settings() -> RuntimeSettings:
    global _runtime_state
    with _runtime_lock:
        if _runtime_state is None:
            _runtime_state = _default_runtime_settings()
        return _runtime_state


def update_runtime_settings(
    primary_provider: ProviderMode | None = None,
    gemini_model: str | None = None,
    groq_model: str | None = None,
    max_query_rows: int | None = None,
    max_llm_calls_per_run: int | None = None,
    max_tool_calls_per_run: int | None = None,
    query_timeout_seconds: float | None = None,
) -> RuntimeSettings:
    global _runtime_state
    with _runtime_lock:
        current = _runtime_state if _runtime_state is not None else _default_runtime_settings()
        _runtime_state = RuntimeSettings(
            primary_provider=(
                primary_provider if primary_provider is not None else current.primary_provider
            ),
            gemini_model=gemini_model.strip() if gemini_model is not None else current.gemini_model,
            groq_model=groq_model.strip() if groq_model is not None else current.groq_model,
            max_query_rows=max_query_rows if max_query_rows is not None else current.max_query_rows,
            max_llm_calls_per_run=(
                max_llm_calls_per_run
                if max_llm_calls_per_run is not None
                else current.max_llm_calls_per_run
            ),
            max_tool_calls_per_run=(
                max_tool_calls_per_run
                if max_tool_calls_per_run is not None
                else current.max_tool_calls_per_run
            ),
            query_timeout_seconds=(
                query_timeout_seconds
                if query_timeout_seconds is not None
                else current.query_timeout_seconds
            ),
        )
        return _runtime_state


def reset_runtime_settings() -> RuntimeSettings:
    global _runtime_state
    with _runtime_lock:
        _runtime_state = _default_runtime_settings()
        return _runtime_state