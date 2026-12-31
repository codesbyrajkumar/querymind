from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status

from backend.app.agents.orchestrator import AgentOrchestrator
from backend.app.schemas.agent import (
    AgentAskRequest,
    AgentRunDetail,
    AgentRunListResponse,
    AgentRunResponse,
    ToolListResponse,
)
from backend.app.services.agent_history import get_agent_run_detail, list_agent_runs
from backend.app.services.ingestion import get_schema_overview

router = APIRouter(prefix="/api/agent", tags=["agent"])


@router.get("/tools", response_model=ToolListResponse)
def api_list_tools() -> dict[str, object]:
    orchestrator = AgentOrchestrator()
    return {"tools": orchestrator.registry.list_tools()}


@router.post("/ask", response_model=AgentRunResponse)
def api_agent_ask(payload: AgentAskRequest) -> AgentRunResponse:
    if not get_schema_overview():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No datasets are loaded in the warehouse",
        )
    orchestrator = AgentOrchestrator()
    return orchestrator.run(
        question=payload.question,
        max_rows=payload.max_rows,
        provider_override=payload.provider,
        use_llm_for_analysis=payload.use_llm_for_analysis,
        use_llm_for_viz=payload.use_llm_for_viz,
    )


@router.get("/runs", response_model=AgentRunListResponse)
def api_list_agent_runs(
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    status_filter: Annotated[str | None, Query(alias="status")] = None,
) -> dict[str, object]:
    return {"items": list_agent_runs(limit=limit, status_filter=status_filter)}


@router.get("/runs/{run_id}", response_model=AgentRunDetail)
def api_get_agent_run(run_id: str) -> dict[str, object]:
    try:
        return get_agent_run_detail(run_id)
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Agent run '{run_id}' not found",
        ) from exc