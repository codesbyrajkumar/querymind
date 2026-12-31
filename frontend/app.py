from pathlib import Path

import streamlit as st

from frontend.client import APIClientError
from frontend.components import (
    get_client,
    inject_theme,
    is_api_mode,
    render_badge,
    render_brand_bar,
)
from frontend.local_client import ensure_session_state

PAGES_DIR = Path(__file__).resolve().parent / "pages"

st.set_page_config(
    page_title="QueryMind BI",
    page_icon=":material/query_stats:",
    layout="wide",
    initial_sidebar_state="expanded",
)
inject_theme()

api_mode = is_api_mode()
byok_mode = not api_mode


def _clear_session_keys() -> None:
    st.session_state["byok_gemini_key"] = ""
    st.session_state["byok_groq_key"] = ""


if byok_mode:
    ensure_session_state()

health: dict[str, object] | None = None
try:
    health = get_client().health()
except APIClientError:
    health = None

api_online = health is not None
providers = health.get("providers", {}) if isinstance(health, dict) else {}
primary = str(providers.get("primary", "manual")) if isinstance(providers, dict) else "manual"
counts = health.get("metadata_counts", {}) if isinstance(health, dict) else {}
key_ready = bool(
    isinstance(providers, dict)
    and (
        (providers.get("gemini_configured") and providers.get("gemini_model_set"))
        or (providers.get("groq_configured") and providers.get("groq_model_set"))
    )
)

with st.sidebar:
    st.markdown("### QueryMind")
    st.caption("Agentic BI Platform ")
    if byok_mode:
        with st.expander("Your API Keys (Session Only)", expanded=not key_ready):
            st.text_input(
                "Gemini API Key",
                type="password",
                key="byok_gemini_key",
                placeholder="AIza...",
                help="Kept only in memory for this browser session. Never saved to disk.",
            )
            st.text_input(
                "Groq API Key (optional fallback)",
                type="password",
                key="byok_groq_key",
                placeholder="gsk_...",
                help="Kept only in memory for this browser session.",
            )
            st.button("Clear Keys", on_click=_clear_session_keys, use_container_width=True)
            st.caption(
                "Default Gemini model: gemini-3.5-flash-lite. "
                "Change provider or model ID in Settings."
            )
            st.caption(
                "Free-tier Gemini APIs may log prompts for model improvement; "
                "use the built-in synthetic data or non-sensitive files."
            )
        st.markdown(
            render_badge(
                "Key Ready" if key_ready else "SQL Mode Only",
                "ok" if key_ready else "warn",
            )
            + render_badge(f"Mode: {primary}", "neutral"),
            unsafe_allow_html=True,
        )
    elif api_online and isinstance(health, dict):
        st.markdown(
            render_badge("API Online", "ok") + render_badge(f"Mode: {primary}", "neutral"),
            unsafe_allow_html=True,
        )
    else:
        st.markdown(render_badge("API Offline", "error"), unsafe_allow_html=True)
        st.caption("Start FastAPI on 127.0.0.1:8000")

    if api_online and isinstance(health, dict):
        st.caption(
            f"Tables: {health.get('warehouse_tables', 0)} • "
            f"Queries: {counts.get('queries', 0)} • "
            f"Runs: {counts.get('agent_runs', 0)}"
        )
    st.divider()

render_brand_bar(
    api_online=api_online,
    primary_provider=primary,
    byok_mode=byok_mode,
    key_ready=key_ready,
)

navigation = st.navigation(
    [
        st.Page(str(PAGES_DIR / "1_Overview.py"), title="Overview", icon=":material/dashboard:"),
        st.Page(
            str(PAGES_DIR / "2_Dataset_Manager.py"),
            title="Dataset Manager",
            icon=":material/database:",
        ),
        st.Page(
            str(PAGES_DIR / "3_AI_Analyst.py"),
            title="AI Analyst",
            icon=":material/smart_toy:",
        ),
        st.Page(
            str(PAGES_DIR / "4_SQL_Explorer.py"),
            title="SQL Explorer",
            icon=":material/code:",
        ),
        st.Page(
            str(PAGES_DIR / "5_Agent_History.py"),
            title="Agent History",
            icon=":material/history:",
        ),
        st.Page(
            str(PAGES_DIR / "6_Settings.py"),
            title="Settings",
            icon=":material/settings:",
        ),
    ]
)
navigation.run()