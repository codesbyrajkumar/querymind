import pandas as pd
import plotly.express as px
import streamlit as st

from frontend.client import APIClientError
from frontend.components import (
    get_client,
    render_agent_trace,
    render_analysis_section,
    render_badge,
    render_page_header,
)

render_page_header(
    "Agent History",
    "Audit agent workflow outcomes, provider usage, tool traces, latency, and errors.",
)

client = get_client()

f1, f2, f3 = st.columns([1.2, 1, 1])
status_filter = f1.selectbox("Filter status", ["all", "completed", "error"])
limit = f2.number_input("Max records", min_value=5, max_value=200, value=50, step=5)
if f3.button("Refresh", use_container_width=True):
    st.rerun()

try:
    payload = client.list_agent_runs(limit=int(limit), status=status_filter)
    runs = list(payload.get("items", []))
except APIClientError as exc:
    st.error(str(exc))
    st.stop()

if not runs:
    st.info("No agent runs recorded matching the current filter.")
    st.stop()

df = pd.DataFrame(runs)
total_runs = len(df)
completed_runs = int((df["status"] == "completed").sum())
avg_latency = float(df["total_latency_ms"].mean()) if total_runs > 0 else 0.0
avg_llm = float(df["llm_calls"].mean()) if total_runs > 0 else 0.0

m1, m2, m3, m4 = st.columns(4)
m1.metric("Visible Runs", total_runs)
m2.metric("Completed", completed_runs)
m3.metric("Avg Latency", f"{avg_latency:.1f} ms")
m4.metric("Avg LLM Calls", f"{avg_llm:.2f}")

st.dataframe(
    df[
        [
            "created_at",
            "status",
            "question",
            "provider",
            "model",
            "llm_calls",
            "tool_calls",
            "total_latency_ms",
            "error_message",
        ]
    ],
    use_container_width=True,
    hide_index=True,
)

if total_runs >= 2:
    chart_df = df.head(20).copy()
    chart_df["label"] = chart_df["run_id"].str[:8]
    fig = px.bar(
        chart_df,
        x="label",
        y="total_latency_ms",
        color="status",
        title="Recent Agent Run Latency (ms)",
    )
    fig.update_layout(
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
    )
    st.plotly_chart(fig, use_container_width=True)

st.divider()
st.subheader("Inspect Run Trace")
options = {
    f"{r['created_at']} | {r['status']} | {str(r['question'])[:55]}": str(r["run_id"])
    for r in runs
}
selected_label = st.selectbox("Select agent run", list(options.keys()))
selected_id = options[selected_label]

try:
    detail = client.get_agent_run(selected_id)
except APIClientError as exc:
    st.error(str(exc))
    st.stop()

tone = "ok" if detail.get("status") == "completed" else "error"
st.markdown(
    render_badge(str(detail.get("status", "")).upper(), tone)
    + render_badge(f"LLM calls: {detail.get('llm_calls', 0)}", "neutral")
    + render_badge(f"Tool calls: {detail.get('tool_calls', 0)}", "neutral")
    + render_badge(f"Latency: {float(detail.get('total_latency_ms', 0.0)):.1f} ms", "neutral"),
    unsafe_allow_html=True,
)
if detail.get("error_message"):
    st.error(str(detail["error_message"]))
if detail.get("sql_query"):
    st.code(str(detail["sql_query"]), language="sql")
if detail.get("insights"):
    with st.expander("Recorded Analysis Output", expanded=True):
        render_analysis_section(detail.get("insights"))
render_agent_trace([], list(detail.get("tool_traces", [])))