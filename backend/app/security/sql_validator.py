from dataclasses import dataclass

import sqlglot
from sqlglot import exp
from sqlglot.tokens import TokenType

MAX_SQL_LENGTH = 10000

FORBIDDEN_EXPRESSION_NAMES = (
    "Insert",
    "Update",
    "Delete",
    "Merge",
    "Create",
    "Drop",
    "Alter",
    "AlterColumn",
    "AlterRename",
    "TruncateTable",
    "Command",
    "Pragma",
    "Attach",
    "Detach",
    "Copy",
    "LoadData",
    "Set",
    "Use",
    "Grant",
    "Revoke",
    "Commit",
    "Rollback",
    "Transaction",
    "Cache",
    "Into",
    "Export",
    "Import",
    "Install",
    "Describe",
    "Explain",
    "Show",
    "Call",
    "Execute",
    "ReadCSV",
    "ReadParquet",
    "ReadJSON",
    "Glob",
)

FORBIDDEN_EXPRESSIONS = tuple(
    getattr(exp, name) for name in FORBIDDEN_EXPRESSION_NAMES if hasattr(exp, name)
)

BLOCKED_FUNCTIONS = {
    "read_csv",
    "read_csv_auto",
    "read_parquet",
    "parquet_scan",
    "read_json",
    "read_json_auto",
    "read_json_objects",
    "read_ndjson",
    "read_ndjson_auto",
    "read_text",
    "read_blob",
    "glob",
    "http_get",
    "http_post",
    "postgres_scan",
    "sqlite_scan",
    "mysql_scan",
    "iceberg_scan",
    "delta_scan",
    "st_read",
    "csv_scan",
    "excel_scan",
    "sniff_csv",
    "system",
    "getenv",
    "shell",
    "exec",
    "eval",
    "duckdb_settings",
    "duckdb_secrets",
    "duckdb_extensions",
    "duckdb_databases",
    "duckdb_tables",
    "duckdb_columns",
    "duckdb_schemas",
    "duckdb_functions",
    "duckdb_memory",
    "duckdb_temporary_files",
    "pragma_database_list",
    "pragma_table_info",
    "pragma_version",
    "current_setting",
    "set_config",
    "query",
    "query_table",
    "write_csv",
    "copy_to",
    "load_extension",
    "install_extension",
    "sleep",
    "repeat",
    "range",
    "generate_series",
}

ALLOWED_ANONYMOUS_FUNCTIONS = {
    "strftime",
    "strptime",
    "date_trunc",
    "date_part",
    "datediff",
    "date_diff",
    "epoch",
    "epoch_ms",
    "stddev_samp",
    "stddev_pop",
    "var_samp",
    "var_pop",
    "median",
    "percentile_cont",
    "approx_count_distinct",
    "regexp_matches",
    "contains",
    "starts_with",
    "ends_with",
    "printf",
    "list_agg",
    "string_agg",
    "mode",
    "corr",
    "covar_samp",
    "round",
    "abs",
    "ceil",
    "ceiling",
    "floor",
    "sqrt",
    "power",
    "pow",
    "log",
    "ln",
    "exp",
    "coalesce",
    "nullif",
    "ifnull",
    "try_cast",
    "year",
    "month",
    "day",
    "quarter",
    "week",
    "dayofweek",
    "current_date",
    "today",
    "lag",
    "lead",
    "rank",
    "dense_rank",
    "row_number",
    "ntile",
    "percent_rank",
    "cume_dist",
    "first_value",
    "last_value",
    "min_by",
    "max_by",
    "bool_and",
    "bool_or",
    "any_value",
    "greatest",
    "least",
    "trim",
    "ltrim",
    "rtrim",
    "length",
    "substr",
    "substring",
    "replace",
    "lower",
    "upper",
    "concat",
    "concat_ws",
    "split_part",
}


class SQLValidationError(ValueError):
    def __init__(self, message: str, rule: str = "sql_policy") -> None:
        super().__init__(message)
        self.rule = rule


@dataclass(frozen=True)
class ValidatedSQL:
    original_sql: str
    normalized_sql: str
    bounded_sql: str
    tables_used: list[str]
    applied_limit: int
    was_limit_capped: bool


def _normalize_allowlist(schema_allowlist: dict[str, set[str]]) -> dict[str, set[str]]:
    normalized: dict[str, set[str]] = {}
    for table, columns in schema_allowlist.items():
        t_name = table.strip().lower()
        normalized[t_name] = {col.strip().lower() for col in columns}
    return normalized


