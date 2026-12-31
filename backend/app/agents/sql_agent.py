import time
from pathlib import Path

from backend.app.providers.base import ProviderConfigError, ProviderError
from backend.app.providers.gateway import AIGateway
from backend.app.schemas.agent import RunContext
from backend.app.services.nl2sql import generate_sql_from_question
from backend.app.services.sql_executor import SQLExecutionResult
from backend.app.tools.registry import ToolRegistry


def run_sql_agent(
    context: RunContext,
    registry: ToolRegistry,
    gateway: AIGateway,
    warehouse_path: Path | None = None,
) -> bool:
    start = time.perf_counter()
    if context.provider_override == "manual":
        context.fallback_mode = "manual_sql"
        msg = "Manual SQL mode is active; use SQL Explorer to run queries directly."
        context.errors.append(msg)
        context.set_agent_status("sql_agent", "skipped", 0.0, msg)
        return False

    previous_sql: str | None = None
    error_feedback: str | None = None
    validate_first = True

    for attempt in range(1, 3):
        if not context.consume_llm_call():
            msg = f"LLM call budget reached ({context.max_llm_calls})"
            context.errors.append(msg)
            elapsed = (time.perf_counter() - start) * 1000.0
            context.set_agent_status("sql_agent", "error", elapsed, msg)
            return False

        context.sql_attempts = attempt
        try:
            generated, llm_resp = generate_sql_from_question(
                question=context.question,
                schema_tables=context.schema_tables,
                gateway=gateway,
                provider_override=context.provider_override,
                previous_sql=previous_sql,
                error_feedback=error_feedback,
                max_rows=context.max_rows,
                warehouse_path=warehouse_path,
            )
        except ProviderConfigError as exc:
            context.fallback_mode = "manual_sql"
            msg = f"{exc}. Switch to SQL Explorer for manual SQL execution."
            context.errors.append(msg)
            elapsed = (time.perf_counter() - start) * 1000.0
            context.set_agent_status("sql_agent", "error", elapsed, msg)
            return False
        except (ProviderError, ValueError) as exc:
            context.fallback_mode = "manual_sql"
            msg = str(exc)
            context.errors.append(msg)
            elapsed = (time.perf_counter() - start) * 1000.0
            context.set_agent_status("sql_agent", "error", elapsed, msg)
            return False

        context.provider_used = llm_resp.provider
        context.model_used = llm_resp.model
        context.sql_query = generated.sql_query
        context.sql_explanation = generated.explanation
        context.tables_used = list(generated.tables_used)

        if validate_first:
            val_outcome = registry.call(
                context=context,
                agent_name="sql_agent",
                tool_name="validate_sql",
                arguments={
                    "sql_query": generated.sql_query,
                    "max_rows": context.max_rows,
                    "question": context.question,
                    "provider": llm_resp.provider,
                    "model": llm_resp.model,
                },
            )
            if not val_outcome.ok:
                previous_sql = generated.sql_query
                error_feedback = val_outcome.error_message or "SQL validation failed"
                if attempt == 2 or not context.can_call_llm():
                    context.errors.append(error_feedback)
                    elapsed = (time.perf_counter() - start) * 1000.0
                    context.set_agent_status("sql_agent", "error", elapsed, error_feedback)
                    return False
                validate_first = context.remaining_tool_calls() >= 4
                continue

        exec_outcome = registry.call(
            context=context,
            agent_name="sql_agent",
            tool_name="execute_readonly_sql",
            arguments={
                "sql_query": generated.sql_query,
                "max_rows": context.max_rows,
                "question": context.question,
                "provider": llm_resp.provider,
                "model": llm_resp.model,
            },
        )
        if exec_outcome.ok and isinstance(exec_outcome.output, SQLExecutionResult):
            res = exec_outcome.output
            context.normalized_sql = res.normalized_sql
            context.tables_used = res.tables_used or context.tables_used
            context.columns = res.columns
            context.rows = res.rows
            context.row_count = res.row_count
            context.truncated = res.truncated
            elapsed = (time.perf_counter() - start) * 1000.0
            note = f"succeeded on attempt {attempt} ({res.row_count} rows)"
            context.set_agent_status("sql_agent", "success", elapsed, note)
            return True

        previous_sql = generated.sql_query
        error_feedback = exec_outcome.error_message or "SQL execution failed"
        if (
            attempt == 2
            or exec_outcome.error_type == "QueryTimeoutError"
            or not context.can_call_llm()
        ):
            context.errors.append(error_feedback)
            elapsed = (time.perf_counter() - start) * 1000.0
            context.set_agent_status("sql_agent", "error", elapsed, error_feedback)
            return False
        validate_first = False

    elapsed = (time.perf_counter() - start) * 1000.0
    context.set_agent_status("sql_agent", "error", elapsed, "SQL generation failed")
    return False