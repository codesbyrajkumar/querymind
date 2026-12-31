import io
import re
import zipfile
from pathlib import Path

ALLOWED_EXTENSIONS = {".csv", ".xlsx"}
IDENTIFIER_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,62}$")
NON_IDENT_PATTERN = re.compile(r"[^a-z0-9_]+")
MAX_XLSX_UNCOMPRESSED_BYTES = 100 * 1024 * 1024
MAX_XLSX_COMPRESSION_RATIO = 50
XLSX_MAGIC_PREFIX = b"PK\x03\x04"

RESERVED_TABLE_NAMES = {
    "select",
    "table",
    "from",
    "where",
    "group",
    "order",
    "join",
    "union",
    "insert",
    "update",
    "delete",
    "drop",
    "alter",
    "create",
    "pragma",
    "schema",
    "duckdb_tables",
}


class PayloadTooLargeError(ValueError):
    pass


def validate_identifier(name: str) -> str:
    cleaned = name.strip().lower()
    if not IDENTIFIER_PATTERN.match(cleaned):
        raise ValueError(f"Invalid SQL identifier: {name!r}")
    if cleaned in RESERVED_TABLE_NAMES:
        raise ValueError(f"Reserved SQL identifier is not allowed: {name!r}")
    return cleaned


def sanitize_table_name(raw_name: str) -> str:
    stem = Path(raw_name).stem.strip().lower()
    cleaned = NON_IDENT_PATTERN.sub("_", stem).strip("_")
    cleaned = re.sub(r"_+", "_", cleaned)
    if not cleaned or cleaned[0].isdigit():
        cleaned = f"tbl_{cleaned}" if cleaned else "tbl_dataset"
    cleaned = cleaned[:63].rstrip("_")
    if cleaned in RESERVED_TABLE_NAMES:
        cleaned = f"tbl_{cleaned}"[:63]
    return validate_identifier(cleaned)


def sanitize_column_name(raw_name: object, seen: set[str]) -> str:
    base = str(raw_name).strip().lower()
    cleaned = NON_IDENT_PATTERN.sub("_", base).strip("_")
    cleaned = re.sub(r"_+", "_", cleaned)
    if not cleaned or cleaned[0].isdigit():
        cleaned = f"col_{cleaned}" if cleaned else "col_unnamed"
    cleaned = cleaned[:55].rstrip("_")
    candidate = cleaned
    counter = 2
    while candidate in seen or candidate in RESERVED_TABLE_NAMES:
        suffix = f"_{counter}"
        candidate = f"{cleaned[: 63 - len(suffix)]}{suffix}"
        counter += 1
    seen.add(candidate)
    return candidate


def _validate_xlsx_bytes(content: bytes) -> None:
    if not content.startswith(XLSX_MAGIC_PREFIX):
        raise ValueError("Uploaded .xlsx file has an invalid archive signature")
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            total_uncompressed = sum(info.file_size for info in archive.infolist())
    except zipfile.BadZipFile as exc:
        raise ValueError("Uploaded .xlsx file is corrupted") from exc
    if total_uncompressed > MAX_XLSX_UNCOMPRESSED_BYTES:
        raise PayloadTooLargeError("Excel archive exceeds maximum uncompressed size limit")
    if len(content) > 0 and total_uncompressed > len(content) * MAX_XLSX_COMPRESSION_RATIO:
        raise ValueError("Excel archive compression ratio exceeds safety threshold")


def _validate_csv_bytes(content: bytes) -> None:
    if b"\x00" in content[:4096]:
        raise ValueError("Uploaded .csv file appears to contain binary data")


def validate_upload(filename: str, content: bytes, max_bytes: int) -> tuple[str, str]:
    safe_filename = Path(filename or "").name.strip()
    if not safe_filename or "\x00" in safe_filename:
        raise ValueError("Invalid filename")
    extension = Path(safe_filename).suffix.lower()
    if extension not in ALLOWED_EXTENSIONS:
        raise ValueError("Unsupported file type; upload .csv or .xlsx files only")
    if not content:
        raise ValueError("Uploaded file is empty")
    if len(content) > max_bytes:
        raise PayloadTooLargeError(
            f"File size exceeds maximum limit of {max_bytes // (1024 * 1024)} MB"
        )
    if extension == ".xlsx":
        _validate_xlsx_bytes(content)
    else:
        _validate_csv_bytes(content)
    source_type = extension.lstrip(".")
    return safe_filename, source_type