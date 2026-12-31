from pathlib import Path

import numpy as np
import pandas as pd

from backend.app.core.config import PROJECT_ROOT
from backend.app.db.metadata import init_metadata_db
from backend.app.db.warehouse import init_warehouse
from backend.app.services.ingestion import ingest_dataframe

SEED = 42
NUM_CUSTOMERS = 500
NUM_PRODUCTS = 60
NUM_ORDERS = 10000

REGIONS = ["North", "South", "East", "West", "Central"]
REGION_WEIGHTS = [0.24, 0.22, 0.18, 0.21, 0.15]
SEGMENTS = ["Enterprise", "Mid-Market", "SMB"]
SEGMENT_WEIGHTS = [0.20, 0.35, 0.45]
CHANNELS = ["Direct", "Partner", "Online"]
CHANNEL_WEIGHTS = [0.35, 0.25, 0.40]
PAYMENT_METHODS = ["Bank Transfer", "Credit Card", "UPI", "Net 30 Invoice"]
PAYMENT_WEIGHTS = [0.30, 0.28, 0.22, 0.20]

COMPANY_PREFIXES = [
    "Apex",
    "Vertex",
    "Nova",
    "Atlas",
    "Summit",
    "Orbit",
    "Cobalt",
    "Kestrel",
    "Prime",
    "Meridian",
    "Orion",
    "Harbor",
    "Beacon",
    "Crest",
    "Vanguard",
    "Helix",
    "Quantum",
    "Pulse",
    "Nimbus",
    "Horizon",
]

COMPANY_SUFFIXES = [
    "Analytics",
    "Systems",
    "Technologies",
    "Retail",
    "Logistics",
    "Health",
    "Capital",
    "Networks",
    "Dynamics",
    "Solutions",
    "Enterprises",
    "Industries",
    "Labs",
    "Group",
    "Digital",
]

CATEGORY_SPECS = {
    "Analytics": ("BI Platform", "Forecasting Suite", 420.0, 1400.0, 0.30),
    "Cloud Infra": ("Compute Node", "Storage Tier", 300.0, 1800.0, 0.42),
    "Security": ("Identity Guard", "Endpoint Shield", 250.0, 1100.0, 0.34),
    "Collaboration": ("Team Workspace", "Document Hub", 90.0, 480.0, 0.28),
    "Hardware": ("Edge Gateway", "POS Terminal", 180.0, 950.0, 0.62),
}


def generate_customers(rng: np.random.Generator) -> pd.DataFrame:
    signup_start = np.datetime64("2022-01-01")
    signup_offsets = rng.integers(0, 730, size=NUM_CUSTOMERS)
    signup_dates = pd.to_datetime(signup_start + signup_offsets.astype("timedelta64[D]"))
    segments = rng.choice(SEGMENTS, size=NUM_CUSTOMERS, p=SEGMENT_WEIGHTS)
    regions = rng.choice(REGIONS, size=NUM_CUSTOMERS, p=REGION_WEIGHTS)
    credit_map = {"Enterprise": 120000.0, "Mid-Market": 45000.0, "SMB": 15000.0}
    names = [
        f"{COMPANY_PREFIXES[i % len(COMPANY_PREFIXES)]} "
        f"{COMPANY_SUFFIXES[(i * 7) % len(COMPANY_SUFFIXES)]} {i + 1:03d}"
        for i in range(NUM_CUSTOMERS)
    ]
    credit_limits = [
        round(float(credit_map[seg] * rng.uniform(0.8, 1.3)), 2) for seg in segments
    ]
    return pd.DataFrame(
        {
            "customer_id": [f"CUST-{i + 1:04d}" for i in range(NUM_CUSTOMERS)],
            "customer_name": names,
            "segment": segments,
            "region": regions,
            "country": ["India"] * NUM_CUSTOMERS,
            "signup_date": signup_dates,
            "credit_limit": credit_limits,
        }
    )


