import time

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
from pydantic import ValidationError

from backend.app.providers.base import ProviderError
from backend.app.providers.gateway import AIGateway
from backend.app.schemas.agent import RunContext
from backend.app.schemas.chart import ChartSpec, LLMChartCandidate
from backend.app.services.stats import classify_columns
from backend.app.tools.registry import ToolRegistry

VIZ_SYSTEM_PROMPT = (
    "You are a data visualization specialist. Pick the single best declarative chart spec "
    "from the allowed types: bar, line, scatter, pie, histogram. Use ONLY exact column names "
    "from the provided list. Never output code. "
    "Respond strictly with JSON containing keys: "
    "chart_type, title, x_column, y_column, color_column (or null), reason."
)


def _all_non_negative(rows: list[dict[str, object]], col: str) -> bool:
    for row in rows:
        val = row.get(col)
        if val is None:
            continue
        if isinstance(val, bool):
            return False
        try:
            if float(val) < 0:
                return False
        except (TypeError, ValueError):
            return False
    return True


def _clean_title(question: str, fallback: str) -> str:
    text = " ".join(question.strip().split())
    if not text:
        return fallback
    return text[:90]


def choose_deterministic_chart(
    question: str,
    columns: list[str],
    rows: list[dict[str, object]],
) -> ChartSpec | None:
    if not columns or not rows:
        return None
    date_cols, numeric_cols, cat_cols = classify_columns(columns, rows)
    lowered = question.lower()
    title = _clean_title(question, "Query Results")

    if any(k in lowered for k in ("hist", "distribution", "spread")) and numeric_cols:
        if len(rows) >= 3:
            return ChartSpec(
                chart_type="histogram",
                title=title,
                x_column=numeric_cols[0],
                reason="Distribution requested over a numeric column.",
            )

    if any(k in lowered for k in ("scatter", "correlat", "relationship")):
        if len(numeric_cols) >= 2 and len(rows) >= 3:
            return ChartSpec(
                chart_type="scatter",
                title=title,
                x_column=numeric_cols[0],
                y_column=numeric_cols[1],
                color_column=cat_cols[0] if cat_cols else None,
                reason="Two numeric measures plotted for relationship inspection.",
            )

    if date_cols and numeric_cols and len(rows) >= 2:
        color_col = cat_cols[0] if cat_cols and len(rows) > len(
            {row.get(date_cols[0]) for row in rows}
        ) else None
        return ChartSpec(
            chart_type="line",
            title=title,
            x_column=date_cols[0],
            y_column=numeric_cols[0],
            color_column=color_col,
            reason="Time-indexed metric best shown as a line trend.",
        )

    if cat_cols and numeric_cols:
        x_col = cat_cols[0]
        y_col = numeric_cols[0]
        wants_pie = any(k in lowered for k in ("pie", "share", "proportion", "mix", "composition"))
        if wants_pie and 2 <= len(rows) <= 10 and _all_non_negative(rows, y_col):
            return ChartSpec(
                chart_type="pie",
                title=title,
                x_column=x_col,
                y_column=y_col,
                reason="Part-to-whole comparison across a small set of categories.",
            )
        color_col = cat_cols[1] if len(cat_cols) >= 2 and len(rows) <= 60 else None
        return ChartSpec(
            chart_type="bar",
            title=title,
            x_column=x_col,
            y_column=y_col,
            color_column=color_col,
            reason="Categorical comparison rendered as a bar chart.",
        )

    if len(numeric_cols) >= 2 and len(rows) >= 3:
        return ChartSpec(
            chart_type="scatter",
            title=title,
            x_column=numeric_cols[0],
            y_column=numeric_cols[1],
            reason="Multiple numeric columns without a category axis.",
        )

    if len(numeric_cols) == 1 and len(rows) >= 4:
        return ChartSpec(
            chart_type="histogram",
            title=title,
            x_column=numeric_cols[0],
            reason="Single numeric distribution rendered as a histogram.",
        )

    return None


