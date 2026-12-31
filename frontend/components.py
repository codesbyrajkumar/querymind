import html
import os

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from frontend.client import QueryMindClient
from frontend.local_client import LocalQueryMindClient

CUSTOM_CSS = """
<style>
[data-testid="stMainBlockContainer"],
.block-container {
    padding-top: 3.1rem;
    padding-bottom: 2rem;
}
.qm-topbar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    flex-wrap: wrap;
    gap: 0.75rem;
    padding: 0.7rem 1.05rem;
    border-radius: 12px;
    border: 1px solid rgba(16, 185, 129, 0.28);
    background: linear-gradient(
        90deg,
        rgba(16, 185, 129, 0.12) 0%,
        rgba(15, 23, 42, 0.04) 65%,
        rgba(100, 116, 139, 0.06) 100%
    );
    margin-bottom: 0.9rem;
}
.qm-brand-group {
    display: flex;
    align-items: center;
    gap: 0.75rem;
}
.qm-logo-mark {
    width: 38px;
    height: 38px;
    border-radius: 10px;
    background: linear-gradient(135deg, #10b981 0%, #0ea5e9 100%);
    color: #0b1120;
    display: flex;
    align-items: center;
    justify-content: center;
    font-weight: 800;
    font-size: 0.98rem;
    letter-spacing: -0.03em;
    flex-shrink: 0;
}
.qm-brand-name {
    font-size: 1.35rem;
    font-weight: 800;
    letter-spacing: -0.025em;
    line-height: 1.1;
    margin: 0;
}
.qm-brand-tagline {
    font-size: 0.8rem;
    opacity: 0.76;
    margin-top: 0.12rem;
}
.qm-topbar-meta {
    display: flex;
    align-items: center;
    gap: 0.35rem;
    flex-wrap: wrap;
}
.qm-header {
    padding: 0.1rem 0 0.75rem 0;
    border-bottom: 1px solid rgba(128, 128, 128, 0.25);
    margin-bottom: 0.95rem;
}
.qm-title {
    font-size: 1.85rem;
    font-weight: 700;
    letter-spacing: -0.02em;
    margin: 0;
}
.qm-subtitle {
    font-size: 0.95rem;
    opacity: 0.78;
    margin-top: 0.25rem;
}
.qm-badge {
    display: inline-block;
    padding: 0.18rem 0.6rem;
    border-radius: 999px;
    font-size: 0.78rem;
    font-weight: 600;
    margin-right: 0.35rem;
    border: 1px solid transparent;
}
.qm-badge-ok {
    background: rgba(16, 185, 129, 0.16);
    color: rgb(16, 185, 129);
    border-color: rgba(16, 185, 129, 0.35);
}
.qm-badge-warn {
    background: rgba(245, 158, 11, 0.16);
    color: rgb(217, 119, 6);
    border-color: rgba(245, 158, 11, 0.35);
}
.qm-badge-error {
    background: rgba(239, 68, 68, 0.16);
    color: rgb(239, 68, 68);
    border-color: rgba(239, 68, 68, 0.35);
}
.qm-badge-neutral {
    background: rgba(100, 116, 139, 0.16);
    color: rgb(100, 116, 139);
    border-color: rgba(100, 116, 139, 0.35);
}
.qm-card {
    border: 1px solid rgba(128, 128, 128, 0.22);
    border-radius: 10px;
    padding: 0.9rem 1.05rem;
    background: rgba(128, 128, 128, 0.05);
    margin-bottom: 0.75rem;
}
</style>
"""


def is_api_mode() -> bool:
    mode = os.getenv("QUERYMIND_MODE", "").strip().lower()
    if mode == "api":
        return True
    if mode == "local":
        return False
    return bool(os.getenv("QUERYMIND_API_URL", "").strip())


def get_client() -> QueryMindClient | LocalQueryMindClient:
    if is_api_mode():
        return QueryMindClient()
    return LocalQueryMindClient()


def inject_theme() -> None:
    st.markdown(CUSTOM_CSS, unsafe_allow_html=True)


def render_brand_bar(
    api_online: bool = True,
    primary_provider: str = "gemini",
    byok_mode: bool = False,
    key_ready: bool = False,
) -> None:
    if byok_mode:
        status_badge = (
            render_badge("BYOK Key Ready", "ok")
            if key_ready
            else render_badge("Add Key or Use SQL Mode", "warn")
        )
        mode_badge = render_badge(f"Provider: {primary_provider.upper()}", "neutral")
    else:
        status_badge = (
            render_badge("API Online", "ok")
            if api_online
            else render_badge("API Offline", "error")
        )
        mode_badge = (
            render_badge(f"Provider: {primary_provider.upper()}", "neutral")
            if api_online
            else render_badge("Backend Unavailable", "warn")
        )
    html_block = (
        '<div class="qm-topbar">'
        '<div class="qm-brand-group">'
        '<div class="qm-logo-mark">QM</div>'
        "<div>"
        '<div class="qm-brand-name">QueryMind</div>'
        '<div class="qm-brand-tagline">Agentic Business Intelligence Platform</div>'
        "</div>"
        "</div>"
        f'<div class="qm-topbar-meta">{status_badge}{mode_badge}</div>'
        "</div>"
    )
    st.markdown(html_block, unsafe_allow_html=True)


