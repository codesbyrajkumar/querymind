from fastapi import APIRouter

from backend.app.core.config import get_settings
from backend.app.db.metadata import get_metadata_counts
from backend.app.db.warehouse import list_warehouse_tables

router = APIRouter(prefix="/api", tags=["health"])


@router.get("/health")
def health_check() -> dict[str, object]:
    settings = get_settings()
    tables = list_warehouse_tables()
    counts = get_metadata_counts()
    return {
        "status": "ok",
        "app": settings.app_name,
        "env": settings.app_env,
        "warehouse_tables": len(tables),
        "metadata_counts": counts,
        "providers": {
            "primary": settings.primary_provider,
            "gemini_configured": bool(settings.gemini_api_key),
            "gemini_model_set": bool(settings.gemini_model),
            "groq_configured": bool(settings.groq_api_key),
            "groq_model_set": bool(settings.groq_model),
        },
        "limits": {
            "max_llm_calls_per_run": settings.max_llm_calls_per_run,
            "max_tool_calls_per_run": settings.max_tool_calls_per_run,
            "max_query_rows": settings.max_query_rows,
            "max_upload_mb": settings.max_upload_mb,
        },
    }