def generate_products(rng: np.random.Generator) -> pd.DataFrame:
    categories = list(CATEGORY_SPECS.keys())
    rows: list[dict[str, object]] = []
    for idx in range(NUM_PRODUCTS):
        category = categories[idx % len(categories)]
        sub_a, sub_b, low, high, cost_ratio = CATEGORY_SPECS[category]
        subcategory = sub_a if (idx // len(categories)) % 2 == 0 else sub_b
        unit_price = round(float(rng.uniform(low, high)), 2)
        unit_cost = round(float(unit_price * rng.uniform(cost_ratio - 0.06, cost_ratio + 0.08)), 2)
        rows.append(
            {
                "product_id": f"PROD-{idx + 1:03d}",
                "product_name": f"{subcategory} {idx + 1:02d}",
                "category": category,
                "subcategory": subcategory,
                "unit_price": unit_price,
                "unit_cost": unit_cost,
                "is_active": bool(idx % 17 != 0),
            }
        )
    return pd.DataFrame(rows)


def _sample_order_dates(rng: np.random.Generator) -> pd.Series:
    months = pd.date_range("2024-01-01", "2025-12-01", freq="MS")
    weights = np.array(
        [
            0.80,
            0.82,
            0.90,
            0.88,
            0.92,
            0.95,
            0.94,
            0.96,
            1.02,
            1.15,
            1.28,
            1.35,
            0.92,
            0.95,
            1.02,
            1.04,
            1.08,
            1.12,
            1.10,
            1.16,
            1.20,
            1.34,
            1.48,
            1.56,
        ],
        dtype=float,
    )
    weights = weights / weights.sum()
    chosen_months = rng.choice(len(months), size=NUM_ORDERS, p=weights)
    dates = []
    for month_idx in chosen_months:
        base = months[int(month_idx)]
        day = int(rng.integers(0, int(base.days_in_month)))
        dates.append(base + pd.Timedelta(days=day))
    return pd.Series(pd.to_datetime(dates))


def generate_orders_items_payments(
    rng: np.random.Generator,
    customers: pd.DataFrame,
    products: pd.DataFrame,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    order_dates = _sample_order_dates(rng)
    order_dates = order_dates.sort_values().reset_index(drop=True)
    cust_idx = rng.integers(0, len(customers), size=NUM_ORDERS)
    cust_ids = customers["customer_id"].to_numpy()[cust_idx]
    cust_regions = customers["region"].to_numpy()[cust_idx]
    channels = rng.choice(CHANNELS, size=NUM_ORDERS, p=CHANNEL_WEIGHTS)
    statuses = rng.choice(
        ["Completed", "Pending", "Cancelled", "Refunded"],
        size=NUM_ORDERS,
        p=[0.81, 0.09, 0.06, 0.04],
    )
    prod_ids = products["product_id"].to_numpy()
    prod_prices = products["unit_price"].to_numpy()
    prod_costs = products["unit_cost"].to_numpy()

    order_rows: list[dict[str, object]] = []
    item_rows: list[dict[str, object]] = []
    payment_rows: list[dict[str, object]] = []
    item_counter = 1

    for idx in range(NUM_ORDERS):
        order_id = f"ORD-{idx + 1:05d}"
        customer_id = str(cust_ids[idx])
        region = str(cust_regions[idx])
        order_date = order_dates[idx]
        order_month = order_date.strftime("%Y-%m")
        status = str(statuses[idx])
        channel = str(channels[idx])
        n_items = int(rng.integers(1, 5))
        selected_products = rng.choice(len(products), size=n_items, replace=False)

        gross_total = 0.0
        discount_total = 0.0
        net_total = 0.0
        cost_total = 0.0

        is_anomaly_slice = order_month == "2025-07" and region == "East"
        for p_idx in selected_products:
            quantity = int(rng.integers(1, 6))
            unit_price = float(prod_prices[p_idx])
            unit_cost = float(prod_costs[p_idx])
            if is_anomaly_slice:
                discount_rate = round(float(rng.uniform(0.32, 0.48)), 4)
            else:
                discount_rate = round(float(rng.uniform(0.0, 0.14)), 4)
            line_gross = round(quantity * unit_price, 2)
            line_discount = round(line_gross * discount_rate, 2)
            line_revenue = round(line_gross - line_discount, 2)
            line_cost = round(quantity * unit_cost, 2)
            line_profit = round(line_revenue - line_cost, 2)

            gross_total += line_gross
            discount_total += line_discount
            net_total += line_revenue
            cost_total += line_cost

            item_rows.append(
                {
                    "item_id": f"ITM-{item_counter:06d}",
                    "order_id": order_id,
                    "product_id": str(prod_ids[p_idx]),
                    "quantity": quantity,
                    "unit_price": unit_price,
                    "unit_cost": unit_cost,
                    "discount_rate": discount_rate,
                    "line_revenue": line_revenue,
                    "line_cost": line_cost,
                    "line_profit": line_profit,
                }
            )
            item_counter += 1

        gross_total = round(gross_total, 2)
        discount_total = round(discount_total, 2)
        net_total = round(net_total, 2)
        cost_total = round(cost_total, 2)
        profit_total = round(net_total - cost_total, 2)

        order_rows.append(
            {
                "order_id": order_id,
                "customer_id": customer_id,
                "order_date": order_date,
                "order_month": order_month,
                "region": region,
                "channel": channel,
                "status": status,
                "gross_amount": gross_total,
                "discount_amount": discount_total,
                "net_amount": net_total,
                "total_cost": cost_total,
                "profit": profit_total,
            }
        )

        due_date = order_date + pd.Timedelta(days=30)
        method = str(rng.choice(PAYMENT_METHODS, p=PAYMENT_WEIGHTS))
        if status == "Cancelled":
            payment_status = "Cancelled"
            amount_due = 0.0
            amount_paid = 0.0
            payment_date: object = pd.NaT
        elif status == "Refunded":
            payment_status = "Refunded"
            amount_due = 0.0
            amount_paid = 0.0
            payment_date = order_date + pd.Timedelta(days=int(rng.integers(5, 25)))
        elif status == "Pending":
            is_overdue = bool(rng.random() < 0.45)
            payment_status = "Overdue" if is_overdue else "Pending"
            amount_due = net_total
            amount_paid = 0.0
            payment_date = pd.NaT
        else:
            if rng.random() < 0.07:
                payment_status = "Partial"
                amount_due = net_total
                amount_paid = round(net_total * float(rng.uniform(0.35, 0.75)), 2)
                payment_date = order_date + pd.Timedelta(days=int(rng.integers(2, 20)))
            else:
                payment_status = "Paid"
                amount_due = net_total
                amount_paid = net_total
                payment_date = order_date + pd.Timedelta(days=int(rng.integers(1, 28)))

        outstanding = round(max(amount_due - amount_paid, 0.0), 2)
        payment_rows.append(
            {
                "payment_id": f"PAY-{idx + 1:05d}",
                "order_id": order_id,
                "customer_id": customer_id,
                "payment_date": payment_date,
                "due_date": due_date,
                "payment_method": method,
                "payment_status": payment_status,
                "amount_due": amount_due,
                "amount_paid": amount_paid,
                "outstanding_balance": outstanding,
            }
        )

    orders_df = pd.DataFrame(order_rows)
    items_df = pd.DataFrame(item_rows)
    payments_df = pd.DataFrame(payment_rows)
    payments_df["payment_date"] = pd.to_datetime(payments_df["payment_date"])
    return orders_df, items_df, payments_df


def export_csv_artifacts(tables: dict[str, pd.DataFrame], out_dir: Path) -> dict[str, int]:
    out_dir.mkdir(parents=True, exist_ok=True)
    sizes: dict[str, int] = {}
    for name, df in tables.items():
        csv_path = out_dir / f"{name}.csv"
        df.to_csv(csv_path, index=False)
        sizes[name] = csv_path.stat().st_size
    sample_xlsx = out_dir / "customers_sample.xlsx"
    tables["customers"].head(100).to_excel(sample_xlsx, index=False, engine="openpyxl")
    return sizes


def main() -> None:
    rng = np.random.default_rng(SEED)
    init_warehouse()
    init_metadata_db()

    customers = generate_customers(rng)
    products = generate_products(rng)
    orders, order_items, payments = generate_orders_items_payments(rng, customers, products)

    tables = {
        "customers": customers,
        "products": products,
        "orders": orders,
        "order_items": order_items,
        "payments": payments,
    }
    generated_dir = PROJECT_ROOT / "data" / "generated"
    sizes = export_csv_artifacts(tables, generated_dir)

    for name, df in tables.items():
        record = ingest_dataframe(
            df=df,
            table_name=name,
            original_filename=f"{name}.csv",
            source_type="synthetic",
            size_bytes=sizes[name],
        )
        print(f"Loaded {record['table_name']}: {record['row_count']} rows")

    print(f"Exported CSVs and customers_sample.xlsx to {generated_dir}")


if __name__ == "__main__":
    main()