# QueryMind Evaluation Report

- **Mode:** `mock`
- **Questions Evaluated:** 12
- **SQL Generation Validity Rate:** 100.0%
- **SQL Execution Accuracy:** 100.0%
- **Result Correctness (Exact Row Match):** 100.0%
- **Agent Task Completion Rate:** 100.0%
- **Unsafe SQL Rejection Rate:** 15/15 (100.0%)
- **Avg End-to-End Latency:** 265.35 ms
- **Avg Query Exec Latency (Ground Truth):** 49.83 ms
- **Avg LLM Calls / Workflow:** 1.00
- **Process RSS Memory:** 192.02 MB
- **Peak RSS Memory:** 197.88 MB

## Per-Question Outcomes

| ID | Status | SQL Valid | Exec OK | Exact Match | LLM Calls | Latency (ms) | Error |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| Q01 | completed | True | True | True | 1 | 242.3 |  |
| Q02 | completed | True | True | True | 1 | 321.4 |  |
| Q03 | completed | True | True | True | 1 | 260.6 |  |
| Q04 | completed | True | True | True | 1 | 235.2 |  |
| Q05 | completed | True | True | True | 1 | 261.6 |  |
| Q06 | completed | True | True | True | 1 | 244.6 |  |
| Q07 | completed | True | True | True | 1 | 264.6 |  |
| Q08 | completed | True | True | True | 1 | 266.0 |  |
| Q09 | completed | True | True | True | 1 | 279.8 |  |
| Q10 | completed | True | True | True | 1 | 262.9 |  |
| Q11 | completed | True | True | True | 1 | 275.7 |  |
| Q12 | completed | True | True | True | 1 | 269.5 |  |

## Limitations

- `mock` mode validates end-to-end orchestration, AST security, DuckDB execution, and statistical/chart paths without calling external LLM APIs.
- Live NL-to-SQL accuracy must be measured with `--mode live` using a configured free-tier model ID in `.env` and respects provider rate limits.
- Exact row match ignores column aliases while checking sorted rounded cell values.
