# QueryMind Benchmark Report

## Environment

- **Platform:** `Linux-6.18.58.1-microsoft-standard-WSL2-x86_64-with-glibc2.41`
- **Python:** `3.12.16`
- **Iterations per Query:** 10
- **Warehouse DB Size:** 2.51 MB
- **Metadata DB Size:** 3.76 MB
- **Process RSS Memory:** 200.75 MB
- **Peak RSS Memory:** 204.15 MB

## CSV Ingestion (`orders.csv`)

| Rows | File Size (KB) | Runs | Min (ms) | P50 (ms) | P95 (ms) | Mean (ms) | Max (ms) |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 10000 | 974.4 | 3 | 178.42 | 212.09 | 215.34 | 202.07 | 215.70 |

## SQL Validation (`sqlglot` AST + Schema Allowlist)

| Query | Min (ms) | P50 (ms) | P95 (ms) | Mean (ms) | Max (ms) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| regional_sales | 35.71 | 43.18 | 109.40 | 56.20 | 124.86 |
| top_products | 39.71 | 44.95 | 51.41 | 45.63 | 52.97 |
| monthly_profit | 39.25 | 41.95 | 46.59 | 42.38 | 48.52 |
| outstanding_customers | 38.88 | 42.41 | 49.36 | 43.57 | 49.91 |

## Read-Only DuckDB Execution (Includes Validation)

| Query | Rows | Min (ms) | P50 (ms) | P95 (ms) | Mean (ms) | Max (ms) |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| regional_sales | 5 | 29.53 | 39.68 | 52.64 | 40.07 | 59.54 |
| top_products | 10 | 37.13 | 40.47 | 50.48 | 42.46 | 52.42 |
| monthly_profit | 24 | 32.06 | 35.27 | 37.71 | 35.48 | 37.74 |
| outstanding_customers | 10 | 34.35 | 41.62 | 50.64 | 41.90 | 55.27 |

## Deterministic Stats + Chart Selection

| Query | Min (ms) | P50 (ms) | P95 (ms) | Mean (ms) | Max (ms) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| regional_sales | 0.58 | 0.80 | 1.31 | 0.87 | 1.35 |
| top_products | 0.28 | 0.39 | 0.57 | 0.41 | 0.58 |
| monthly_profit | 0.31 | 0.34 | 0.47 | 0.37 | 0.47 |
| outstanding_customers | 0.26 | 0.30 | 0.46 | 0.32 | 0.56 |

## Notes

- All numbers above are measured locally with zero external LLM API calls.
- End-to-end AI latency depends on network RTT and provider load; measure live runs with `uv run python -m scripts.run_eval --mode live`.
