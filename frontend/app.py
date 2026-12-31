from pathlib import Path

import streamlit as st

from frontend.client import APIClientError
from frontend.components import get_client, inject_theme, render_badge, render_brand_bar

PAGES_DIR = Path(__file__).resolve().parent / "pages"

st.set_page_config(
    page_title="QueryMind BI",
    page_icon=":material/query_stats:",
    layout="wide",
    initial_sidebar_state="expanded",
)
inject_theme()

health: dict[str, object] | None = None
try:
    health = get_client().health()
except APIClientError:
    health = None

api_online = health is not None
providers = health.get("providers", {}) if isinstance(health, dict) else {}
primary = str(providers.get("primary", "manual")) if isinstance(providers, dict) else "manual"
counts = health.get("metadata_counts", {}) if isinstance(health, dict) else {}

with st.sidebar:
    st.markdown("### QueryMind")
    st.caption("Agentic BI Platform • Zero-Cost Stack")
    if api_online and isinstance(health, dict):
        st.markdown(
            render_badge("API Online", "ok") + render_badge(f"Mode: {primary}", "neutral"),
            unsafe_allow_html=True,
        )
        st.caption(
            f"Tables: {health.get('warehouse_tables', 0)} • "
            f"Queries: {counts.get('queries', 0)} • "
            f"Runs: {counts.get('agent_runs', 0)}"
        )
    else:
        st.markdown(render_badge("API Offline", "error"), unsafe_allow_html=True)
        st.caption("Start FastAPI on 127.0.0.1:8000")
    st.divider()

render_brand_bar(api_online=api_online, primary_provider=primary)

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