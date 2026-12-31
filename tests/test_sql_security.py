from pathlib import Path

import duckdb
import pytest

from backend.app.db.warehouse import get_warehouse_read_conn
from backend.app.security.sql_validator import SQLValidationError, validate_sql
from backend.app.services.history import get_query_metrics, list_query_history
from backend.app.services.sql_executor import execute_readonly_sql

TEST_SCHEMA = {
    "customers": {"customer_id", "customer_name", "segment", "region", "credit_limit"},
    "orders": {
        "order_id",
        "customer_id",
        "order_month",
        "region",
        "status",
        "net_amount",
        "profit",
    },
}


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT customer_name, region FROM customers",
        "SELECT region, SUM(net_amount) AS rev FROM orders WHERE status = 'Completed' "
        "GROUP BY region ORDER BY rev DESC",
        "WITH monthly AS (SELECT order_month, SUM(profit) AS p FROM orders "
        "GROUP BY order_month) SELECT order_month, p, "
        "LAG(p) OVER (ORDER BY order_month) AS prev_p FROM monthly",
        "SELECT c.customer_name, ROUND(SUM(o.profit), 2) AS total_profit "
        "FROM orders o JOIN customers c ON o.customer_id = c.customer_id "
        "GROUP BY c.customer_name ORDER BY total_profit DESC;",
        "SELECT region FROM customers UNION SELECT region FROM orders",
    ],
)
def test_valid_select_queries_pass(sql: str) -> None:
    result = validate_sql(sql, TEST_SCHEMA, max_rows=100)
    assert result.normalized_sql
    assert result.applied_limit == 100
    assert "LIMIT 101" in result.bounded_sql


@pytest.mark.parametrize(
    "malicious_sql",
    [
        "",
        "INSERT INTO customers VALUES ('x', 'y', 'z', 'w', 1)",
        "UPDATE orders SET profit = 0",
        "DELETE FROM orders WHERE order_id = 'ORD-00001'",
        "DROP TABLE orders",
        "ALTER TABLE orders ADD COLUMN hack VARCHAR",
        "CREATE TABLE pwned AS SELECT * FROM orders",
        "TRUNCATE TABLE orders",
        "ATTACH '/tmp/evil.duckdb' AS evil",
        "DETACH orders",
        "COPY orders TO '/tmp/out.csv'",
        "INSTALL httpfs",
        "LOAD httpfs",
        "PRAGMA database_list",
        "SET threads = 1",
        "SELECT * INTO stolen FROM orders",
        "SELECT * FROM orders; DROP TABLE customers",
        "SELECT * FROM orders; ;",
        "SELECT * FROM secret_table",
        "SELECT password_hash FROM customers",
        "SELECT credit_limit FROM orders",
        "SELECT o.credit_limit FROM orders o",
        "SELECT * FROM read_csv_auto('/etc/hostname')",
        "SELECT * FROM read_parquet('/tmp/data.parquet')",
        "SELECT * FROM glob('/etc/*')",
        "SELECT * FROM '/etc/hostname'",
        "SELECT * FROM duckdb_tables()",
        "SELECT * FROM information_schema.tables",
        "WITH RECURSIVE r(n) AS (SELECT 1 UNION ALL SELECT n+1 FROM r) SELECT * FROM r",
        "SELECT repeat('a', 1000000) FROM orders",
        "SELECT custom_evil_fn(region) FROM orders",
    ],
)
def test_unsafe_sql_rejected(malicious_sql: str) -> None:
    with pytest.raises(SQLValidationError):
        validate_sql(malicious_sql, TEST_SCHEMA, max_rows=100)


def test_limit_capping_sets_flag() -> None:
    result = validate_sql("SELECT * FROM orders LIMIT 5000", TEST_SCHEMA, max_rows=50)
    assert result.applied_limit == 50
    assert result.was_limit_capped is True
    assert "LIMIT 51" in result.bounded_sql


def test_readonly_execution_and_history_logging(isolated_dbs: tuple[Path, Path]) -> None:
    warehouse_path, metadata_path = isolated_dbs
    res = execute_readonly_sql(
        raw_sql="SELECT region, SUM(profit) AS total_profit FROM orders "
        "WHERE status IN ('Completed', 'Pending') GROUP BY region ORDER BY total_profit DESC",
        source="manual",
        max_rows=1,
        warehouse_path=warehouse_path,
        metadata_path=metadata_path,
    )
    assert res.row_count == 1
    assert res.truncated is True
    assert res.columns == ["region", "total_profit"]
    assert res.rows[0]["region"] == "North"

    with pytest.raises(SQLValidationError):
        execute_readonly_sql(
            raw_sql="DROP TABLE orders",
            source="manual",
            warehouse_path=warehouse_path,
            metadata_path=metadata_path,
        )

    history = list_query_history(limit=10, metadata_path=metadata_path)
    metrics = get_query_metrics(metadata_path=metadata_path)
    assert len(history) == 2
    assert metrics["successful_queries"] == 1
    assert metrics["rejected_queries"] == 1


def test_duckdb_engine_blocks_write_and_external_access(isolated_dbs: tuple[Path, Path]) -> None:
    warehouse_path, _ = isolated_dbs
    with get_warehouse_read_conn(warehouse_path) as conn:
        with pytest.raises(duckdb.InvalidInputException):
            conn.execute("DELETE FROM orders")
        with pytest.raises(duckdb.PermissionException):
            conn.execute("SELECT * FROM read_csv_auto('/etc/hostname')")