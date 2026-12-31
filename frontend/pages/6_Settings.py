import pandas as pd
import streamlit as st

from frontend.client import APIClientError
from frontend.components import get_client, render_badge, render_page_header

render_page_header(
    "Settings",
    "Configure active AI provider, model identifiers, safety limits, and inspect system info.",
)

client = get_client()

try:
    data = client.get_settings()
    tools = client.list_tools()
except APIClientError as exc:
    st.error(str(exc))
    st.stop()

st.subheader("Key Availability (Read-Only from Environment)")
k1, k2 = st.columns(2)
with k1:
    g_ok = bool(data.get("gemini_key_configured"))
    st.markdown(
        "**Gemini API Key** "
        + render_badge("Configured" if g_ok else "Missing", "ok" if g_ok else "warn"),
        unsafe_allow_html=True,
    )
with k2:
    q_ok = bool(data.get("groq_key_configured"))
    st.markdown(
        "**Groq API Key** "
        + render_badge("Configured" if q_ok else "Missing", "ok" if q_ok else "neutral"),
        unsafe_allow_html=True,
    )
st.caption("API keys are loaded exclusively by the FastAPI backend from .env and never exposed.")

providers_list = ["gemini", "groq", "manual"]
current_provider = str(data.get("primary_provider", "gemini"))
current_idx = providers_list.index(current_provider) if current_provider in providers_list else 0

with st.form("runtime_settings_form"):
    st.subheader("Provider & Execution Guardrails")
    c1, c2 = st.columns(2)
    primary_provider = c1.selectbox("Primary AI provider", providers_list, index=current_idx)
    query_timeout = c2.number_input(
        "SQL timeout (seconds)",
        min_value=1.0,
        max_value=30.0,
        value=float(data.get("query_timeout_seconds", 5.0)),
        step=0.5,
    )
    m1, m2 = st.columns(2)
    gemini_model = m1.text_input(
        "Gemini model identifier",
        value=str(data.get("gemini_model", "")),
        help="Use a verified free-tier model ID from scripts.check_models.",
    )
    groq_model = m2.text_input(
        "Groq model identifier",
        value=str(data.get("groq_model", "")),
        help="Optional fallback free-tier model ID from scripts.check_models.",
    )
    l1, l2, l3 = st.columns(3)
    max_query_rows = l1.number_input(
        "Max query rows",
        min_value=1,
        max_value=5000,
        value=int(data.get("max_query_rows", 500)),
        step=50,
    )
    max_llm_calls = l2.number_input(
        "Max LLM calls per run",
        min_value=1,
        max_value=4,
        value=int(data.get("max_llm_calls_per_run", 4)),
        step=1,
    )
    max_tool_calls = l3.number_input(
        "Max tool calls per run",
        min_value=1,
        max_value=6,
        value=int(data.get("max_tool_calls_per_run", 6)),
        step=1,
    )

    s_col1, s_col2 = st.columns([1, 1])
    save_btn = s_col1.form_submit_button("Apply Runtime Settings", type="primary")
    reset_btn = s_col2.form_submit_button("Reset to .env Defaults")

if save_btn:
    try:
        client.update_settings(
            {
                "primary_provider": primary_provider,
                "gemini_model": gemini_model,
                "groq_model": groq_model,
                "max_query_rows": int(max_query_rows),
                "max_llm_calls_per_run": int(max_llm_calls),
                "max_tool_calls_per_run": int(max_tool_calls),
                "query_timeout_seconds": float(query_timeout),
            }
        )
        st.success("Runtime settings updated.")
        st.rerun()
    except APIClientError as exc:
        st.error(str(exc))

if reset_btn:
    try:
        client.reset_settings()
        st.success("Settings reset to .env defaults.")
        st.rerun()
    except APIClientError as exc:
        st.error(str(exc))

st.divider()
left, right = st.columns(2)
with left:
    st.subheader("System Information")
    sys_info = data.get("system_info", {})
    sys_rows = [{"metric": str(k), "value": str(v)} for k, v in sys_info.items()]
    st.dataframe(pd.DataFrame(sys_rows), use_container_width=True, hide_index=True)

with right:
    st.subheader("Authorized Agent Tools")
    if tools:
        st.dataframe(pd.DataFrame(tools), use_container_width=True, hide_index=True)
    else:
        st.caption("No tools reported.")