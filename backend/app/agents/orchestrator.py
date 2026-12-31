import time
import uuid
from pathlib import Path

from backend.app.agents.analysis_agent import run_analysis_agent
from backend.app.agents.sql_agent import run_sql_agent
from backend.app.agents.viz_agent import choose_deterministic_chart, run_viz_agent
from backend.app.core.runtime import get_runtime_settings
from backend.app.providers.gateway import AIGateway, ProviderMode, get_gateway
from backend.app.schemas.agent import AgentRunResponse, RunContext, RunStatusValue
from backend.app.services.agent_history import save_agent_run
from backend.app.tools.registry import ToolRegistry, build_default_registry


class AgentOrchestrator:
    def __init__(
        self,
        gateway: AIGateway | None = None,
        registry: ToolRegistry | None = None,
        warehouse_path: Path | None = None,
        metadata_path: Path | None = None,
        max_llm_calls: int | None = None,
        max_tool_calls: int | None = None,
    ) -> None:
        runtime = get_runtime_settings()
        self.gateway = gateway if gateway is not None else get_gateway()
        self.warehouse_path = warehouse_path
        self.metadata_path = metadata_path
        self.registry = (
            registry
            if registry is not None
            else build_default_registry(
                chart_generator=choose_deterministic_chart,
                warehouse_path=warehouse_path,
                metadata_path=metadata_path,
            )
        )
        configured_llm = (
            max_llm_calls if max_llm_calls is not None else runtime.max_llm_calls_per_run
        )
        configured_tools = (
            max_tool_calls if max_tool_calls is not None else runtime.max_tool_calls_per_run
        )
        self.max_llm_calls = max(1, min(int(configured_llm), 4))
        self.max_tool_calls = max(1, min(int(configured_tools), 6))

    def run(
        self,
        question: str,
        max_rows: int | None = None,
        provider_override: ProviderMode | None = None,
        use_llm_for_analysis: bool = True,
        use_llm_for_viz: bool = False,
        persist: bool = True,
    ) -> AgentRunResponse:
        runtime = get_runtime_settings()
        row_limit = max_rows if max_rows is not None else runtime.max_query_rows
        context = RunContext(
            run_id=str(uuid.uuid4()),
            question=question.strip(),
            max_rows=max(1, min(int(row_limit), 5000)),
            max_llm_calls=self.max_llm_calls,
            max_tool_calls=self.max_tool_calls,
            provider_override=provider_override,
            use_llm_for_analysis=use_llm_for_analysis,
            use_llm_for_viz=use_llm_for_viz,
        )
        started = time.perf_counter()
        status: RunStatusValue = "error"

        schema_outcome = self.registry.call(
            context=context,
            agent_name="orchestrator",
            tool_name="inspect_schema",
            arguments={},
        )
        if not schema_outcome.ok or not isinstance(schema_outcome.output, list):
            context.errors.append(schema_outcome.error_message or "Schema inspection failed")
            context.set_agent_status(
                "orchestrator",
                "error",
                schema_outcome.latency_ms,
                "failed to inspect schema",
            )
        elif not schema_outcome.output:
            msg = "No datasets are loaded in the warehouse"
            context.errors.append(msg)
            context.set_agent_status("orchestrator", "error", schema_outcome.latency_ms, msg)
        else:
            context.schema_tables = schema_outcome.output
            context.set_agent_status(
                "orchestrator",
                "success",
                schema_outcome.latency_ms,
                f"discovered {len(context.schema_tables)} tables",
            )
            sql_ok = run_sql_agent(
                context=context,
                registry=self.registry,
                gateway=self.gateway,
                warehouse_path=self.warehouse_path,
            )
            if sql_ok:
                run_analysis_agent(
                    context=context,
                    registry=self.registry,
                    gateway=self.gateway,
                )
                run_viz_agent(
                    context=context,
                    registry=self.registry,
                    gateway=self.gateway,
                )
                status = "completed"
            else:
                context.set_agent_status(
                    "analysis_agent",
                    "skipped",
                    0.0,
                    "skipped because SQL step did not complete",
                )
                context.set_agent_status(
                    "viz_agent",
                    "skipped",
                    0.0,
                    "skipped because SQL step did not complete",
                )
                status = "error"

        total_latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
        error_message = " | ".join(context.errors) if context.errors and status == "error" else None

        response = AgentRunResponse(
            run_id=context.run_id,
            question=context.question,
            status=status,
            sql_query=context.sql_query,
            normalized_sql=context.normalized_sql,
            sql_explanation=context.sql_explanation,
            tables_used=context.tables_used,
            sql_attempts=context.sql_attempts,
            columns=context.columns,
            rows=context.rows,
            row_count=context.row_count,
            truncated=context.truncated,
            stats=context.stats,
            analysis=context.analysis,
            chart_spec=context.chart_spec,
            provider=context.provider_used,
            model=context.model_used,
            llm_calls=context.llm_calls_used,
            tool_calls=context.tool_calls_used,
            max_llm_calls=context.max_llm_calls,
            max_tool_calls=context.max_tool_calls,
            total_latency_ms=total_latency_ms,
            fallback_mode=context.fallback_mode,
            error_message=error_message,
            agent_statuses=context.agent_statuses,
            tool_traces=context.tool_traces,
        )
        if persist:
            save_agent_run(response, metadata_path=self.metadata_path)
        return response