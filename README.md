# QueryMind — Agentic Business Intelligence Platform

QueryMind is a local-first, zero-cost AI Business Intelligence platform built with **FastAPI**, **Streamlit**, **DuckDB**, **SQLGlot**, **Plotly**, and lightweight custom AI agents over direct **HTTPX** calls (no LangChain, LangGraph, CrewAI, or AutoGen).

## Features

- **CSV & Excel Ingestion:** Upload validation (size, extension, binary/zip-bomb checks, SQL identifier sanitization), automatic schema discovery, missing-value charts, and descriptive profiling.
- **Dual-Database Isolation:** Separate `data/warehouse.duckdb` (analytical data plane) and `data/metadata.duckdb` (history, agent runs, tool traces).
- **Defense-in-Depth SQL Security:** `sqlglot` lexer + DuckDB AST parsing, single `SELECT` enforcement, table/column allowlists, blocked functions, row caps, timeout interrupts, and `READ_ONLY` connections with external file/network access disabled.
- **Custom Multi-Agent Orchestrator:** Coordinates **SQL Agent** (with 1-shot repair), **Analysis Agent** (deterministic NumPy/Pandas stats + optional LLM narration), and **Visualization Agent** (validated declarative Plotly `ChartSpec` — zero AI-generated code execution) within hard **4 LLM / 6 tool** budgets.
- **Provider Gateway & Fallback:** Gemini primary provider (deprecated sampling params stripped, `maxOutputTokens >= 4096` for thinking models, `MAX_TOKENS` detection), optional Groq fallback, key redaction in logs/errors, and full **Manual SQL Mode**.
- **6-Page Streamlit Dashboard:** `Overview`, `Dataset Manager`, `AI Analyst`, `SQL Explorer`, `Agent History`, and `Settings`.

## Architecture

```mermaid
flowchart LR
    U[Browser] --> ST[Streamlit 6-Page UI]
    ST -->|HTTP JSON| API[FastAPI Backend]
    API --> GW[AI Gateway: Gemini / Groq]
    API --> SEC[SQLGlot AST Security Gate]
    SEC --> WH[(warehouse.duckdb - READ_ONLY)]
    API --> META[(metadata.duckdb)]