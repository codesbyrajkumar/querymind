import math
import re
from collections import Counter

import numpy as np

DATE_STR_PATTERN = re.compile(r"^\d{4}-\d{2}(?:-\d{2})?(?:[T\s].*)?$")


def _is_number(value: object) -> bool:
    if isinstance(value, bool) or value is None:
        return False
    if isinstance(value, int | float):
        return math.isfinite(float(value))
    return False


def is_date_like_column(name: str, values: list[object]) -> bool:
    non_null = [v for v in values if v is not None]
    if not non_null:
        return False
    sample = non_null[:25]
    str_matches = sum(
        1 for v in sample if isinstance(v, str) and bool(DATE_STR_PATTERN.match(v.strip()))
    )
    if str_matches >= max(1, int(len(sample) * 0.8)):
        return True
    lowered = name.lower()
    if any(token in lowered for token in ("date", "month", "period", "quarter")):
        return all(isinstance(v, str) for v in sample)
    return False


def classify_columns(
    columns: list[str],
    rows: list[dict[str, object]],
) -> tuple[list[str], list[str], list[str]]:
    date_cols: list[str] = []
    numeric_cols: list[str] = []
    cat_cols: list[str] = []
    for col in columns:
        values = [row.get(col) for row in rows]
        non_null = [v for v in values if v is not None]
        if not non_null:
            continue
        if is_date_like_column(col, non_null):
            date_cols.append(col)
            continue
        num_count = sum(1 for v in non_null if _is_number(v))
        if num_count == len(non_null):
            numeric_cols.append(col)
        else:
            cat_cols.append(col)
    return date_cols, numeric_cols, cat_cols


def _round4(value: float) -> float:
    return round(float(value), 4)


def _compute_numeric_entry(
    col: str,
    rows: list[dict[str, object]],
) -> dict[str, object]:
    nums = [float(row[col]) for row in rows if _is_number(row.get(col))]
    null_count = len(rows) - len(nums)
    if not nums:
        return {"column": col, "count": 0, "null_count": null_count}
    arr = np.asarray(nums, dtype=float)
    q1 = float(np.percentile(arr, 25))
    q3 = float(np.percentile(arr, 75))
    iqr = q3 - q1
    outlier_values: list[float] = []
    if len(arr) >= 4 and iqr > 0:
        low = q1 - 1.5 * iqr
        high = q3 + 1.5 * iqr
        outlier_values = [_round4(v) for v in arr if v < low or v > high]
    std_val = float(np.std(arr, ddof=1)) if len(arr) > 1 else 0.0
    return {
        "column": col,
        "count": len(nums),
        "null_count": null_count,
        "sum": _round4(float(np.sum(arr))),
        "mean": _round4(float(np.mean(arr))),
        "median": _round4(float(np.median(arr))),
        "std": _round4(std_val),
        "min": _round4(float(np.min(arr))),
        "max": _round4(float(np.max(arr))),
        "q1": _round4(q1),
        "q3": _round4(q3),
        "outlier_count": len(outlier_values),
        "outlier_values": outlier_values[:5],
    }


def _compute_trend(
    time_col: str,
    metric_col: str,
    rows: list[dict[str, object]],
) -> dict[str, object] | None:
    pairs = [
        (str(row[time_col]), float(row[metric_col]))
        for row in rows
        if row.get(time_col) is not None and _is_number(row.get(metric_col))
    ]
    if len(pairs) < 2:
        return None
    pairs.sort(key=lambda item: item[0])
    start_period, start_val = pairs[0]
    end_period, end_val = pairs[-1]
    abs_change = end_val - start_val
    pct_change = (abs_change / abs(start_val) * 100.0) if start_val != 0 else None

    max_drop_period: str | None = None
    max_drop_pct: float | None = None
    max_gain_period: str | None = None
    max_gain_pct: float | None = None

    for idx in range(1, len(pairs)):
        prev_val = pairs[idx - 1][1]
        cur_period, cur_val = pairs[idx]
        if prev_val == 0:
            continue
        delta_pct = (cur_val - prev_val) / abs(prev_val) * 100.0
        if max_drop_pct is None or delta_pct < max_drop_pct:
            max_drop_pct = delta_pct
            max_drop_period = cur_period
        if max_gain_pct is None or delta_pct > max_gain_pct:
            max_gain_pct = delta_pct
            max_gain_period = cur_period

    if pct_change is not None:
        if pct_change > 2.0:
            direction = "upward"
        elif pct_change < -2.0:
            direction = "downward"
        else:
            direction = "flat"
    else:
        direction = "upward" if abs_change > 0 else ("downward" if abs_change < 0 else "flat")

    return {
        "time_column": time_col,
        "metric_column": metric_col,
        "periods": len(pairs),
        "start_period": start_period,
        "start_value": _round4(start_val),
        "end_period": end_period,
        "end_value": _round4(end_val),
        "abs_change": _round4(abs_change),
        "pct_change": _round4(pct_change) if pct_change is not None else None,
        "direction": direction,
        "max_drop_period": max_drop_period,
        "max_drop_pct": _round4(max_drop_pct) if max_drop_pct is not None else None,
        "max_gain_period": max_gain_period,
        "max_gain_pct": _round4(max_gain_pct) if max_gain_pct is not None else None,
    }