def _reject_extra_semicolons(raw_sql: str) -> None:
    try:
        tokens = sqlglot.tokenize(raw_sql, read="duckdb")
    except sqlglot.errors.TokenError as exc:
        raise SQLValidationError(f"SQL syntax error: {exc}", rule="syntax_error") from exc
    semicolon_positions = [
        idx for idx, token in enumerate(tokens) if token.token_type == TokenType.SEMICOLON
    ]
    if len(semicolon_positions) > 1:
        raise SQLValidationError(
            "Only a single SQL SELECT statement is permitted",
            rule="multi_statement",
        )
    if semicolon_positions and semicolon_positions[0] != len(tokens) - 1:
        raise SQLValidationError(
            "Only a single SQL SELECT statement is permitted",
            rule="multi_statement",
        )


def _extract_limit_value(parsed: exp.Expression) -> int | None:
    limit_expr = parsed.args.get("limit")
    if limit_expr is None:
        return None
    expr_node = limit_expr.expression
    if isinstance(expr_node, exp.Literal) and expr_node.is_int:
        try:
            return int(expr_node.this)
        except ValueError:
            return None
    return None


def _func_names(node: exp.Func) -> set[str]:
    names: set[str] = set()
    key = getattr(node, "key", None)
    if isinstance(key, str) and key:
        names.add(key.lower())
    if isinstance(node, exp.Anonymous) and node.name:
        names.add(node.name.lower())
    try:
        sql_name = node.sql_name()
        if isinstance(sql_name, str) and sql_name:
            names.add(sql_name.lower())
    except Exception:
        pass
    return names


def _validate_ast_nodes(parsed: exp.Expression) -> None:
    for node in parsed.walk():
        if isinstance(node, FORBIDDEN_EXPRESSIONS):
            raise SQLValidationError(
                f"Disallowed SQL operation: {type(node).__name__}",
                rule="forbidden_operation",
            )
        if isinstance(node, exp.With) and node.args.get("recursive"):
            raise SQLValidationError(
                "Recursive CTEs are not permitted",
                rule="recursive_cte",
            )
        if isinstance(node, exp.Func):
            names = _func_names(node)
            blocked = names & BLOCKED_FUNCTIONS
            if blocked:
                bad_name = sorted(blocked)[0]
                raise SQLValidationError(
                    f"SQL function '{bad_name}' is blocked by security policy",
                    rule="blocked_function",
                )
            if isinstance(node, exp.Anonymous):
                anon_name = node.name.lower()
                if anon_name not in ALLOWED_ANONYMOUS_FUNCTIONS:
                    raise SQLValidationError(
                        f"SQL function '{anon_name}' is not in the allowed list",
                        rule="unapproved_function",
                    )


