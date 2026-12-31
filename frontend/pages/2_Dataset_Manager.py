import pandas as pd
import plotly.express as px
import streamlit as st

from frontend.client import APIClientError
from frontend.components import format_bytes, get_client, render_page_header

render_page_header(
    "Dataset Manager",
    "Upload CSV or Excel datasets, inspect DuckDB schemas, missing values, and column profiles.",
)

client = get_client()

with st.expander("Upload CSV or Excel Dataset", expanded=False):
    with st.form("upload_dataset_form", clear_on_submit=True):
        uploaded_file = st.file_uploader("Choose a .csv or .xlsx file", type=["csv", "xlsx"])
        u_col1, u_col2 = st.columns(2)
        custom_table = u_col1.text_input("Optional table name", placeholder="sales_q4")
        sheet_name = u_col2.text_input("Optional Excel sheet name", placeholder="Sheet1")
        submitted = st.form_submit_button("Ingest Dataset", type="primary")
    if submitted:
        if uploaded_file is None:
            st.warning("Select a CSV or Excel file before uploading.")
        else:
            with st.spinner("Validating and ingesting dataset into DuckDB..."):
                try:
                    res = client.upload_dataset(
                        filename=uploaded_file.name,
                        content=uploaded_file.getvalue(),
                        content_type=uploaded_file.type or "application/octet-stream",
                        table_name=custom_table or None,
                        sheet_name=sheet_name or None,
                    )
                    st.success(str(res.get("message", "Dataset uploaded.")))
                    st.rerun()
                except APIClientError as exc:
                    st.error(str(exc))

top_left, top_right = st.columns([4, 1])
with top_right:
    if st.button("Sync Warehouse"):
        try:
            sync_res = client.sync_datasets()
            registered = sync_res.get("registered_tables", [])
            if registered:
                st.success(f"Registered: {', '.join(registered)}")
            else:
                st.info("Warehouse metadata is already up to date.")
            st.rerun()
        except APIClientError as exc:
            st.error(str(exc))

try:
    datasets = client.list_datasets()
except APIClientError as exc:
    st.error(str(exc))
    st.stop()

if not datasets:
    st.info("No datasets loaded yet. Upload a CSV/Excel file above to get started.")
    st.stop()

with top_left:
    st.subheader(f"Loaded Datasets ({len(datasets)})")

summary_df = pd.DataFrame(datasets)[
    ["table_name", "source_type", "row_count", "column_count", "size_bytes", "original_filename"]
].copy()
summary_df["file_size"] = summary_df["size_bytes"].apply(lambda val: format_bytes(int(val)))
summary_df = summary_df.drop(columns=["size_bytes"])
st.dataframe(summary_df, use_container_width=True, hide_index=True)

table_names = [str(item["table_name"]) for item in datasets]
selected = st.selectbox("Inspect dataset", table_names)

try:
    detail = client.get_dataset(selected)
except APIClientError as exc:
    st.error(str(exc))
    st.stop()

m1, m2, m3, m4 = st.columns(4)
m1.metric("Rows", f"{int(detail.get('row_count', 0)):,}")
m2.metric("Columns", int(detail.get("column_count", 0)))
m3.metric("Source", str(detail.get("source_type", "")).upper())
m4.metric("Upload Size", format_bytes(int(detail.get("size_bytes", 0))))

tab_preview, tab_schema, tab_profile, tab_nulls = st.tabs(
    ["Preview", "Schema", "Column Statistics", "Missing Values"]
)

with tab_preview:
    limit = st.slider("Preview rows", min_value=5, max_value=100, value=25, step=5)
    try:
        preview = client.preview_dataset(selected, limit=limit)
        st.dataframe(
            pd.DataFrame(preview.get("rows", [])),
            use_container_width=True,
            hide_index=True,
        )
    except APIClientError as exc:
        st.error(str(exc))

with tab_schema:
    schema_cols = detail.get("columns", [])
    st.dataframe(pd.DataFrame(schema_cols), use_container_width=True, hide_index=True)

with tab_profile:
    profile = detail.get("profile", [])
    if profile:
        prof_rows = [
            {
                "column": p.get("name"),
                "dtype": p.get("dtype"),
                "non_null": p.get("non_null_count"),
                "nulls": p.get("null_count"),
                "distinct": p.get("distinct_count"),
                "min": p.get("min_value"),
                "max": p.get("max_value"),
                "mean": p.get("mean_value"),
                "median": p.get("median_value"),
                "std": p.get("std_value"),
            }
            for p in profile
        ]
        st.dataframe(pd.DataFrame(prof_rows), use_container_width=True, hide_index=True)
        cat_profiles = [p for p in profile if p.get("top_values")]
        if cat_profiles:
            chosen_col = st.selectbox(
                "Top categorical values",
                [str(p["name"]) for p in cat_profiles],
            )
            match = next(p for p in cat_profiles if str(p["name"]) == chosen_col)
            st.dataframe(
                pd.DataFrame(match["top_values"]),
                use_container_width=True,
                hide_index=True,
            )

with tab_nulls:
    profile = detail.get("profile", [])
    null_rows = [
        {
            "column": str(p.get("name")),
            "null_count": int(p.get("null_count", 0)),
            "null_pct": float(p.get("null_pct", 0.0)),
        }
        for p in profile
    ]
    null_df = pd.DataFrame(null_rows)
    st.dataframe(null_df, use_container_width=True, hide_index=True)
    if not null_df.empty and null_df["null_count"].sum() > 0:
        fig = px.bar(
            null_df,
            x="column",
            y="null_pct",
            title=f"Missing Values (%) — {selected}",
        )
        fig.update_layout(
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(0,0,0,0)",
        )
        st.plotly_chart(fig, use_container_width=True)
    else:
        st.success("Zero missing values detected in this dataset.")

st.divider()
with st.expander("Delete Dataset"):
    st.warning(f"Deleting `{selected}` drops the table permanently from DuckDB.")
    confirm = st.checkbox(f"Confirm deletion of {selected}")
    if st.button("Delete Dataset", disabled=not confirm):
        try:
            res = client.delete_dataset(selected)
            st.success(str(res.get("message", "Deleted.")))
            st.rerun()
        except APIClientError as exc:
            st.error(str(exc))