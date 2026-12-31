from typing import Literal

from pydantic import BaseModel, Field


class ColumnSchema(BaseModel):
    name: str
    dtype: str
    nullable: bool = True


class TopValue(BaseModel):
    value: str
    count: int


class ColumnProfile(BaseModel):
    name: str
    dtype: str
    non_null_count: int
    null_count: int
    null_pct: float
    distinct_count: int
    min_value: str | float | int | None = None
    max_value: str | float | int | None = None
    mean_value: float | None = None
    std_value: float | None = None
    median_value: float | None = None
    top_values: list[TopValue] = Field(default_factory=list)


class DatasetSummary(BaseModel):
    dataset_id: str
    table_name: str
    original_filename: str
    source_type: str
    row_count: int
    column_count: int
    size_bytes: int
    created_at: str


class DatasetDetail(DatasetSummary):
    columns: list[ColumnSchema]
    profile: list[ColumnProfile]


class DatasetPreview(BaseModel):
    table_name: str
    columns: list[str]
    rows: list[dict[str, object]]
    row_count: int


class DatasetUploadResponse(BaseModel):
    dataset: DatasetDetail
    message: str


class DatasetDeleteResponse(BaseModel):
    table_name: str
    deleted: bool
    message: str


class DatasetSyncResponse(BaseModel):
    registered_tables: list[str]
    total_tables: int


class SchemaOverviewTable(BaseModel):
    table_name: str
    row_count: int
    columns: list[ColumnSchema]


class SchemaOverviewResponse(BaseModel):
    tables: list[SchemaOverviewTable]


class SQLValidateRequest(BaseModel):
    sql_query: str = Field(min_length=1)
    max_rows: int | None = Field(default=None, ge=1, le=5000)


class SQLValidateResponse(BaseModel):
    valid: bool
    normalized_sql: str | None = None
    tables_used: list[str] = Field(default_factory=list)
    applied_limit: int | None = None
    was_limit_capped: bool = False
    error_message: str | None = None
    rule: str | None = None


class SQLExecuteRequest(BaseModel):
    sql_query: str = Field(min_length=1)
    max_rows: int | None = Field(default=None, ge=1, le=5000)


class SQLExecuteResponse(BaseModel):
    query_id: str
    normalized_sql: str
    tables_used: list[str]
    columns: list[str]
    rows: list[dict[str, object]]
    row_count: int
    truncated: bool
    latency_ms: float
    applied_limit: int


class NLToSQLRequest(BaseModel):
    question: str = Field(min_length=3, max_length=1000)
    max_rows: int | None = Field(default=None, ge=1, le=5000)
    provider: Literal["gemini", "groq", "manual"] | None = None


class NLToSQLResponse(BaseModel):
    question: str
    sql_query: str
    normalized_sql: str
    explanation: str
    tables_used: list[str]
    confidence: float
    provider: str
    model: str
    llm_latency_ms: float
    query_id: str
    columns: list[str]
    rows: list[dict[str, object]]
    row_count: int
    truncated: bool
    execution_latency_ms: float


class QueryHistoryItem(BaseModel):
    query_id: str
    source: str
    question: str | None = None
    sql_query: str
    status: str
    row_count: int
    latency_ms: float
    provider: str | None = None
    model: str | None = None
    error_message: str | None = None
    created_at: str


class QueryHistoryMetrics(BaseModel):
    total_queries: int
    successful_queries: int
    rejected_queries: int
    failed_queries: int
    avg_latency_ms: float


class QueryHistoryResponse(BaseModel):
    metrics: QueryHistoryMetrics
    items: list[QueryHistoryItem]