def render_page_header(title: str, subtitle: str) -> None:
    safe_title = html.escape(title)
    safe_sub = html.escape(subtitle)
    st.markdown(
        f'<div class="qm-header">'
        f'<div class="qm-title">{safe_title}</div>'
        f'<div class="qm-subtitle">{safe_sub}</div>'
        f"</div>",
        unsafe_allow_html=True,
    )


def render_badge(label: str, tone: str = "neutral") -> str:
    safe_tone = tone if tone in {"ok", "warn", "error", "neutral"} else "neutral"
    return f'<span class="qm-badge qm-badge-{safe_tone}">{html.escape(label)}</span>'


def format_bytes(size_bytes: int) -> str:
    if size_bytes < 1024:
        return f"{size_bytes} B"
    if size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f} KB"
    return f"{size_bytes / (1024 * 1024):.2f} MB"


def rows_to_csv_bytes(
    rows: list[dict[str, object]],
    columns: list[str] | None = None,
) -> bytes:
    if not rows:
        header = ",".join(columns) if columns else ""
        return (header + "\n").encode("utf-8") if header else b""
    df = pd.DataFrame(rows)
    if columns:
        ordered = [col for col in columns if col in df.columns]
        if ordered:
            df = df[ordered]
    return df.to_csv(index=False).encode("utf-8")


def build_chart_figure(
    spec: dict[str, object] | None,
    rows: list[dict[str, object]],
) -> go.Figure | None:
    if not spec or not rows:
        return None
    df = pd.DataFrame(rows)
    if df.empty:
        return None

    chart_type = str(spec.get("chart_type", "")).lower()
    title = str(spec.get("title") or "Query Results")
    x_col = spec.get("x_column")
    y_col = spec.get("y_column")
    color_col = spec.get("color_column")

    x_name = str(x_col) if x_col and str(x_col) in df.columns else None
    y_name = str(y_col) if y_col and str(y_col) in df.columns else None
    c_name = str(color_col) if color_col and str(color_col) in df.columns else None

    if chart_type == "bar" and x_name and y_name:
        fig = px.bar(df, x=x_name, y=y_name, color=c_name, title=title)
    elif chart_type == "line" and x_name and y_name:
        ordered = df.sort_values(by=x_name)
        fig = px.line(ordered, x=x_name, y=y_name, color=c_name, markers=True, title=title)
    elif chart_type == "scatter" and x_name and y_name:
        fig = px.scatter(df, x=x_name, y=y_name, color=c_name, title=title)
    elif chart_type == "pie" and x_name and y_name:
        fig = px.pie(df, names=x_name, values=y_name, title=title)
    elif chart_type == "histogram" and x_name:
        fig = px.histogram(df, x=x_name, color=c_name, title=title)
    else:
        return None

    fig.update_layout(
        margin={"l": 28, "r": 20, "t": 50, "b": 32},
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        legend={"orientation": "h", "yanchor": "bottom", "y": -0.25},
    )
    return fig


def render_chart_section(
    spec: dict[str, object] | None,
    rows: list[dict[str, object]],
) -> None:
    fig = build_chart_figure(spec, rows)
    if fig is None or not spec:
        st.info("No chart generated for this result shape.")
        return
    gen_by = str(spec.get("generated_by", "deterministic"))
    chart_type = str(spec.get("chart_type", "")).upper()
    reason = str(spec.get("reason", ""))
    st.markdown(
        render_badge(f"Chart: {chart_type}", "neutral") + render_badge(f"Source: {gen_by}", "ok"),
        unsafe_allow_html=True,
    )
    st.plotly_chart(fig, use_container_width=True)
    if reason:
        st.caption(reason)


def render_analysis_section(analysis: dict[str, object] | None) -> None:
    if not analysis:
        st.info("No analysis available.")
        return
    gen_by = str(analysis.get("generated_by", "deterministic"))
    tone = "ok" if gen_by == "llm" else "warn"
    st.markdown(render_badge(f"Insights: {gen_by}", tone), unsafe_allow_html=True)
    st.markdown(
        f'<div class="qm-card">{html.escape(str(analysis.get("summary", "")))}</div>',
        unsafe_allow_html=True,
    )

    col_left, col_right = st.columns(2)
    insights = analysis.get("insights") or []
    anomalies = analysis.get("anomalies") or []
    recommendations = analysis.get("recommendations") or []
    caveats = analysis.get("caveats") or []

    with col_left:
        st.markdown("**Key Findings**")
        if insights:
            for item in insights:
                st.markdown(f"- {item}")
        else:
            st.caption("No key findings listed.")
        if anomalies:
            st.markdown("**Detected Anomalies**")
            for item in anomalies:
                st.warning(str(item))

    with col_right:
        st.markdown("**Recommendations**")
        if recommendations:
            for item in recommendations:
                st.markdown(f"- {item}")
        else:
            st.caption("No specific recommendations flagged.")
        if caveats:
            st.markdown("**Caveats**")
            for item in caveats:
                st.caption(f"- {item}")


def render_agent_trace(
    statuses: list[dict[str, object]],
    traces: list[dict[str, object]],
) -> None:
    if statuses:
        st.markdown("**Agent Execution Timeline**")
        st.dataframe(pd.DataFrame(statuses), use_container_width=True, hide_index=True)
    if traces:
        st.markdown("**Tool Call Trace**")
        st.dataframe(pd.DataFrame(traces), use_container_width=True, hide_index=True)
    if not statuses and not traces:
        st.caption("No execution trace recorded.")