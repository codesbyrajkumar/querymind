from pathlib import Path

from pydantic import BaseModel, Field

from backend.app.providers.base import LLMResponse
from backend.app.providers.gateway import AIGateway, ProviderMode, get_gateway
from backend.app.services.ingestion import get_schema_overview


class GeneratedSQLOutput(BaseModel):
    sql_query: str = Field(min_length=1)
    explanation: str = ""
    tables_used: list[str] = Field(default_factory=list)
    confidence: float = Field(default=0.7, ge=0.0, le=1.0)


SYSTEM_PROMPT = (
    "You are an expert DuckDB analytics engineer. Convert the user's business question "
    "into a single safe read-only DuckDB SELECT query using ONLY the exact tables and "
    "columns listed in the schema. Never invent tables or columns. Never use DDL, DML, "
    "PRAGMA, COPY, ATTACH, INSTALL, LOAD, external file functions, or recursive CTEs. "
    "When calculating revenue or profit from orders, filter to status IN "
    "('Completed', 'Pending') unless the question explicitly asks about cancelled or "
    "refunded orders. "
    "Respond strictly with a JSON object containing keys: "
    "sql_query (string), explanation (string), tables_used (list of strings), "
    "confidence (number between 0 and 1)."
)


def format_schema_for_prompt(tables: list[dict[str, object]]) -> str:
    if not tables:
        return "No tables are currently loaded."
    lines: list[str] = []
    for table in tables:
        name = table["table_name"]
        row_count = table["row_count"]
        cols = table.get("columns", [])
        col_text = ", ".join(f"{c['name']} ({c['dtype']})" for c in cols)
        lines.append(f"- {name} [{row_count} rows]: {col_text}")
    return "\n".join(lines)


def generate_sql_from_question(
    question: str,
    schema_tables: list[dict[str, object]] | None = None,
    gateway: AIGateway | None = None,
    provider_override: ProviderMode | None = None,
    previous_sql: str | None = None,
    error_feedback: str | None = None,
    max_rows: int = 500,
    warehouse_path: Path | None = None,
) -> tuple[GeneratedSQLOutput, LLMResponse]:
    tables = (
        schema_tables
        if schema_tables is not None
        else get_schema_overview(warehouse_path=warehouse_path)
    )
    if not tables:
        raise ValueError("No datasets are loaded in the warehouse")
    active_gateway = gateway if gateway is not None else get_gateway()
    schema_text = format_schema_for_prompt(tables)

    prompt_parts = [
        "Authorized DuckDB Schema:",
        schema_text,
        f"Row limit guideline: return at most {max_rows} rows.",
        f"Business question: {question.strip()}",
    ]
    if previous_sql and error_feedback:
        prompt_parts.extend(
            [
                "Previous SQL attempt failed validation or execution.",
                f"Previous SQL: {previous_sql}",
                f"Error: {error_feedback}",
                "Fix the SQL query so it is valid, safe, and directly answers the question.",
            ]
        )

    user_prompt = "\n\n".join(prompt_parts)
    return active_gateway.generate_structured(
        system_prompt=SYSTEM_PROMPT,
        user_prompt=user_prompt,
        response_model=GeneratedSQLOutput,
        temperature=0.0,
        max_tokens=768,
        provider_override=provider_override,
    )