import pandas as pd
import streamlit as st

from frontend.client import APIClientError
from frontend.components import get_client, render_badge, render_page_header

render_page_header(
    "Overview",
    "Operational health, dataset inventory, query performance, and recent agent activity.",
)

client = get_client()

try:
    datasets = client.list_datasets()
    history_payload = client.get_query_history(limit=10)
    provider_status = client.get_providers()
    agent_runs = client.list_agent_runs(limit=8).get("items", [])
except APIClientError as exc:
    st.error(str(exc))
    st.code(
        "uv run uvicorn backend.app.main:app --host 127.0.0.1 --port 8000",
        language="bash",
    )
    st.stop()

metrics = history_payload.get("metrics", {})
total_queries = int(metrics.get("total_queries", 0))
successful_queries = int(metrics.get("successful_queries", 0))
avg_latency = float(metrics.get("avg_latency_ms", 0.0))
success_rate = (successful_queries / total_queries * 100.0) if total_queries > 0 else 0.0

col1, col2, col3, col4 = st.columns(4)
col1.metric("Total Datasets", len(datasets))
col2.metric("Total Queries", total_queries)
col3.metric("Successful Queries", successful_queries, f"{success_rate:.1f}% rate")
col4.metric("Avg Query Latency", f"{avg_latency:.1f} ms")

st.subheader("AI Provider Status")
manual_mode = bool(provider_status.get("manual_mode", True))
primary_provider = str(provider_status.get("primary_provider", "manual")).upper()
badge_text = "Manual SQL Fallback Active" if manual_mode else f"Primary: {primary_provider}"
badge_tone = "warn" if manual_mode else "ok"
st.markdown(render_badge(badge_text, badge_tone), unsafe_allow_html=True)

providers_map = provider_status.get("providers", {})
p_cols = st.columns(max(1, len(providers_map)))
for col, (name, info) in zip(p_cols, providers_map.items(), strict=True):
    with col:
        configured = bool(info.get("configured"))
        status_label = str(info.get("last_status", "unknown"))
        tone = "ok" if status_label in {"ok", "configured"} and configured else "warn"
        if status_label in {"error", "rate_limited"}:
            tone = "error"
        st.markdown(
            f"**{name.upper()}** " + render_badge(status_label, tone),
            unsafe_allow_html=True,
        )
        st.caption(
            f"Model: `{info.get('model') or 'not set'}` • "
            f"Key: {'yes' if info.get('key_configured') else 'no'} • "
            f"Requests: {info.get('requests', 0)}"
        )

st.divider()
left, right = st.columns(2)

with left:
    st.subheader("Recent SQL Activity")
    items = history_payload.get("items", [])
    if items:
        df_q = pd.DataFrame(items)[
            ["created_at", "source", "status", "row_count", "latency_ms", "sql_query"]
        ]
        st.dataframe(df_q, use_container_width=True, hide_index=True)
    else:
        st.info("No SQL queries executed yet.")

with right:
    st.subheader("Recent Agent Runs")
    if agent_runs:
        df_r = pd.DataFrame(agent_runs)[
            ["created_at", "status", "question", "llm_calls", "tool_calls", "total_latency_ms"]
        ]
        st.dataframe(df_r, use_container_width=True, hide_index=True)
    else:
        st.info("No agent workflows executed yet.")