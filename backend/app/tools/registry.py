import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from backend.app.schemas.agent import RunContext, ToolCallTrace
from backend.app.security.sql_validator import SQLValidationError
from backend.app.services.history import record_query_history
from backend.app.services.ingestion import get_dataset_detail, get_schema_overview
from backend.app.services.profiling import build_profile_from_warehouse
from backend.app.services.sql_executor import execute_readonly_sql, validate_sql_against_warehouse
from backend.app.services.stats import compute_result_statistics


@dataclass(frozen=True)
class ToolDefinition:
    name: str
    description: str
    handler: Callable[[dict[str, object]], object]
    summarizer: Callable[[object], str]
    read_only: bool = True


@dataclass(frozen=True)
class ToolExecutionOutcome:
    ok: bool
    output: object | None
    error_message: str | None
    error_type: str | None
    latency_ms: float
    trace: ToolCallTrace


def _summarize_schema(result: object) -> str:
    if isinstance(result, list):
        names = [str(item.get("table_name", "")) for item in result if isinstance(item, dict)]
        return f"tables={len(names)} ({', '.join(names[:6])})"
    return "schema inspected"


def _summarize_profile(result: object) -> str:
    if isinstance(result, dict):
        return (
            f"table={result.get('table_name')} "
            f"rows={result.get('row_count')} cols={result.get('column_count')}"
        )
    return "dataset profiled"


def _summarize_validation(result: object) -> str:
    tables = getattr(result, "tables_used", [])
    limit = getattr(result, "applied_limit", 0)
    return f"valid=True tables={','.join(tables)} limit={limit}"


def _summarize_execution(result: object) -> str:
    rows = getattr(result, "row_count", 0)
    truncated = getattr(result, "truncated", False)
    return f"rows={rows} truncated={truncated}"


def _summarize_stats(result: object) -> str:
    if isinstance(result, dict):
        nums = len(result.get("numeric_summary", []))
        return f"rows={result.get('row_count', 0)} numeric_cols={nums}"
    return "stats computed"


def _summarize_chart(result: object) -> str:
    if result is None:
        return "chart=none"
    chart_type = getattr(result, "chart_type", "unknown")
    x_col = getattr(result, "x_column", None)
    y_col = getattr(result, "y_column", None)
    return f"chart={chart_type} x={x_col} y={y_col}"


def _summarize_input(arguments: dict[str, object]) -> str:
    parts: list[str] = []
    for key in sorted(arguments.keys()):
        val = arguments[key]
        if key == "rows" and isinstance(val, list):
            parts.append(f"rows=[{len(val)} items]")
        elif key == "columns" and isinstance(val, list):
            parts.append(f"columns={len(val)}")
        elif key == "sql_query" and isinstance(val, str):
            compact = " ".join(val.split())
            parts.append(f"sql={compact[:90]}")
        else:
            parts.append(f"{key}={str(val)[:50]}")
    return ", ".join(parts)[:240]


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, ToolDefinition] = {}

    def register(self, definition: ToolDefinition) -> None:
        self._tools[definition.name] = definition

    def list_tools(self) -> list[dict[str, object]]:
        return [
            {
                "name": tool.name,
                "description": tool.description,
                "read_only": tool.read_only,
            }
            for tool in self._tools.values()
        ]

    def has_tool(self, tool_name: str) -> bool:
        return tool_name in self._tools

    def call(
        self,
        context: RunContext,
        agent_name: str,
        tool_name: str,
        arguments: dict[str, object],
    ) -> ToolExecutionOutcome:
        input_summary = _summarize_input(arguments)
        definition = self._tools.get(tool_name)
        if definition is None:
            trace = context.add_tool_trace(
                agent_name=agent_name,
                tool_name=tool_name,
                status="blocked",
                input_summary=input_summary,
                output_summary="unknown tool blocked",
                latency_ms=0.0,
                error_message=f"Tool '{tool_name}' is not registered",
            )
            return ToolExecutionOutcome(
                ok=False,
                output=None,
                error_message=f"Tool '{tool_name}' is not registered",
                error_type="UnknownTool",
                latency_ms=0.0,
                trace=trace,
            )

        if context.remaining_tool_calls() <= 0:
            err = f"Tool call budget exceeded ({context.max_tool_calls})"
            trace = context.add_tool_trace(
                agent_name=agent_name,
                tool_name=tool_name,
                status="blocked",
                input_summary=input_summary,
                output_summary="budget exceeded",
                latency_ms=0.0,
                error_message=err,
            )
            return ToolExecutionOutcome(
                ok=False,
                output=None,
                error_message=err,
                error_type="ToolBudgetExceeded",
                latency_ms=0.0,
                trace=trace,
            )

        context.tool_calls_used += 1
        start = time.perf_counter()
        try:
            output = definition.handler(arguments)
            latency_ms = round((time.perf_counter() - start) * 1000.0, 2)
        except Exception as exc:
            latency_ms = round((time.perf_counter() - start) * 1000.0, 2)
            trace = context.add_tool_trace(
                agent_name=agent_name,
                tool_name=tool_name,
                status="error",
                input_summary=input_summary,
                output_summary="failed",
                latency_ms=latency_ms,
                error_message=str(exc),
            )
            return ToolExecutionOutcome(
                ok=False,
                output=None,
                error_message=str(exc),
                error_type=type(exc).__name__,
                latency_ms=latency_ms,
                trace=trace,
            )

        output_summary = definition.summarizer(output)
        trace = context.add_tool_trace(
            agent_name=agent_name,
            tool_name=tool_name,
            status="success",
            input_summary=input_summary,
            output_summary=output_summary,
            latency_ms=latency_ms,
        )
        return ToolExecutionOutcome(
            ok=True,
            output=output,
            error_message=None,
            error_type=None,
            latency_ms=latency_ms,
            trace=trace,
        )


