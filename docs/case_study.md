# Forward Deployed Engineering Case Study — QueryMind

## Customer Problem

Mid-market finance and operations teams often store sales, product, order-line, and payment exports across disconnected CSV and Excel spreadsheets. Analysts spend hours writing repetitive SQL or building one-off pivot tables, while leadership waits on ad-hoc answers to basic revenue, margin, discount anomaly, and receivables questions. Off-the-shelf "chat with your data" prototypes routinely stall in deployment due to three blockers: paid API/infra budgets, hallucinated SQL that breaks or leaks data, and zero auditability for business decisions.

## Deployment Constraints

- Zero infrastructure spend (local CPU-only runtime, free-tier APIs only).
- Strict data-access guardrails: business files cannot be modified or exfiltrated by generated queries.
- Operable without AI availability via manual validated SQL mode.
- Full traceability of every query, agent step, latency metric, and tool failure.

## Solution Delivered

QueryMind was built in a focused five-hour engineering sprint as a split FastAPI + Streamlit BI workbench backed by two isolated DuckDB databases:

1. **Controlled Ingestion & Profiling:** Accepts CSV/XLSX uploads with magic-byte, zip-bomb ratio, size, and identifier checks, populating `warehouse.duckdb` via a short-lived write connection and surfacing schema/null/descriptive profiles immediately.
2. **Defense-in-Depth NL-to-SQL:** Parses every AI-generated and manual query through `sqlglot` AST rules, column/table allowlists, row caps, timeout interrupts, and a locked `READ_ONLY` DuckDB connection with external access disabled.
3. **Bounded Custom Orchestration:** Three specialized agents (SQL, Analysis, Visualization) execute through a 6-tool registry capped at 4 LLM calls and 6 tool calls per workflow, with deterministic statistical and Plotly `ChartSpec` fallbacks.
4. **Operational Observability:** Six Streamlit pages track dataset health, query latency, provider status, manual SQL fallback, and step-by-step agent traces stored in `metadata.duckdb`.

## Validation & Measured Outcomes

Run the repository scripts locally to populate measured results in:

- `docs/evaluation_report.md` (12 natural-language questions against verified ground-truth SQL plus 15 unsafe SQL rejection probes).
- `docs/benchmark_report.md` (ingestion, `sqlglot` AST validation, DuckDB execution, stats/chart latencies, DB size, and process RSS memory).

## Next Production Hardening Steps

- Add authentication, tenant-scoped DuckDB files (or RLS-isolated PostgreSQL), and encrypted secrets management before multi-user hosting.
- Introduce semantic layer metrics (canonical revenue, gross margin, DSO definitions) so business definitions do not live solely in system prompts.
- Add CI regression gates running `--mode live` evaluation on a budgeted schedule to catch model drift after provider upgrades.