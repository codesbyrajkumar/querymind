# QueryMind — Agentic Business Intelligence Platform

[![Live Demo](https://img.shields.io/badge/Live%20Demo-Streamlit-FF4B4B?logo=streamlit&logoColor=white)](https://querymind-rk.streamlit.app/)

QueryMind is a local-first, zero-cost AI Business Intelligence platform built with **FastAPI**, **Streamlit**, **DuckDB**, **SQLGlot**, **Plotly**, and lightweight custom AI agents over direct **HTTPX** calls (without LangChain, LangGraph, CrewAI, or AutoGen).

Upload CSV or Excel datasets (or explore the built-in 10,000-order synthetic dataset), ask business questions in natural language, inspect validated read-only SQL, view interactive Plotly charts, and audit every agent step and tool trace.

## Live Demo

Try QueryMind directly in your browser: **[https://querymind-rk.streamlit.app/](https://querymind-rk.streamlit.app/)**

- **No API key required to explore:** Browse **Overview**, **Dataset Manager**, and **SQL Explorer** right away using the built-in 10,000-order synthetic dataset, or upload your own CSV/Excel files.
- **Bring Your Own Key (BYOK) for AI Analyst:** Open **Your API Keys (Session Only)** in the sidebar and paste a free Google Gemini (and optional Groq) API key to run natural language queries. Keys remain in browser-session memory only and are not saved to disk or shared across visitors.
- **Isolated sessions & cold wake:** Each visitor session receives an isolated DuckDB copy of the synthetic dataset. Because it runs on Streamlit Community Cloud's free tier, the app may sleep after inactivity—click the wake prompt if shown, and note that uploaded datasets and history reset on restart or sleep.

## Key Capabilities

- **CSV & Excel Ingestion:** Upload validation (size, extension, binary/archive signature, zip-bomb ratio, SQL identifier sanitization), automatic schema discovery, missing-value charts, and descriptive column profiling.
- **Dual-Database Isolation:** Separate `warehouse.duckdb` (analytical data plane) and `metadata.duckdb` (dataset catalog, query history, agent runs, and tool traces).
- **Defense-in-Depth SQL Security:** DuckDB-dialect `sqlglot` lexer and AST validation, single `SELECT`/CTE-only enforcement, `information_schema` table/column allowlists, blocked file/network functions, row caps, timeout interrupts, and `READ_ONLY` DuckDB connections with `enable_external_access=false`.
- **Custom Multi-Agent Orchestrator:** Coordinates a **SQL Agent** (with up to one repair retry), **Analysis Agent** (deterministic NumPy/Pandas stats plus optional LLM narration), and **Visualization Agent** (validated declarative Plotly `ChartSpec` with no AI-generated code execution) within configurable caps of up to **4 LLM calls** and **6 tool calls** per run.
- **Provider Gateway & Fallback:** Google Gemini primary provider, optional Groq fallback, key redaction in logs/errors, deprecated-parameter stripping and thinking-token output guards (`>= 4096`) on Gemini thinking models, and full **Manual SQL Mode** when no API key is set.
- **6-Page Dashboard:** `Overview`, `Dataset Manager`, `AI Analyst`, `SQL Explorer`, `Agent History`, and `Settings`.

## Architecture

```mermaid
flowchart LR
    U[Browser] --> ST[Streamlit 6-Page UI]
    ST -->|BYOK local mode| LC[LocalQueryMindClient<br/>Per-Session DuckDB + Keys in RAM]
    ST -->|QUERYMIND_MODE=api| API[FastAPI Backend]
    LC --> ORCH[Custom Agent Orchestrator<br/>Max 4 LLM / 6 Tools]
    API --> ORCH
    ORCH --> GW[AI Gateway via HTTPX<br/>Gemini Primary / Groq Fallback]
    ORCH --> SEC[SQLGlot AST Security Gate]
    SEC --> WH[(warehouse.duckdb - READ_ONLY)]
    ORCH --> META[(metadata.duckdb)]
```

See [docs/architecture.md](docs/architecture.md) for the full design and threat model, and [docs/case_study.md](docs/case_study.md) for the deployment case study.

## Tech Stack

- **Backend & Data:** Python 3.12, FastAPI, Pydantic v2, DuckDB, Pandas, NumPy, SQLGlot, HTTPX, OpenPyXL
- **Frontend:** Streamlit, Plotly
- **AI Providers:** Google Gemini API (free tier primary), Groq API (optional fallback)
- **Tooling:** `uv`, Pytest, Ruff, GitHub Actions, Docker

## Prerequisites

- **Git**
- **`uv`** (handles Python 3.12 installation and virtual environment management automatically)
- **Optional:** A free **Gemini API key** and/or **Groq API key** (not required if you only want to use Manual SQL Mode and dataset profiling)

### Install `uv`

**Linux, macOS, or WSL:**
```bash
curl -LsSf [https://astral.sh/uv/install.sh](https://astral.sh/uv/install.sh) | sh
```

**Windows (PowerShell):**
```powershell
powershell -ExecutionPolicy ByPass -c "irm [https://astral.sh/uv/install.ps1](https://astral.sh/uv/install.ps1) | iex"
```

Open a new terminal afterward and verify:
```bash
uv --version
git --version
```

## Local Installation

1. **Clone the repository:**
   ```bash
   git clone [https://github.com/codesbyrajkumar/querymind.git](https://github.com/codesbyrajkumar/querymind.git)
   cd querymind
   ```

2. **Install Python 3.12 and sync locked dependencies:**
   ```bash
   uv python install 3.12
   uv sync --frozen
   ```
   Verify the environment uses Python 3.12:
   ```bash
   uv run python --version
   ```

3. **Create your `.env` file (required for Full-Stack API mode; optional for BYOK mode):**

   **Linux, macOS, or WSL:**
   ```bash
   cp .env.example .env
   ```

   **Windows (PowerShell):**
   ```powershell
   Copy-Item .env.example .env
   ```

4. **Generate the synthetic demo dataset (`SEED = 42`, ~10,000 orders across 5 tables):**
   ```bash
   uv run python -m scripts.generate_dataset
   ```
   This populates `data/warehouse.duckdb` and `data/metadata.duckdb` with `customers` (500), `products` (60), `orders` (10,000), `order_items` (~25,000), and `payments` (10,000), and exports CSV files plus `customers_sample.xlsx` into `data/generated/`.

## Getting Free AI API Keys (Optional)

You can run **Dataset Manager**, **SQL Explorer**, and **Overview** without any API key. To enable natural language queries in **AI Analyst**:

### Google Gemini (Primary)
1. Sign in at [Google AI Studio API Keys](https://aistudio.google.com/api-keys).
2. Create an API key (new authorization keys can take up to a minute to activate; if an existing project returns HTTP 403, complete project verification in AI Studio).
3. Restrict the key to the Gemini API in AI Studio for hygiene.
4. Put the key in `.env` as `GEMINI_API_KEY=...` (Full-Stack mode) or paste it into the Streamlit sidebar (BYOK mode).

### Groq (Optional Fallback)
1. Sign up at [Groq Console](https://console.groq.com/keys) (no card required for the Free plan) and create a key starting with `gsk_`.
2. Add it in `.env` as `GROQ_API_KEY=...` or paste it into the Streamlit sidebar.

### Verify Available Free-Tier Models
Before setting `GEMINI_MODEL` or `GROQ_MODEL` in `.env`, list the live model IDs active on your key(s):
```bash
uv run python -m scripts.check_models
```
Then set the exact returned IDs in `.env`, for example:
```text
PRIMARY_PROVIDER=gemini
GEMINI_API_KEY=your_gemini_key_here
GEMINI_MODEL=gemini-3.5-flash-lite
GROQ_API_KEY=
GROQ_MODEL=
```
For Groq, prefer current free-tier replacements returned by `scripts.check_models` (such as `openai/gpt-oss-120b` or `openai/gpt-oss-20b`, as older Llama 3.1/3.3 IDs were retired for Free/Developer accounts).

> **Data privacy note:** Free-tier Gemini APIs may use submitted prompts and outputs to improve Google products. Stick to the built-in synthetic data or non-sensitive business exports when using a free key.

## Running Locally (Choose a Mode)

### Option A — Quick Single-Process BYOK Mode (Recommended for First Try)

Runs everything inside one Streamlit process with zero backend setup. Each browser session receives an isolated copy of the synthetic DuckDB dataset, and API keys entered in the sidebar remain strictly in browser-session memory.

```bash
uv run python -m streamlit run streamlit_app.py --server.port 8501 --server.address 127.0.0.1
```

Open `http://127.0.0.1:8501` in your browser.
- Paste your **Gemini API key** (and optional **Groq key**) into **Your API Keys (Session Only)** in the sidebar.
- If using Groq only, open **Settings**, switch **Primary AI provider** to `groq`, enter a verified model ID, and click **Apply Runtime Settings**.
- Leave the keys blank if you want to run validated read-only SQL directly in **SQL Explorer**.

### Option B — Full-Stack Split Mode (FastAPI + Streamlit)

Runs the FastAPI REST server and decoupled Streamlit frontend separately, loading API keys strictly from `.env` on the backend.

**Terminal 1 — FastAPI Backend:**
```bash
uv run uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
```

**Terminal 2 — Streamlit Dashboard:**

Linux, macOS, or WSL:
```bash
QUERYMIND_MODE=api uv run python -m streamlit run frontend/app.py --server.port 8501 --server.address 127.0.0.1
```

Windows (PowerShell):
```powershell
$env:QUERYMIND_MODE="api"
uv run python -m streamlit run frontend/app.py --server.port 8501 --server.address 127.0.0.1
```

Open `http://127.0.0.1:8501` for the dashboard, or `http://127.0.0.1:8000/docs` for interactive Swagger/OpenAPI documentation.

### Option C — Docker (Full-Stack Split Mode)

```bash
docker build -t querymind:local .
docker network create querymind-net
docker run --rm --network querymind-net --env-file .env -v "$(pwd)/data:/app/data" querymind:local \
  uv run --no-sync python -m scripts.generate_dataset
docker run -d --name querymind-api --network querymind-net -p 8000:8000 \
  --env-file .env -v "$(pwd)/data:/app/data" querymind:local
docker run -d --name querymind-ui --network querymind-net -p 8501:8501 \
  -e QUERYMIND_MODE=api \
  -e QUERYMIND_API_URL=http://querymind-api:8000 \
  querymind:local \
  uv run --no-sync python -m streamlit run frontend/app.py --server.port 8501 --server.address 0.0.0.0
```

Stop and remove the containers when finished:
```bash
docker rm -f querymind-ui querymind-api
docker network rm querymind-net
```

## How to Use QueryMind

1. **Overview:** Check backend/BYOK status, dataset count, total and successful queries, average query latency, provider health (including any `last_error`), and recent SQL/agent activity.
2. **Dataset Manager:** Upload `.csv` or `.xlsx` files (up to 25 MB by default), specify an optional custom table name or Excel sheet, preview rows, inspect DuckDB column types, review summary statistics, check missing-value percentages, sync existing warehouse tables, or delete tables.
3. **AI Analyst:** Type a question (or click a quick example). Each response separates **Insights**, **Chart** (declarative Plotly), **Data** (with CSV export), **SQL**, and **Agent Trace** (showing LLM calls, tool calls, latency, and statuses). Adjust provider override, row limit, LLM insight narration, and LLM chart picker inside **Run Controls**.
4. **SQL Explorer:** Load a sample query or write custom DuckDB `SELECT` queries. Click **Validate SQL** to test `sqlglot` AST rules before running, **Run Query** to execute on the `READ_ONLY` connection, and **Export Results as CSV** to download results. Works with no API key.
5. **Agent History:** Filter past workflows by status, inspect latency trends, select any run to view its SQL and recorded analysis, and audit each tool call step.
6. **Settings:** Switch primary provider (`gemini`, `groq`, `manual`), update active model IDs, tune query row limits, query timeout, and per-run LLM/tool budgets, inspect system/DB sizes, and view the 6 authorized agent tools.

### Example Questions to Try

- `Which products generated the highest revenue?`
- `What is our monthly profit growth?`
- `Which customers have the highest outstanding balances?`
- `Compare sales and profit across regions.`
- `Identify unusual discount and margin patterns by month and region.` *(The synthetic dataset intentionally injects elevated discounts in **East / 2025-07**.)*

## API Endpoints (Full-Stack Mode)

| Group | Method & Path | Purpose |
| :--- | :--- | :--- |
| Health | `GET /api/health` | Backend health, DB counts, provider config flags, limits |
| Datasets | `GET /api/datasets`, `POST /api/datasets/upload`, `GET /api/datasets/schema`, `POST /api/datasets/sync` | List, ingest, discover schema, sync tables |
| Dataset Detail | `GET /api/datasets/{table}`, `GET /api/datasets/{table}/preview`, `DELETE /api/datasets/{table}` | Profile, sample rows, delete table |
| SQL | `POST /api/sql/validate`, `POST /api/sql/execute`, `POST /api/sql/nl`, `GET /api/sql/history`, `GET /api/sql/providers` | Validate, execute read-only SQL, NL-to-SQL, history, provider health |
| Agents | `GET /api/agent/tools`, `POST /api/agent/ask`, `GET /api/agent/runs`, `GET /api/agent/runs/{run_id}` | List tools, execute workflow, inspect run trace |
| Settings | `GET /api/settings`, `PUT /api/settings`, `POST /api/settings/reset` | Runtime provider, model, and guardrail overrides |

## Deploy Your Own Public BYOK Demo (Streamlit Community Cloud)

Reference deployment: **[https://querymind-rk.streamlit.app/](https://querymind-rk.streamlit.app/)**

1. Push your fork/repo to GitHub with `uv.lock` and `.python-version` committed (keep only `uv.lock`/`pyproject.toml` as the dependency definition; avoid adding a separate `requirements.txt`).
2. Confirm `.env` and `data/*.duckdb` are ignored by Git:
   ```bash
   git check-ignore -v .env data/warehouse.duckdb data/metadata.duckdb
   ```
3. Sign in at `https://share.streamlit.io`, select **Create app**, choose your repository, branch `main`, and **Main file path**: `streamlit_app.py`.
4. Under **Advanced settings**, select **Python 3.12** and leave **Secrets** blank so visitors supply their own API keys in the sidebar rather than sharing yours.
5. Deploy. Each visitor session starts with an isolated copy of the synthetic dataset, and uploaded files/history reset after app sleep or restart.

## Testing, Evaluation & Benchmarks

Run linting, automated tests, deterministic replay evaluation, and local benchmarks from the repository root:

```bash
uv run ruff check streamlit_app.py backend frontend scripts tests
uv run pytest -q --disable-warnings
uv run python -m scripts.run_eval --mode mock
uv run python -m scripts.run_benchmark
```

To test live NL-to-SQL accuracy against your configured free-tier model (with pacing to stay within rate limits):

```bash
uv run python -m scripts.run_eval --mode live --limit 6 --delay 5
```

Reports are written to `docs/evaluation_report.md` and `docs/benchmark_report.md`.

### Latest Recorded Local Verification (WSL2, Python 3.12)

| Check | Measured Result |
| :--- | :--- |
| Lint (`ruff check`) | All checks passed |
| Automated tests (`pytest`) | `57 passed` in `7.26s` |
| Mock eval (`run_eval --mode mock`) | `12/12` completed, valid, exact match (`265.35 ms` avg latency, `1` LLM call/run) |
| CSV ingestion P50 (`orders.csv`, 10,000 rows) | `212.09 ms` |
| Read-only DuckDB exec P50 / P95 | `35.27–41.62 ms` / `37.71–52.64 ms` across 4 benchmark queries |
| Benchmark RSS / Peak RSS | `200.75 MB` / `204.15 MB` |
| Local footprint (`.venv` + `data`) | `600 MB` + `10 MB` |

Live LLM accuracy, latency, and unsafe SQL probe results are recorded locally in `docs/evaluation_report.md` when you run `scripts.run_eval`.

## Troubleshooting

- **`The Python request from .python-version resolved to Python 3.14...`:** Run `uv python pin 3.12` and `uv python install 3.12`, then retry `uv sync --frozen`.
- **`No module named backend` or `No module named scripts...`:** Run commands from the repository root using `uv run python -m ...` (for example `uv run python -m streamlit run ...` and `uv run python -m scripts.generate_dataset`).
- **`API Offline` / `Cannot reach QueryMind API`:** In Full-Stack mode, confirm Terminal 1 (`uvicorn backend.app.main:app --host 127.0.0.1 --port 8000`) is running, or launch Option A (`streamlit_app.py`) to run without a separate backend process.
- **HTTP `401` right after creating a Gemini key:** Newly created AI Studio auth keys can take up to a minute to activate; wait briefly and retry.
- **HTTP `400` / `403` / `404` from Gemini or Groq:** Run `uv run python -m scripts.check_models` to confirm your key works and copy an exact active model ID. For Gemini free-tier projects, verify the project in AI Studio if prompted.
- **HTTP `429` rate limit:** Switch to a higher-quota free model (such as `gemini-3.5-flash-lite` if available on your key), configure an optional Groq fallback, or switch to **SQL Explorer** for Manual SQL Mode.
- **Environment changes in `.env` not reflected:** Restart `uvicorn` after editing `.env` in Full-Stack mode (or edit runtime settings temporarily inside the **Settings** page).
