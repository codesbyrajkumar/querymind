from typing import Literal

from pydantic import BaseModel, Field

ChartType = Literal["bar", "line", "scatter", "pie", "histogram"]


class ChartSpec(BaseModel):
    chart_type: ChartType
    title: str = Field(min_length=1, max_length=160)
    x_column: str | None = None
    y_column: str | None = None
    color_column: str | None = None
    reason: str = ""
    generated_by: Literal["deterministic", "llm"] = "deterministic"


class LLMChartCandidate(BaseModel):
    chart_type: ChartType
    title: str = Field(min_length=1, max_length=160)
    x_column: str | None = None
    y_column: str | None = None
    color_column: str | None = None
    reason: str = ""