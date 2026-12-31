import io
import json
import uuid
from pathlib import Path

import pandas as pd

from backend.app.core.config import get_settings
from backend.app.db.metadata import get_metadata_conn
from backend.app.db.warehouse import get_warehouse_read_conn, get_warehouse_write_conn
from backend.app.security.file_validator import (
    sanitize_column_name,
    sanitize_table_name,
    validate_identifier,
    validate_upload,
)
from backend.app.services.profiling import (
    build_dataset_profile,
    build_profile_from_warehouse,
    df_to_records,
    fetch_table_schema,
)


def parse_upload_to_dataframe(
    filename: str,
    content: bytes,
    max_bytes: int,
    sheet_name: str | None = None,
) -> tuple[pd.DataFrame, str, str]:
    safe_filename, source_type = validate_upload(filename, content, max_bytes)
    if source_type == "csv":
        try:
            df = pd.read_csv(io.BytesIO(content), encoding="utf-8-sig")
        except UnicodeDecodeError:
            try:
                df = pd.read_csv(io.BytesIO(content), encoding="latin-1")
            except Exception as exc:
                raise ValueError("Unable to decode CSV file") from exc
        except Exception as exc:
            raise ValueError(f"Failed to parse CSV file: {exc}") from exc
    else:
        target_sheet: str | int = sheet_name.strip() if sheet_name and sheet_name.strip() else 0
        try:
            df = pd.read_excel(io.BytesIO(content), sheet_name=target_sheet, engine="openpyxl")
        except Exception as exc:
            raise ValueError(f"Failed to parse Excel file: {exc}") from exc
    if df.empty or len(df.columns) == 0:
        raise ValueError("Uploaded dataset contains no rows or columns")
    seen: set[str] = set()
    df.columns = [sanitize_column_name(col, seen) for col in df.columns]
    return df, safe_filename, source_type


def _save_metadata(
    table_name: str,
    original_filename: str,
    source_type: str,
    row_count: int,
    size_bytes: int,
    schema: list[dict[str, object]],
    profile: list[dict[str, object]],
    metadata_path: Path | None = None,
) -> dict[str, object]:
    dataset_id = str(uuid.uuid4())
    schema_json = json.dumps(schema)
    profile_json = json.dumps(profile)
    with get_metadata_conn(metadata_path) as conn:
        conn.execute("DELETE FROM datasets WHERE table_name = ?", [table_name])
        conn.execute(
            "INSERT INTO datasets ("
            "dataset_id, table_name, original_filename, source_type, "
            "row_count, column_count, size_bytes, schema_json, profile_json"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                dataset_id,
                table_name,
                original_filename,
                source_type,
                int(row_count),
                len(schema),
                int(size_bytes),
                schema_json,
                profile_json,
            ],
        )
        created_at = conn.execute(
            "SELECT CAST(created_at AS VARCHAR) FROM datasets WHERE dataset_id = ?",
            [dataset_id],
        ).fetchone()[0]
        conn.execute("CHECKPOINT")
    return {
        "dataset_id": dataset_id,
        "table_name": table_name,
        "original_filename": original_filename,
        "source_type": source_type,
        "row_count": int(row_count),
        "column_count": len(schema),
        "size_bytes": int(size_bytes),
        "created_at": str(created_at),
        "columns": schema,
        "profile": profile,
    }


def ingest_dataframe(
    df: pd.DataFrame,
    table_name: str,
    original_filename: str,
    source_type: str,
    size_bytes: int,
    warehouse_path: Path | None = None,
    metadata_path: Path | None = None,
) -> dict[str, object]:
    safe_table = validate_identifier(table_name)
    profile = build_dataset_profile(df)
    with get_warehouse_write_conn(warehouse_path) as conn:
        conn.register("_incoming_df", df)
        try:
            conn.execute(
                f'CREATE OR REPLACE TABLE "{safe_table}" AS SELECT * FROM _incoming_df'
            )
            schema = fetch_table_schema(conn, safe_table)
            row_count = int(conn.execute(f'SELECT COUNT(*) FROM "{safe_table}"').fetchone()[0])
            conn.execute("CHECKPOINT")
        finally:
            conn.unregister("_incoming_df")
    return _save_metadata(
        table_name=safe_table,
        original_filename=original_filename,
        source_type=source_type,
        row_count=row_count,
        size_bytes=size_bytes,
        schema=schema,
        profile=profile,
        metadata_path=metadata_path,
    )


def ingest_uploaded_file(
    filename: str,
    content: bytes,
    table_name_override: str | None = None,
    sheet_name: str | None = None,
    warehouse_path: Path | None = None,
    metadata_path: Path | None = None,
) -> dict[str, object]:
    settings = get_settings()
    df, safe_filename, source_type = parse_upload_to_dataframe(
        filename=filename,
        content=content,
        max_bytes=settings.max_upload_bytes,
        sheet_name=sheet_name,
    )
    target_table = (
        sanitize_table_name(table_name_override)
        if table_name_override and table_name_override.strip()
        else sanitize_table_name(safe_filename)
    )
    return ingest_dataframe(
        df=df,
        table_name=target_table,
        original_filename=safe_filename,
        source_type=source_type,
        size_bytes=len(content),
        warehouse_path=warehouse_path,
        metadata_path=metadata_path,
    )


