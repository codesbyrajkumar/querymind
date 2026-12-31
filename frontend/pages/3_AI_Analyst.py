import pandas as pd
import streamlit as st

from frontend.client import APIClientError
from frontend.components import (
    get_client,
    render_agent_trace,
    render_analysis_section,
    render_badge,
    render_chart_section,
    render_page_header,
    rows_to_csv_bytes,
)
from frontend.local_client import LocalQueryMindClient
from frontend.showcase import load_showcase_runs

SAMPLE_QUESTIONS = [
    "Which products generated the highest revenue?",
    "What is our monthly profit growth?",
    "Which customers have the highest outstanding balances?",
    "Compare sales and profit across regions.",
    "Identify unusual discount and margin patterns by month and region.",
]

render_page_header(
    "AI Analyst",
    "Ask business questions in natural language using custom SQL, Analysis, and Viz agents.",
)

client = get_client()

if "chat_messages" not in st.session_state:
    st.session_state["chat_messages"] = []

key_ready = False
try:
    health_data = client.health()
    prov_info = health_data.get("providers", {})
    if isinstance(prov_info, dict):
        key_ready = bool(
            (prov_info.get("gemini_configured") and prov_info.get("gemini_model_set"))
            or (prov_info.get("groq_configured") and prov_info.get("groq_model_set"))
        )
except APIClientError:
    key_ready = False

is_local = isinstance(client, LocalQueryMindClient)
showcase_runs = load_showcase_runs(
    allow_live_build=is_local,
    warehouse_path=client.warehouse_path if is_local else None,
)

if showcase_runs:
    st.markdown("**Instant Showcase Runs (No API Key Required)**")
    st.caption(
        "Pre-computed against the synthetic 10,000-order dataset (SEED = 42) so you can "
        "inspect verified SQL, Plotly charts, statistical insights, and tool traces immediately."
    )
    sc_cols = st.columns(len(showcase_runs))
    for idx, (col, run_item) in enumerate(zip(sc_cols, showcase_runs, strict=True)):
        label = str(run_item.get("showcase_label") or f"Showcase {idx + 1}")
        help_text = str(run_item.get("question") or "")
        if col.button(label, key=f"showcase_{idx}", help=help_text, use_container_width=True):
            st.session_state["chat_messages"].append(
                {"role": "user", "content": str(run_item.get("question", label))}
            )
            st.session_state["chat_messages"].append({"role": "assistant", "payload": run_item})

with st.expander("Run Controls (Custom BYOK Questions)", expanded=False):
    c1, c2, c3, c4 = st.columns([1.2, 1, 1, 1])
    provider_choice = c1.selectbox("Provider", ["auto", "gemini", "groq", "manual"])
    max_rows = c2.number_input("Max rows", min_value=10, max_value=2000, value=500, step=50)
    use_llm_analysis = c3.checkbox("LLM insights", value=True)
    use_llm_viz = c4.checkbox("LLM chart picker", value=False)
    if st.button("Clear Conversation"):
        st.session_state["chat_messages"] = []
        st.rerun()

clicked_question: str | None = None
if key_ready:
    st.caption("Quick custom prompts (uses your active API key):")
    ex_cols = st.columns(len(SAMPLE_QUESTIONS))
    for idx, (col, text) in enumerate(zip(ex_cols, SAMPLE_QUESTIONS, strict=True)):
        short = text.split("?")[0][:24] + ("..." if len(text) > 24 else "")
        if col.button(short, key=f"sample_q_{idx}", help=text, use_container_width=True):
            clicked_question = text
else:
    st.info(
        "No API key configured for custom questions. Click a Showcase button above to preview "
        "full outputs immediately, enter your own Gemini/Groq key in the sidebar, or open "
        "SQL Explorer for direct read-only SQL."
    )


