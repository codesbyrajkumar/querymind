# QueryMind Architecture

QueryMind uses a decoupled control-plane and data-plane design built without heavyweight agent frameworks, keeping runtime footprint low enough for a CPU-only 16 GB laptop.

## System Topology

```mermaid
flowchart LR
    U[User Browser] --> ST[Streamlit Dashboard<br/>6 Pages - HTTP Only]
    ST -->|REST JSON| API[FastAPI Backend<br/>Pydantic v2]
    API --> ING[Upload Validator + Ingestion]
    ING -->|Short-lived RW conn| WH[(warehouse.duckdb<br/>Data Plane)]
    API --> ORCH[Custom Agent Orchestrator<br/>Max 4 LLM / 6 Tools]
    ORCH --> GW[AI Gateway via HTTPX<br/>Gemini Primary / Groq Fallback]
    ORCH --> VAL[SQLGlot AST Security Gate<br/>Allowlist + SELECT Only]
    VAL --> EXEC[Read-Only Executor<br/>Timeout + Row Cap]
    EXEC -->|READ_ONLY + No External Access| WH
    ORCH --> STAT[Deterministic Stats + ChartSpec]
    API --> META[(metadata.duckdb<br/>Control Plane)]
    ORCH --> META