def list_datasets(metadata_path: Path | None = None) -> list[dict[str, object]]:
    with get_metadata_conn(metadata_path) as conn:
        rows = conn.execute(
            "SELECT dataset_id, table_name, original_filename, source_type, "
            "row_count, column_count, size_bytes, CAST(created_at AS VARCHAR) "
            "FROM datasets ORDER BY created_at DESC, table_name ASC"
        ).fetchall()
    return [
        {
            "dataset_id": str(row[0]),
            "table_name": str(row[1]),
            "original_filename": str(row[2]),
            "source_type": str(row[3]),
            "row_count": int(row[4]),
            "column_count": int(row[5]),
            "size_bytes": int(row[6]),
            "created_at": str(row[7]),
        }
        for row in rows
    ]


def get_dataset_detail(
    table_name: str,
    metadata_path: Path | None = None,
) -> dict[str, object]:
    safe_table = validate_identifier(table_name)
    with get_metadata_conn(metadata_path) as conn:
        row = conn.execute(
            "SELECT dataset_id, table_name, original_filename, source_type, "
            "row_count, column_count, size_bytes, schema_json, profile_json, "
            "CAST(created_at AS VARCHAR) "
            "FROM datasets WHERE table_name = ?",
            [safe_table],
        ).fetchone()
    if row is None:
        raise KeyError(safe_table)
    return {
        "dataset_id": str(row[0]),
        "table_name": str(row[1]),
        "original_filename": str(row[2]),
        "source_type": str(row[3]),
        "row_count": int(row[4]),
        "column_count": int(row[5]),
        "size_bytes": int(row[6]),
        "columns": json.loads(row[7]),
        "profile": json.loads(row[8]),
        "created_at": str(row[9]),
    }


def preview_dataset(
    table_name: str,
    limit: int = 25,
    warehouse_path: Path | None = None,
) -> dict[str, object]:
    safe_table = validate_identifier(table_name)
    bounded_limit = max(1, min(int(limit), 200))
    with get_warehouse_read_conn(warehouse_path) as conn:
        available = {
            row[0]
            for row in conn.execute(
                "SELECT table_name FROM information_schema.tables WHERE table_schema = 'main'"
            ).fetchall()
        }
        if safe_table not in available:
            raise KeyError(safe_table)
        df = conn.execute(
            f'SELECT * FROM "{safe_table}" LIMIT ?',
            [bounded_limit],
        ).df()
    return {
        "table_name": safe_table,
        "columns": [str(col) for col in df.columns],
        "rows": df_to_records(df),
        "row_count": len(df),
    }


def delete_dataset(
    table_name: str,
    warehouse_path: Path | None = None,
    metadata_path: Path | None = None,
) -> bool:
    safe_table = validate_identifier(table_name)
    dropped = False
    with get_warehouse_write_conn(warehouse_path) as conn:
        exists = conn.execute(
            "SELECT COUNT(*) FROM information_schema.tables "
            "WHERE table_schema = 'main' AND table_name = ?",
            [safe_table],
        ).fetchone()[0]
        if exists:
            conn.execute(f'DROP TABLE IF EXISTS "{safe_table}"')
            conn.execute("CHECKPOINT")
            dropped = True
    with get_metadata_conn(metadata_path) as conn:
        meta_exists = conn.execute(
            "SELECT COUNT(*) FROM datasets WHERE table_name = ?",
            [safe_table],
        ).fetchone()[0]
        if meta_exists:
            conn.execute("DELETE FROM datasets WHERE table_name = ?", [safe_table])
            conn.execute("CHECKPOINT")
            dropped = True
    return dropped


def register_existing_warehouse_tables(
    warehouse_path: Path | None = None,
    metadata_path: Path | None = None,
) -> list[str]:
    with get_warehouse_read_conn(warehouse_path) as conn:
        warehouse_tables = [
            str(row[0])
            for row in conn.execute(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = 'main' ORDER BY table_name"
            ).fetchall()
        ]
    with get_metadata_conn(metadata_path) as conn:
        existing_meta = {
            str(row[0])
            for row in conn.execute("SELECT table_name FROM datasets").fetchall()
        }
    registered: list[str] = []
    for table in warehouse_tables:
        if table in existing_meta:
            continue
        row_count, schema, profile = build_profile_from_warehouse(table, warehouse_path)
        _save_metadata(
            table_name=table,
            original_filename=f"{table}.duckdb",
            source_type="warehouse",
            row_count=row_count,
            size_bytes=0,
            schema=schema,
            profile=profile,
            metadata_path=metadata_path,
        )
        registered.append(table)
    return registered


def get_schema_overview(
    warehouse_path: Path | None = None,
) -> list[dict[str, object]]:
    tables_info: list[dict[str, object]] = []
    with get_warehouse_read_conn(warehouse_path) as conn:
        table_names = [
            str(row[0])
            for row in conn.execute(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = 'main' ORDER BY table_name"
            ).fetchall()
        ]
        for table in table_names:
            safe_table = validate_identifier(table)
            columns = fetch_table_schema(conn, safe_table)
            row_count = int(conn.execute(f'SELECT COUNT(*) FROM "{safe_table}"').fetchone()[0])
            tables_info.append(
                {
                    "table_name": safe_table,
                    "row_count": row_count,
                    "columns": columns,
                }
            )
    return tables_info