from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status

from backend.app.core.config import get_settings
from backend.app.providers.base import ProviderConfigError, ProviderError
from backend.app.providers.gateway import get_gateway
from backend.app.schemas.api import (
    NLToSQLRequest,
    NLToSQLResponse,
    QueryHistoryResponse,
    SQLExecuteRequest,
    SQLExecuteResponse,
    SQLValidateRequest,
    SQLValidateResponse,
)
from backend.app.security.sql_validator import SQLValidationError
from backend.app.services.history import get_query_metrics, list_query_history
from backend.app.services.nl2sql import generate_sql_from_question
from backend.app.services.sql_executor import (
    QueryExecutionError,
    QueryTimeoutError,
    execute_readonly_sql,
    validate_sql_against_warehouse,
)

router = APIRouter(prefix="/api/sql", tags=["sql"])


@router.get("/providers")
def api_provider_status() -> dict[str, object]:
    return get_gateway().get_status()


@router.post("/validate", response_model=SQLValidateResponse)
def api_validate_sql(payload: SQLValidateRequest) -> dict[str, object]:
    try:
        validated = validate_sql_against_warehouse(
            raw_sql=payload.sql_query,
            max_rows=payload.max_rows,
        )
    except SQLValidationError as exc:
        return {
            "valid": False,
            "error_message": str(exc),
            "rule": exc.rule,
        }
    return {
        "valid": True,
        "normalized_sql": validated.normalized_sql,
        "tables_used": validated.tables_used,
        "applied_limit": validated.applied_limit,
        "was_limit_capped": validated.was_limit_capped,
    }


@router.post("/execute", response_model=SQLExecuteResponse)
def api_execute_sql(payload: SQLExecuteRequest) -> dict[str, object]:
    try:
        result = execute_readonly_sql(
            raw_sql=payload.sql_query,
            source="manual",
            max_rows=payload.max_rows,
        )
    except SQLValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"SQL blocked ({exc.rule}): {exc}",
        ) from exc
    except QueryTimeoutError as exc:
        raise HTTPException(
            status_code=status.HTTP_408_REQUEST_TIMEOUT,
            detail=str(exc),
        ) from exc
    except QueryExecutionError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Query execution failed: {exc}",
        ) from exc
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


@router.post("/nl", response_model=NLToSQLResponse)
def api_nl_to_sql(payload: NLToSQLRequest) -> dict[str, object]:
    settings = get_settings()
    max_rows = payload.max_rows if payload.max_rows is not None else settings.max_query_rows
    try:
        generated, llm_resp = generate_sql_from_question(
            question=payload.question,
            provider_override=payload.provider,
            max_rows=max_rows,
        )
    except ProviderConfigError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"{exc}. Use /api/sql/execute for manual SQL mode.",
        ) from exc
    except ProviderError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    try:
        result = execute_readonly_sql(
            raw_sql=generated.sql_query,
            source="nl2sql",
            question=payload.question,
            max_rows=max_rows,
            provider=llm_resp.provider,
            model=llm_resp.model,
        )
    except SQLValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Generated SQL blocked ({exc.rule}): {exc}",
        ) from exc
    except QueryTimeoutError as exc:
        raise HTTPException(
            status_code=status.HTTP_408_REQUEST_TIMEOUT,
            detail=str(exc),
        ) from exc
    except QueryExecutionError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Generated SQL execution failed: {exc}",
        ) from exc

    return {
        "question": payload.question,
        "sql_query": generated.sql_query,
        "normalized_sql": result.normalized_sql,
        "explanation": generated.explanation,
        "tables_used": result.tables_used or generated.tables_used,
        "confidence": generated.confidence,
        "provider": llm_resp.provider,
        "model": llm_resp.model,
        "llm_latency_ms": llm_resp.latency_ms,
        "query_id": result.query_id,
        "columns": result.columns,
        "rows": result.rows,
        "row_count": result.row_count,
        "truncated": result.truncated,
        "execution_latency_ms": result.latency_ms,
    }


@router.get("/history", response_model=QueryHistoryResponse)
def api_query_history(
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    status_filter: Annotated[str | None, Query(alias="status")] = None,
) -> dict[str, object]:
    return {
        "metrics": get_query_metrics(),
        "items": list_query_history(limit=limit, status_filter=status_filter),
    }