def build_default_registry(
    chart_generator: Callable[[str, list[str], list[dict[str, object]]], object],
    warehouse_path: Path | None = None,
    metadata_path: Path | None = None,
) -> ToolRegistry:
    registry = ToolRegistry()

    def _inspect_schema(args: dict[str, object]) -> list[dict[str, object]]:
        return get_schema_overview(warehouse_path=warehouse_path)

    def _profile_dataset(args: dict[str, object]) -> dict[str, object]:
        table_name = str(args.get("table_name", "")).strip()
        try:
            return get_dataset_detail(table_name=table_name, metadata_path=metadata_path)
        except KeyError:
            row_count, schema, profile = build_profile_from_warehouse(
                table_name=table_name,
                db_path=warehouse_path,
            )
            return {
                "table_name": table_name,
                "row_count": row_count,
                "column_count": len(schema),
                "columns": schema,
                "profile": profile,
            }

    def _validate_sql(args: dict[str, object]) -> object:
        raw_sql = str(args.get("sql_query", ""))
        max_rows_val = args.get("max_rows")
        max_rows = int(max_rows_val) if isinstance(max_rows_val, int) else None
        question_val = args.get("question")
        provider_val = args.get("provider")
        model_val = args.get("model")
        try:
            return validate_sql_against_warehouse(
                raw_sql=raw_sql,
                max_rows=max_rows,
                warehouse_path=warehouse_path,
            )
        except SQLValidationError as exc:
            record_query_history(
                source="agent",
                sql_query=raw_sql,
                status="rejected",
                question=str(question_val) if question_val else None,
                provider=str(provider_val) if provider_val else None,
                model=str(model_val) if model_val else None,
                error_message=str(exc),
                metadata_path=metadata_path,
            )
            raise

    def _execute_sql(args: dict[str, object]) -> object:
        raw_sql = str(args.get("sql_query", ""))
        max_rows_val = args.get("max_rows")
        max_rows = int(max_rows_val) if isinstance(max_rows_val, int) else None
        question_val = args.get("question")
        provider_val = args.get("provider")
        model_val = args.get("model")
        return execute_readonly_sql(
            raw_sql=raw_sql,
            source="agent",
            question=str(question_val) if question_val else None,
            max_rows=max_rows,
            provider=str(provider_val) if provider_val else None,
            model=str(model_val) if model_val else None,
            warehouse_path=warehouse_path,
            metadata_path=metadata_path,
            record_history=True,
        )

    def _calculate_stats(args: dict[str, object]) -> dict[str, object]:
        columns = list(args.get("columns", []))
        rows = list(args.get("rows", []))
        return compute_result_statistics(columns=columns, rows=rows)

    def _generate_chart(args: dict[str, object]) -> object:
        question = str(args.get("question", ""))
        columns = list(args.get("columns", []))
        rows = list(args.get("rows", []))
        return chart_generator(question, columns, rows)

    registry.register(
        ToolDefinition(
            name="inspect_schema",
            description="Inspect authorized warehouse tables, row counts, and column types.",
            handler=_inspect_schema,
            summarizer=_summarize_schema,
        )
    )
    registry.register(
        ToolDefinition(
            name="profile_dataset",
            description="Return schema and descriptive column profile for a single dataset table.",
            handler=_profile_dataset,
            summarizer=_summarize_profile,
        )
    )
    registry.register(
        ToolDefinition(
            name="validate_sql",
            description="Validate SQL with SQLGlot AST rules against table and column allowlists.",
            handler=_validate_sql,
            summarizer=_summarize_validation,
        )
    )
    registry.register(
        ToolDefinition(
            name="execute_readonly_sql",
            description="Validate and execute a single SELECT query on read-only DuckDB.",
            handler=_execute_sql,
            summarizer=_summarize_execution,
        )
    )
    registry.register(
        ToolDefinition(
            name="calculate_statistics",
            description="Compute numeric stats, IQR outliers, trends, and concentration shares.",
            handler=_calculate_stats,
            summarizer=_summarize_stats,
        )
    )
    registry.register(
        ToolDefinition(
            name="generate_chart",
            description="Select a validated declarative Plotly ChartSpec for query results.",
            handler=_generate_chart,
            summarizer=_summarize_chart,
        )
    )
    return registry