def validate_llm_chart_candidate(
    candidate: LLMChartCandidate,
    columns: list[str],
    rows: list[dict[str, object]],
) -> ChartSpec | None:
    col_set = set(columns)
    _, numeric_cols, _ = classify_columns(columns, rows)
    num_set = set(numeric_cols)

    if candidate.x_column is not None and candidate.x_column not in col_set:
        return None
    if candidate.y_column is not None and candidate.y_column not in col_set:
        return None
    if candidate.color_column is not None and candidate.color_column not in col_set:
        return None

    if candidate.chart_type == "histogram":
        if not candidate.x_column or candidate.x_column not in num_set:
            return None
    elif candidate.chart_type == "pie":
        if (
            not candidate.x_column
            or not candidate.y_column
            or candidate.y_column not in num_set
            or not _all_non_negative(rows, candidate.y_column)
        ):
            return None
    else:
        if not candidate.x_column or not candidate.y_column:
            return None
        if candidate.y_column not in num_set:
            return None
        if candidate.chart_type == "scatter" and candidate.x_column not in num_set:
            return None

    return ChartSpec(
        chart_type=candidate.chart_type,
        title=candidate.title,
        x_column=candidate.x_column,
        y_column=candidate.y_column,
        color_column=candidate.color_column,
        reason=candidate.reason,
        generated_by="llm",
    )


def build_plotly_figure(spec: ChartSpec, rows: list[dict[str, object]]) -> go.Figure:
    df = pd.DataFrame(rows)
    if df.empty:
        return go.Figure()
    if spec.chart_type == "bar":
        fig = px.bar(
            df,
            x=spec.x_column,
            y=spec.y_column,
            color=spec.color_column,
            title=spec.title,
        )
    elif spec.chart_type == "line":
        ordered = df.sort_values(by=spec.x_column) if spec.x_column in df.columns else df
        fig = px.line(
            ordered,
            x=spec.x_column,
            y=spec.y_column,
            color=spec.color_column,
            markers=True,
            title=spec.title,
        )
    elif spec.chart_type == "scatter":
        fig = px.scatter(
            df,
            x=spec.x_column,
            y=spec.y_column,
            color=spec.color_column,
            title=spec.title,
        )
    elif spec.chart_type == "pie":
        fig = px.pie(
            df,
            names=spec.x_column,
            values=spec.y_column,
            title=spec.title,
        )
    else:
        fig = px.histogram(
            df,
            x=spec.x_column,
            color=spec.color_column,
            title=spec.title,
        )
    fig.update_layout(margin={"l": 30, "r": 20, "t": 50, "b": 30})
    return fig


def run_viz_agent(
    context: RunContext,
    registry: ToolRegistry,
    gateway: AIGateway,
) -> ChartSpec | None:
    start = time.perf_counter()
    if not context.rows or not context.columns:
        context.set_agent_status("viz_agent", "skipped", 0.0, "no rows to visualize")
        return None

    outcome = registry.call(
        context=context,
        agent_name="viz_agent",
        tool_name="generate_chart",
        arguments={
            "question": context.question,
            "columns": context.columns,
            "rows": context.rows,
        },
    )
    chart_spec = outcome.output if isinstance(outcome.output, ChartSpec) else None

    should_refine = (
        context.use_llm_for_viz
        and context.provider_override != "manual"
        and len(context.rows) >= 2
        and context.can_call_llm()
    )
    if should_refine and context.consume_llm_call():
        user_prompt = "\n\n".join(
            [
                f"Question: {context.question}",
                f"Columns: {context.columns}",
                f"Row count: {context.row_count}",
                f"Deterministic suggestion: {chart_spec.model_dump() if chart_spec else None}",
            ]
        )
        try:
            candidate, llm_resp = gateway.generate_structured(
                system_prompt=VIZ_SYSTEM_PROMPT,
                user_prompt=user_prompt,
                response_model=LLMChartCandidate,
                temperature=0.0,
                max_tokens=256,
                provider_override=context.provider_override,
            )
            validated = validate_llm_chart_candidate(candidate, context.columns, context.rows)
            if validated is not None:
                context.provider_used = context.provider_used or llm_resp.provider
                context.model_used = context.model_used or llm_resp.model
                context.chart_spec = validated
                elapsed = (time.perf_counter() - start) * 1000.0
                context.set_agent_status(
                    "viz_agent",
                    "success",
                    elapsed,
                    f"LLM chart spec: {validated.chart_type}",
                )
                return validated
        except (ProviderError, ValidationError, ValueError):
            pass

    context.chart_spec = chart_spec
    elapsed = (time.perf_counter() - start) * 1000.0
    if chart_spec is not None:
        context.set_agent_status(
            "viz_agent",
            "fallback",
            elapsed,
            f"deterministic chart spec: {chart_spec.chart_type}",
        )
    else:
        context.set_agent_status("viz_agent", "skipped", elapsed, "result shape not chartable")
    return chart_spec