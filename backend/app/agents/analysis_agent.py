import json
import time

from pydantic import ValidationError

from backend.app.providers.base import ProviderError
from backend.app.providers.gateway import AIGateway
from backend.app.schemas.agent import AnalysisOutput, LLMAnalysisPayload, RunContext
from backend.app.services.stats import build_deterministic_analysis
from backend.app.tools.registry import ToolRegistry

ANALYSIS_SYSTEM_PROMPT = (
    "You are a senior business intelligence analyst. Produce concise, grounded insights "
    "strictly using the computed statistics and sample query rows provided. Never invent "
    "numbers, percentages, or causal explanations unsupported by the data. "
    "Respond strictly with JSON containing keys: "
    "summary (string), insights (list of strings), anomalies (list of strings), "
    "recommendations (list of strings), caveats (list of strings)."
)


def run_analysis_agent(
    context: RunContext,
    registry: ToolRegistry,
    gateway: AIGateway,
) -> AnalysisOutput:
    start = time.perf_counter()
    stats_outcome = registry.call(
        context=context,
        agent_name="analysis_agent",
        tool_name="calculate_statistics",
        arguments={"columns": context.columns, "rows": context.rows},
    )
    if stats_outcome.ok and isinstance(stats_outcome.output, dict):
        context.stats = stats_outcome.output
    else:
        context.stats = {"row_count": context.row_count, "column_count": len(context.columns)}

    should_call_llm = (
        context.use_llm_for_analysis
        and context.provider_override != "manual"
        and context.row_count > 0
        and context.can_call_llm()
    )

    if should_call_llm and context.consume_llm_call():
        sample_rows = context.rows[:20]
        user_prompt = "\n\n".join(
            [
                f"Business question: {context.question}",
                f"SQL executed: {context.normalized_sql or context.sql_query or ''}",
                f"Row count returned: {context.row_count} (truncated={context.truncated})",
                f"Computed statistics JSON:\n{json.dumps(context.stats)}",
                f"Sample rows (up to 20):\n{json.dumps(sample_rows)}",
            ]
        )
        try:
            payload, llm_resp = gateway.generate_structured(
                system_prompt=ANALYSIS_SYSTEM_PROMPT,
                user_prompt=user_prompt,
                response_model=LLMAnalysisPayload,
                temperature=0.1,
                max_tokens=768,
                provider_override=context.provider_override,
            )
            context.provider_used = context.provider_used or llm_resp.provider
            context.model_used = context.model_used or llm_resp.model
            analysis = AnalysisOutput(
                **payload.model_dump(),
                generated_by="llm",
            )
            context.analysis = analysis
            elapsed = (time.perf_counter() - start) * 1000.0
            context.set_agent_status("analysis_agent", "success", elapsed, "LLM insights generated")
            return analysis
        except (ProviderError, ValidationError, ValueError) as exc:
            note = f"Deterministic fallback after LLM error: {str(exc)[:140]}"
            fallback_dict = build_deterministic_analysis(
                question=context.question,
                stats=context.stats,
                truncated=context.truncated,
            )
            analysis = AnalysisOutput(**fallback_dict, generated_by="deterministic")
            context.analysis = analysis
            elapsed = (time.perf_counter() - start) * 1000.0
            context.set_agent_status("analysis_agent", "fallback", elapsed, note)
            return analysis

    fallback_dict = build_deterministic_analysis(
        question=context.question,
        stats=context.stats,
        truncated=context.truncated,
    )
    analysis = AnalysisOutput(**fallback_dict, generated_by="deterministic")
    context.analysis = analysis
    elapsed = (time.perf_counter() - start) * 1000.0
    context.set_agent_status(
        "analysis_agent",
        "fallback",
        elapsed,
        "deterministic statistical insights generated",
    )
    return analysis