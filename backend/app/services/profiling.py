import datetime
import decimal
import math
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

from backend.app.db.warehouse import get_warehouse_read_conn
from backend.app.security.file_validator import validate_identifier

MAX_PROFILE_ROWS = 100000
TOP_VALUES_LIMIT = 5


def json_safe_value(value: object) -> object:
    if value is None:
        return None
    if isinstance(value, bool | np.bool_):
        return bool(value)
    if isinstance(value, float | np.floating):
        casted = float(value)
        return round(casted, 4) if math.isfinite(casted) else None
    if isinstance(value, int | np.integer):
        return int(value)
    if isinstance(value, decimal.Decimal):
        casted = float(value)
        return round(casted, 4) if math.isfinite(casted) else None
    if isinstance(value, pd.Timestamp):
        if pd.isna(value):
            return None
        return value.isoformat()
    if isinstance(value, datetime.datetime | datetime.date):
        return value.isoformat()
    if isinstance(value, str):
        return value
    try:
        if pd.isna(value):
            return None
    except TypeError:
        pass
    return str(value)


def df_to_records(df: pd.DataFrame) -> list[dict[str, object]]:
    records: list[dict[str, object]] = []
    columns = list(df.columns)
    for row in df.itertuples(index=False, name=None):
        records.append({col: json_safe_value(val) for col, val in zip(columns, row, strict=True)})
    return records


def _safe_float(value: object) -> float | None:
    if value is None:
        return None
    try:
        casted = float(value)
    except (TypeError, ValueError):
        return None
    return round(casted, 4) if math.isfinite(casted) else None


def build_dataset_profile(df: pd.DataFrame) -> list[dict[str, object]]:
    total_rows = len(df)
    profiles: list[dict[str, object]] = []
    for col in df.columns:
        series = df[col]
        non_null = series.dropna()
        non_null_count = int(non_null.shape[0])
        null_count = int(total_rows - non_null_count)
        null_pct = round((null_count / total_rows) * 100.0, 2) if total_rows > 0 else 0.0
        distinct_count = int(non_null.nunique(dropna=True))
        entry: dict[str, object] = {
            "name": str(col),
            "dtype": str(series.dtype),
            "non_null_count": non_null_count,
            "null_count": null_count,
            "null_pct": null_pct,
            "distinct_count": distinct_count,
            "min_value": None,
            "max_value": None,
            "mean_value": None,
            "std_value": None,
            "median_value": None,
            "top_values": [],
        }
        if not non_null.empty:
            if pd.api.types.is_bool_dtype(series):
                counts = non_null.astype(str).value_counts().head(TOP_VALUES_LIMIT)
                entry["top_values"] = [
                    {"value": str(idx), "count": int(cnt)} for idx, cnt in counts.items()
                ]
            elif pd.api.types.is_numeric_dtype(series):
                entry["min_value"] = json_safe_value(non_null.min())
                entry["max_value"] = json_safe_value(non_null.max())
                entry["mean_value"] = _safe_float(non_null.mean())
                entry["std_value"] = (
                    _safe_float(non_null.std(ddof=1)) if non_null_count > 1 else 0.0
                )
                entry["median_value"] = _safe_float(non_null.median())
            elif pd.api.types.is_datetime64_any_dtype(series):
                entry["min_value"] = json_safe_value(non_null.min())
                entry["max_value"] = json_safe_value(non_null.max())
            else:
                counts = non_null.astype(str).value_counts().head(TOP_VALUES_LIMIT)
                entry["top_values"] = [
                    {"value": str(idx)[:80], "count": int(cnt)} for idx, cnt in counts.items()
                ]
        profiles.append(entry)
    return profiles


def fetch_table_schema(
    conn: duckdb.DuckDBPyConnection,
    table_name: str,
) -> list[dict[str, object]]:
    safe_name = validate_identifier(table_name)
    rows = conn.execute(
        "SELECT column_name, data_type, is_nullable "
        "FROM information_schema.columns "
        "WHERE table_schema = 'main' AND table_name = ? "
        "ORDER BY ordinal_position",
        [safe_name],
    ).fetchall()
    return [
        {
            "name": str(row[0]),
            "dtype": str(row[1]),
            "nullable": str(row[2]).upper() != "NO",
        }
        for row in rows
    ]


def discover_table_schema(
    table_name: str,
    db_path: Path | None = None,
) -> list[dict[str, object]]:
    with get_warehouse_read_conn(db_path) as conn:
        return fetch_table_schema(conn, table_name)


def build_profile_from_warehouse(
    table_name: str,
    db_path: Path | None = None,
) -> tuple[int, list[dict[str, object]], list[dict[str, object]]]:
    safe_name = validate_identifier(table_name)
    with get_warehouse_read_conn(db_path) as conn:
        schema = fetch_table_schema(conn, safe_name)
        if not schema:
            raise KeyError(safe_name)
        row_count = int(conn.execute(f'SELECT COUNT(*) FROM "{safe_name}"').fetchone()[0])
        sample_df = conn.execute(
            f'SELECT * FROM "{safe_name}" LIMIT ?',
            [MAX_PROFILE_ROWS],
        ).df()
    profile = build_dataset_profile(sample_df)
    return row_count, schema, profile