def _compute_concentration(
    label_col: str,
    metric_col: str,
    rows: list[dict[str, object]],
) -> dict[str, object] | None:
    totals: dict[str, float] = {}
    for row in rows:
        label = row.get(label_col)
        val = row.get(metric_col)
        if label is None or not _is_number(val):
            continue
        fval = float(val)
        if fval < 0:
            return None
        key = str(label)
        totals[key] = totals.get(key, 0.0) + fval
    grand_total = sum(totals.values())
    if len(totals) < 2 or grand_total <= 0:
        return None
    ranked = sorted(totals.items(), key=lambda item: item[1], reverse=True)
    top_label, top_val = ranked[0]
    top3_val = sum(val for _, val in ranked[:3])
    return {
        "label_column": label_col,
        "metric_column": metric_col,
        "top_label": top_label,
        "top_value": _round4(top_val),
        "total_value": _round4(grand_total),
        "top_share_pct": _round4((top_val / grand_total) * 100.0),
        "top3_share_pct": _round4((top3_val / grand_total) * 100.0),
    }


def compute_result_statistics(
    columns: list[str],
    rows: list[dict[str, object]],
) -> dict[str, object]:
    if not columns or not rows:
        return {
            "row_count": 0,
            "column_count": len(columns),
            "date_columns": [],
            "numeric_columns": [],
            "categorical_columns": [],
            "numeric_summary": [],
            "categorical_summary": [],
            "trend": None,
            "concentration": None,
        }

    date_cols, numeric_cols, cat_cols = classify_columns(columns, rows)
    numeric_summary = [_compute_numeric_entry(col, rows) for col in numeric_cols[:8]]

    categorical_summary: list[dict[str, object]] = []
    for col in cat_cols[:5]:
        counter = Counter(str(row[col]) for row in rows if row.get(col) is not None)
        top_items = [{"value": val, "count": cnt} for val, cnt in counter.most_common(5)]
        categorical_summary.append(
            {
                "column": col,
                "distinct_count": len(counter),
                "top_values": top_items,
            }
        )

    trend = (
        _compute_trend(date_cols[0], numeric_cols[0], rows)
        if date_cols and numeric_cols
        else None
    )
    concentration = (
        _compute_concentration(cat_cols[0], numeric_cols[0], rows)
        if cat_cols and numeric_cols
        else None
    )

    return {
        "row_count": len(rows),
        "column_count": len(columns),
        "date_columns": date_cols,
        "numeric_columns": numeric_cols,
        "categorical_columns": cat_cols,
        "numeric_summary": numeric_summary,
        "categorical_summary": categorical_summary,
        "trend": trend,
        "concentration": concentration,
    }


def build_deterministic_analysis(
    question: str,
    stats: dict[str, object],
    truncated: bool = False,
) -> dict[str, object]:
    row_count = int(stats.get("row_count", 0))
    if row_count == 0:
        return {
            "summary": "The query returned zero matching rows for this question.",
            "insights": ["No records matched the current filter criteria."],
            "anomalies": [],
            "recommendations": [
                "Review filter conditions or inspect dataset date and category ranges."
            ],
            "caveats": ["Deterministic fallback summary used."],
        }

    insights: list[str] = []
    anomalies: list[str] = []
    recommendations: list[str] = []
    caveats: list[str] = []

    numeric_summary = stats.get("numeric_summary", [])
    if isinstance(numeric_summary, list) and numeric_summary:
        primary = numeric_summary[0]
        if isinstance(primary, dict) and primary.get("count", 0) > 0:
            col = primary["column"]
            insights.append(
                f"{col} spans {primary['min']:,.2f} to {primary['max']:,.2f} "
                f"(mean {primary['mean']:,.2f}, median {primary['median']:,.2f})."
            )
            if row_count > 1:
                insights.append(f"Sum of {col} across returned rows is {primary['sum']:,.2f}.")
        for item in numeric_summary:
            if isinstance(item, dict) and int(item.get("outlier_count", 0)) > 0:
                samples = ", ".join(f"{val:,.2f}" for val in item.get("outlier_values", [])[:3])
                anomalies.append(
                    f"{item['column']} has {item['outlier_count']} IQR outlier(s) "
                    f"(sample: {samples})."
                )

    concentration = stats.get("concentration")
    if isinstance(concentration, dict):
        insights.append(
            f"{concentration['top_label']} leads {concentration['label_column']} with "
            f"{concentration['top_share_pct']:.2f}% of {concentration['metric_column']} "
            f"(top 3 share: {concentration['top3_share_pct']:.2f}%)."
        )
        if float(concentration.get("top_share_pct", 0.0)) >= 40.0:
            recommendations.append(
                f"Evaluate concentration risk around {concentration['top_label']} "
                f"({concentration['top_share_pct']:.2f}% share)."
            )

    trend = stats.get("trend")
    if isinstance(trend, dict):
        pct_text = (
            f"{trend['pct_change']:+.2f}%"
            if trend.get("pct_change") is not None
            else f"{trend['abs_change']:+,.2f}"
        )
        insights.append(
            f"{trend['metric_column']} moved {trend['direction']} from "
            f"{trend['start_period']} ({trend['start_value']:,.2f}) to "
            f"{trend['end_period']} ({trend['end_value']:,.2f}), change {pct_text}."
        )
        if trend.get("max_drop_period") and trend.get("max_drop_pct") is not None:
            if float(trend["max_drop_pct"]) <= -15.0:
                anomalies.append(
                    f"Sharpest drop in {trend['max_drop_period']} "
                    f"({trend['max_drop_pct']:.2f}% vs prior period)."
                )

    if anomalies:
        recommendations.append(
            "Drill into flagged outlier periods or segments to verify discount or cost drivers."
        )
    if truncated:
        caveats.append("Results were capped at the configured row limit before analysis.")
    caveats.append("Generated via deterministic statistical engine without LLM narration.")

    summary = (
        f"Analyzed {row_count} returned row(s) for '{question.strip()}'. "
        + (insights[0] if insights else "No numeric metrics were available to summarize.")
    )
    return {
        "summary": summary[:1000],
        "insights": insights[:8],
        "anomalies": anomalies[:6],
        "recommendations": recommendations[:6],
        "caveats": caveats[:5],
    }