def _validate_tables_and_columns(
    parsed: exp.Expression,
    allowlist: dict[str, set[str]],
) -> list[str]:
    cte_names: set[str] = set()
    for cte in parsed.find_all(exp.CTE):
        alias = cte.alias_or_name.strip().lower()
        if alias:
            cte_names.add(alias)

    subquery_aliases: set[str] = set()
    for sq in parsed.find_all(exp.Subquery):
        alias = sq.alias_or_name.strip().lower()
        if alias:
            subquery_aliases.add(alias)

    output_aliases: set[str] = set()
    for alias_node in parsed.find_all(exp.Alias):
        alias_name = alias_node.alias.strip().lower()
        if alias_name:
            output_aliases.add(alias_name)

    table_aliases: dict[str, set[str]] = {}
    referenced_tables: set[str] = set()

    for table in parsed.find_all(exp.Table):
        if not isinstance(table.this, exp.Identifier):
            raise SQLValidationError(
                "Only direct table references are allowed; file paths and functions are rejected",
                rule="invalid_table_expression",
            )
        catalog = table.catalog.strip().lower()
        db_name = table.db.strip().lower()
        if catalog or (db_name and db_name != "main"):
            raise SQLValidationError(
                "Cross-database or system schema references are not permitted",
                rule="unauthorized_schema",
            )
        raw_name = table.name.strip().lower()
        if not raw_name:
            raise SQLValidationError(
                "Empty or invalid table reference",
                rule="invalid_table_expression",
            )
        if raw_name in cte_names and not db_name:
            continue
        if raw_name not in allowlist:
            raise SQLValidationError(
                f"Unauthorized table reference: '{raw_name}'",
                rule="unauthorized_table",
            )
        referenced_tables.add(raw_name)
        table_aliases.setdefault(raw_name, set()).add(raw_name)
        alias = table.alias.strip().lower()
        if alias:
            table_aliases.setdefault(alias, set()).add(raw_name)

    allowed_unqualified: set[str] = set()
    for t_name in referenced_tables:
        allowed_unqualified |= allowlist[t_name]

    derived_qualifiers = cte_names | subquery_aliases

    for col in parsed.find_all(exp.Column):
        col_name = col.name.strip().lower()
        if not col_name:
            continue
        qualifier = col.table.strip().lower()
        if qualifier:
            if qualifier in derived_qualifiers:
                if col_name not in allowed_unqualified and col_name not in output_aliases:
                    raise SQLValidationError(
                        f"Unauthorized column reference: '{qualifier}.{col_name}'",
                        rule="unauthorized_column",
                    )
                continue
            mapped_tables = table_aliases.get(qualifier)
            if not mapped_tables:
                raise SQLValidationError(
                    f"Unknown or unauthorized table alias: '{qualifier}'",
                    rule="unauthorized_table",
                )
            if not any(col_name in allowlist[t_name] for t_name in mapped_tables):
                raise SQLValidationError(
                    f"Unauthorized column '{col_name}' on table alias '{qualifier}'",
                    rule="unauthorized_column",
                )
        else:
            if col_name not in allowed_unqualified and col_name not in output_aliases:
                raise SQLValidationError(
                    f"Unauthorized or unknown column reference: '{col_name}'",
                    rule="unauthorized_column",
                )

    return sorted(referenced_tables)


def validate_sql(
    raw_sql: str,
    schema_allowlist: dict[str, set[str]],
    max_rows: int = 500,
) -> ValidatedSQL:
    if not isinstance(raw_sql, str) or not raw_sql.strip():
        raise SQLValidationError("SQL query must not be empty", rule="empty_query")
    if "\x00" in raw_sql:
        raise SQLValidationError("SQL query contains invalid null bytes", rule="null_byte")
    if len(raw_sql) > MAX_SQL_LENGTH:
        raise SQLValidationError(
            f"SQL query exceeds maximum length of {MAX_SQL_LENGTH} characters",
            rule="query_too_long",
        )

    _reject_extra_semicolons(raw_sql)

    cleaned = raw_sql.strip()
    if cleaned.endswith(";"):
        cleaned = cleaned[:-1].strip()
    if not cleaned:
        raise SQLValidationError("SQL query must not be empty", rule="empty_query")

    try:
        statements = sqlglot.parse(cleaned, read="duckdb")
    except sqlglot.errors.ParseError as exc:
        raise SQLValidationError(f"SQL syntax error: {exc}", rule="syntax_error") from exc

    if len(statements) != 1 or statements[0] is None:
        raise SQLValidationError(
            "Only a single SQL SELECT statement is permitted",
            rule="multi_statement",
        )

    parsed = statements[0]
    if not isinstance(parsed, exp.Select | exp.SetOperation):
        raise SQLValidationError(
            f"Only SELECT queries are permitted (received {type(parsed).__name__})",
            rule="select_only",
        )

    _validate_ast_nodes(parsed)
    allowlist = _normalize_allowlist(schema_allowlist)
    tables_used = _validate_tables_and_columns(parsed, allowlist)

    normalized_sql = parsed.sql(dialect="duckdb")
    existing_limit = _extract_limit_value(parsed)
    bounded_max = max(1, min(int(max_rows), 5000))
    was_capped = False
    applied_limit = bounded_max

    if existing_limit is not None:
        if existing_limit > bounded_max:
            was_capped = True
            applied_limit = bounded_max
        else:
            applied_limit = max(0, existing_limit)

    fetch_cap = applied_limit + 1
    bounded_sql = f"SELECT * FROM ({normalized_sql}) AS _qm_result LIMIT {fetch_cap}"

    return ValidatedSQL(
        original_sql=raw_sql,
        normalized_sql=normalized_sql,
        bounded_sql=bounded_sql,
        tables_used=tables_used,
        applied_limit=applied_limit,
        was_limit_capped=was_capped,
    )