from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, Field

from backend.app.providers.gateway import ProviderMode
from backend.app.schemas.chart import ChartSpec

ToolStatus = Literal["success", "error", "blocked", "skipped"]
AgentStatusValue = Literal["pending", "running", "success", "fallback", "error", "skipped"]
RunStatusValue = Literal["completed", "partial", "error"]


class ToolCallTrace(BaseModel):
    step_order: int
    agent_name: str
    tool_name: str
    status: ToolStatus
    input_summary: str = ""
    output_summary: str = ""
    latency_ms: float = 0.0
    error_message: str | None = None


class AgentStepStatus(BaseModel):
    agent_name: str
    status: AgentStatusValue
    latency_ms: float = 0.0
    notes: str = ""


class LLMAnalysisPayload(BaseModel):
    summary: str = Field(min_length=1, max_length=1000)
    insights: list[str] = Field(default_factory=list, max_length=8)
    anomalies: list[str] = Field(default_factory=list, max_length=6)
    recommendations: list[str] = Field(default_factory=list, max_length=6)
    caveats: list[str] = Field(default_factory=list, max_length=5)


class AnalysisOutput(LLMAnalysisPayload):
    generated_by: Literal["llm", "deterministic"] = "deterministic"


class AgentAskRequest(BaseModel):
    question: str = Field(min_length=3, max_length=1000)
    max_rows: int | None = Field(default=None, ge=1, le=5000)
    provider: ProviderMode | None = None
    use_llm_for_analysis: bool = True
    use_llm_for_viz: bool = False


class AgentRunResponse(BaseModel):
    run_id: str
    question: str
    status: RunStatusValue
    sql_query: str | None = None
    normalized_sql: str | None = None
    sql_explanation: str = ""
    tables_used: list[str] = Field(default_factory=list)
    sql_attempts: int = 0
    columns: list[str] = Field(default_factory=list)
    rows: list[dict[str, object]] = Field(default_factory=list)
    row_count: int = 0
    truncated: bool = False
    stats: dict[str, object] = Field(default_factory=dict)
    analysis: AnalysisOutput | None = None
    chart_spec: ChartSpec | None = None
    provider: str | None = None
    model: str | None = None
    llm_calls: int = 0
    tool_calls: int = 0
    max_llm_calls: int = 4
    max_tool_calls: int = 6
    total_latency_ms: float = 0.0
    fallback_mode: str | None = None
    error_message: str | None = None
    agent_statuses: list[AgentStepStatus] = Field(default_factory=list)
    tool_traces: list[ToolCallTrace] = Field(default_factory=list)


class AgentRunSummary(BaseModel):
    run_id: str
    question: str
    status: str
    sql_query: str | None = None
    answer_summary: str | None = None
    provider: str | None = None
    model: str | None = None
    llm_calls: int = 0
    tool_calls: int = 0
    total_latency_ms: float = 0.0
    error_message: str | None = None
    created_at: str


class AgentRunDetail(AgentRunSummary):
    insights: dict[str, object] | None = None
    chart_spec: dict[str, object] | None = None
    tool_traces: list[ToolCallTrace] = Field(default_factory=list)


class AgentRunListResponse(BaseModel):
    items: list[AgentRunSummary]


class ToolInfo(BaseModel):
    name: str
    description: str
    read_only: bool = True


class ToolListResponse(BaseModel):
    tools: list[ToolInfo]


@dataclass
class RunContext:
    run_id: str
    question: str
    max_rows: int = 500
    max_llm_calls: int = 4
    max_tool_calls: int = 6
    provider_override: ProviderMode | None = None
    use_llm_for_analysis: bool = True
    use_llm_for_viz: bool = False
    llm_calls_used: int = 0
    tool_calls_used: int = 0
    provider_used: str | None = None
    model_used: str | None = None
    schema_tables: list[dict[str, object]] = field(default_factory=list)
    sql_query: str | None = None
    normalized_sql: str | None = None
    sql_explanation: str = ""
    tables_used: list[str] = field(default_factory=list)
    sql_attempts: int = 0
    columns: list[str] = field(default_factory=list)
    rows: list[dict[str, object]] = field(default_factory=list)
    row_count: int = 0
    truncated: bool = False
    stats: dict[str, object] = field(default_factory=dict)
    analysis: AnalysisOutput | None = None
    chart_spec: ChartSpec | None = None
    fallback_mode: str | None = None
    errors: list[str] = field(default_factory=list)
    agent_statuses: list[AgentStepStatus] = field(default_factory=list)
    tool_traces: list[ToolCallTrace] = field(default_factory=list)

    def can_call_llm(self) -> bool:
        return self.llm_calls_used < self.max_llm_calls

    def consume_llm_call(self) -> bool:
        if not self.can_call_llm():
            return False
        self.llm_calls_used += 1
        return True

    def remaining_tool_calls(self) -> int:
        return max(0, self.max_tool_calls - self.tool_calls_used)

    def add_tool_trace(
        self,
        agent_name: str,
        tool_name: str,
        status: ToolStatus,
        input_summary: str,
        output_summary: str,
        latency_ms: float,
        error_message: str | None = None,
    ) -> ToolCallTrace:
        trace = ToolCallTrace(
            step_order=len(self.tool_traces) + 1,
            agent_name=agent_name,
            tool_name=tool_name,
            status=status,
            input_summary=input_summary[:240],
            output_summary=output_summary[:240],
            latency_ms=round(float(latency_ms), 2),
            error_message=error_message[:300] if error_message else None,
        )
        self.tool_traces.append(trace)
        return trace

    def set_agent_status(
        self,
        agent_name: str,
        status: AgentStatusValue,
        latency_ms: float,
        notes: str = "",
    ) -> None:
        entry = AgentStepStatus(
            agent_name=agent_name,
            status=status,
            latency_ms=round(float(latency_ms), 2),
            notes=notes[:280],
        )
        for idx, existing in enumerate(self.agent_statuses):
            if existing.agent_name == agent_name:
                self.agent_statuses[idx] = entry
                return
        self.agent_statuses.append(entry)