def _render_assistant_payload(payload: dict[str, object], msg_idx: int) -> None:
    status = str(payload.get("status", "error"))
    llm_calls = int(payload.get("llm_calls", 0))
    tool_calls = int(payload.get("tool_calls", 0))
    max_llm = int(payload.get("max_llm_calls", 4))
    max_tools = int(payload.get("max_tool_calls", 6))
    latency = float(payload.get("total_latency_ms", 0.0))
    provider = str(payload.get("provider") or "none")
    model = str(payload.get("model") or "n/a")
    is_showcase = bool(payload.get("showcase", False))

    status_badge = (
        render_badge("SHOWCASE", "ok")
        if is_showcase
        else render_badge(status.upper(), "ok" if status == "completed" else "error")
    )
    meta_badges = (
        status_badge
        + render_badge(f"LLM {llm_calls}/{max_llm}", "neutral")
        + render_badge(f"Tools {tool_calls}/{max_tools}", "neutral")
        + render_badge(f"{latency:.0f} ms", "neutral")
        + render_badge(f"{provider}: {model}", "neutral")
    )
    st.markdown(meta_badges, unsafe_allow_html=True)

    if status != "completed":
        err = str(payload.get("error_message") or "Workflow did not complete.")
        st.error(err)
        if payload.get("fallback_mode") == "manual_sql":
            st.info("Switch to SQL Explorer to run validated queries directly without an LLM.")
        with st.expander("Agent Execution Timeline"):
            render_agent_trace(
                list(payload.get("agent_statuses", [])),
                list(payload.get("tool_traces", [])),
            )
        return

    sql_text = str(payload.get("normalized_sql") or payload.get("sql_query") or "")
    explanation = str(payload.get("sql_explanation") or "")
    rows = list(payload.get("rows", []))
    columns = list(payload.get("columns", []))

    tab_insights, tab_chart, tab_data, tab_sql, tab_trace = st.tabs(
        ["Insights", "Chart", f"Data ({len(rows)})", "SQL", "Agent Trace"]
    )
    with tab_insights:
        render_analysis_section(payload.get("analysis"))
    with tab_chart:
        render_chart_section(payload.get("chart_spec"), rows)
    with tab_data:
        if rows:
            df = pd.DataFrame(rows)
            st.dataframe(df, use_container_width=True, hide_index=True)
            st.download_button(
                "Download CSV",
                data=rows_to_csv_bytes(rows, columns),
                file_name=f"querymind_result_{msg_idx}.csv",
                mime="text/csv",
                key=f"dl_agent_csv_{msg_idx}",
            )
        else:
            st.info("Query returned zero rows.")
    with tab_sql:
        st.code(sql_text, language="sql")
        if explanation:
            st.caption(explanation)
    with tab_trace:
        render_agent_trace(
            list(payload.get("agent_statuses", [])),
            list(payload.get("tool_traces", [])),
        )


for idx, message in enumerate(st.session_state["chat_messages"]):
    role = str(message.get("role", "assistant"))
    with st.chat_message(role):
        if role == "user":
            st.write(message.get("content", ""))
        else:
            payload = message.get("payload")
            if isinstance(payload, dict):
                _render_assistant_payload(payload, idx)
            else:
                st.write(message.get("content", ""))

prompt = st.chat_input("Ask a question about your uploaded business datasets...")
active_question = clicked_question or prompt

if active_question:
    st.session_state["chat_messages"].append({"role": "user", "content": active_question})
    with st.chat_message("user"):
        st.write(active_question)
    with st.chat_message("assistant"):
        with st.spinner("Running SQL, Analysis, and Visualization agents..."):
            try:
                result = client.ask_agent(
                    question=active_question,
                    max_rows=int(max_rows),
                    provider=provider_choice,
                    use_llm_for_analysis=use_llm_analysis,
                    use_llm_for_viz=use_llm_viz,
                )
                st.session_state["chat_messages"].append(
                    {"role": "assistant", "payload": result}
                )
                msg_index = len(st.session_state["chat_messages"]) - 1
                _render_assistant_payload(result, msg_index)
            except APIClientError as exc:
                st.error(str(exc))
                st.session_state["chat_messages"].append(
                    {"role": "assistant", "content": f"Error: {exc}"}
                )