import pandas as pd
import streamlit as st

from frontend.client import APIClientError
from frontend.components import (
    get_client,
    render_badge,
    render_page_header,
    rows_to_csv_bytes,
)

SAMPLE_QUERIES = {
    "Revenue by region": (
        "SELECT region, COUNT(*) AS orders_count, "
        "ROUND(SUM(net_amount), 2) AS total_revenue, "
        "ROUND(SUM(profit), 2) AS total_profit\n"
        "FROM orders\n"
        "WHERE status IN ('Completed', 'Pending')\n"
        "GROUP BY region\n"
        "ORDER BY total_revenue DESC"
    ),
    "Top 10 products by revenue": (
        "SELECT p.product_name, p.category, "
        "ROUND(SUM(oi.line_revenue), 2) AS total_revenue\n"
        "FROM order_items oi\n"
        "JOIN products p ON oi.product_id = p.product_id\n"
        "JOIN orders o ON oi.order_id = o.order_id\n"
        "WHERE o.status IN ('Completed', 'Pending')\n"
        "GROUP BY p.product_name, p.category\n"
        "ORDER BY total_revenue DESC\n"
        "LIMIT 10"
    ),
    "Top customers by outstanding balance": (
        "SELECT c.customer_name, c.segment, c.region, "
        "ROUND(SUM(p.outstanding_balance), 2) AS outstanding\n"
        "FROM payments p\n"
        "JOIN customers c ON p.customer_id = c.customer_id\n"
        "GROUP BY c.customer_name, c.segment, c.region\n"
        "HAVING SUM(p.outstanding_balance) > 0\n"
        "ORDER BY outstanding DESC\n"
        "LIMIT 10"
    ),
    "Discount anomaly check": (
        "SELECT order_month, region, "
        "ROUND(SUM(discount_amount) * 100.0 / NULLIF(SUM(gross_amount), 0), 2) AS discount_pct, "
        "ROUND(SUM(profit) * 100.0 / NULLIF(SUM(net_amount), 0), 2) AS margin_pct\n"
        "FROM orders\n"
        "WHERE status IN ('Completed', 'Pending')\n"
        "GROUP BY order_month, region\n"
        "ORDER BY discount_pct DESC\n"
        "LIMIT 10"
    ),
}

render_page_header(
    "SQL Explorer",
    "Validate and run read-only DuckDB SELECT queries directly — full fallback when AI is offline.",
)

client = get_client()

if "sql_editor_text" not in st.session_state:
    st.session_state["sql_editor_text"] = next(iter(SAMPLE_QUERIES.values()))

left, right = st.columns([3, 1.2])

with right:
    st.subheader("Authorized Schema")
    try:
        schema_data = client.get_schema()
        tables = schema_data.get("tables", [])
        if tables:
            for tbl in tables:
                label = f"{tbl['table_name']} ({int(tbl['row_count']):,} rows)"
                with st.expander(label):
                    col_df = pd.DataFrame(tbl.get("columns", []))
                    st.dataframe(col_df, use_container_width=True, hide_index=True)
        else:
            st.info("No tables loaded yet.")
    except APIClientError as exc:
        st.error(str(exc))

    st.subheader("Load Sample Query")
    sample_name = st.selectbox("Template", list(SAMPLE_QUERIES.keys()))
    if st.button("Insert Template", use_container_width=True):
        st.session_state["sql_editor_text"] = SAMPLE_QUERIES[sample_name]
        st.rerun()

with left:
    sql_input = st.text_area(
        "Read-only SQL (DuckDB dialect)",
        key="sql_editor_text",
        height=210,
    )
    b1, b2, b3 = st.columns([1, 1, 1.4])
    max_rows = b3.number_input("Row limit", min_value=1, max_value=5000, value=500, step=50)
    validate_clicked = b1.button("Validate SQL", use_container_width=True)
    execute_clicked = b2.button("Run Query", type="primary", use_container_width=True)

    if validate_clicked:
        try:
            res = client.validate_sql(sql_input, max_rows=int(max_rows))
            if res.get("valid"):
                tables_txt = ", ".join(res.get("tables_used", []))
                st.success(
                    f"Valid SELECT query • Tables: {tables_txt} • "
                    f"Applied limit: {res.get('applied_limit')}"
                )
                st.code(str(res.get("normalized_sql", "")), language="sql")
            else:
                st.error(f"Blocked ({res.get('rule')}): {res.get('error_message')}")
        except APIClientError as exc:
            st.error(str(exc))

    if execute_clicked:
        with st.spinner("Validating and executing query on read-only DuckDB..."):
            try:
                exec_res = client.execute_sql(sql_input, max_rows=int(max_rows))
                st.session_state["last_sql_result"] = exec_res
            except APIClientError as exc:
                st.session_state.pop("last_sql_result", None)
                st.error(str(exc))

    last_result = st.session_state.get("last_sql_result")
    if isinstance(last_result, dict):
        rows = list(last_result.get("rows", []))
        columns = list(last_result.get("columns", []))
        latency = float(last_result.get("latency_ms", 0.0))
        truncated = bool(last_result.get("truncated", False))
        badges = (
            render_badge(f"{len(rows)} rows", "ok")
            + render_badge(f"{latency:.1f} ms", "neutral")
        )
        if truncated:
            badges += render_badge("TRUNCATED", "warn")
        st.markdown(badges, unsafe_allow_html=True)
        if rows:
            st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
            st.download_button(
                "Export Results as CSV",
                data=rows_to_csv_bytes(rows, columns),
                file_name="querymind_sql_export.csv",
                mime="text/csv",
            )
        else:
            st.info("Query executed successfully and returned zero rows.")