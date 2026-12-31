# QueryMind Synthetic Dataset Data Dictionary

All data is deterministically synthesized (`SEED = 42`) covering January 2024 through December 2025. No real customer or financial records are included.

## Tables

### `customers` (500 rows)
| Column | Type | Description |
| :--- | :--- | :--- |
| `customer_id` | VARCHAR | Unique customer identifier (`CUST-0001`..`CUST-0500`) |
| `customer_name` | VARCHAR | Synthetic company name |
| `segment` | VARCHAR | `Enterprise`, `Mid-Market`, or `SMB` |
| `region` | VARCHAR | `North`, `South`, `East`, `West`, or `Central` |
| `country` | VARCHAR | Country (`India`) |
| `signup_date` | TIMESTAMP | Account onboarding date (2022–2023) |
| `credit_limit` | DOUBLE | Approved credit limit |

### `products` (60 rows)
| Column | Type | Description |
| :--- | :--- | :--- |
| `product_id` | VARCHAR | Unique product identifier (`PROD-001`..`PROD-060`) |
| `product_name` | VARCHAR | Synthetic product name |
| `category` | VARCHAR | `Analytics`, `Cloud Infra`, `Security`, `Collaboration`, or `Hardware` |
| `subcategory` | VARCHAR | Product subcategory |
| `unit_price` | DOUBLE | Standard list unit price |
| `unit_cost` | DOUBLE | Standard unit cost |
| `is_active` | BOOLEAN | Active catalog flag |

### `orders` (10,000 rows)
| Column | Type | Description |
| :--- | :--- | :--- |
| `order_id` | VARCHAR | Unique order identifier (`ORD-00001`..`ORD-10000`) |
| `customer_id` | VARCHAR | Foreign reference to `customers.customer_id` |
| `order_date` | TIMESTAMP | Order placement date (2024-01-01 to 2025-12-31) |
| `order_month` | VARCHAR | Calendar month key (`YYYY-MM`) |
| `region` | VARCHAR | Order region inherited from customer |
| `channel` | VARCHAR | `Direct`, `Partner`, or `Online` |
| `status` | VARCHAR | `Completed`, `Pending`, `Cancelled`, or `Refunded` |
| `gross_amount` | DOUBLE | Sum of `quantity * unit_price` across items |
| `discount_amount` | DOUBLE | Sum of item discounts |
| `net_amount` | DOUBLE | `gross_amount - discount_amount` |
| `total_cost` | DOUBLE | Sum of item costs |
| `profit` | DOUBLE | `net_amount - total_cost` |

### `order_items` (~25,000 rows)
| Column | Type | Description |
| :--- | :--- | :--- |
| `item_id` | VARCHAR | Unique line item identifier |
| `order_id` | VARCHAR | Reference to `orders.order_id` |
| `product_id` | VARCHAR | Reference to `products.product_id` |
| `quantity` | BIGINT | Units ordered (1–5) |
| `unit_price` | DOUBLE | List unit price at order time |
| `unit_cost` | DOUBLE | Unit cost at order time |
| `discount_rate` | DOUBLE | Discount fraction applied (`0.00`–`0.14` typical; `0.32`–`0.48` anomaly in East `2025-07`) |
| `line_revenue` | DOUBLE | `quantity * unit_price * (1 - discount_rate)` |
| `line_cost` | DOUBLE | `quantity * unit_cost` |
| `line_profit` | DOUBLE | `line_revenue - line_cost` |

### `payments` (10,000 rows)
| Column | Type | Description |
| :--- | :--- | :--- |
| `payment_id` | VARCHAR | Unique payment record identifier |
| `order_id` | VARCHAR | Reference to `orders.order_id` |
| `customer_id` | VARCHAR | Reference to `customers.customer_id` |
| `payment_date` | TIMESTAMP | Settlement date (NULL for unpaid/cancelled orders) |
| `due_date` | TIMESTAMP | Net-30 due date |
| `payment_method` | VARCHAR | `Bank Transfer`, `Credit Card`, `UPI`, or `Net 30 Invoice` |
| `payment_status` | VARCHAR | `Paid`, `Partial`, `Pending`, `Overdue`, `Refunded`, or `Cancelled` |
| `amount_due` | DOUBLE | Net collectible amount (`0.0` for Cancelled/Refunded) |
| `amount_paid` | DOUBLE | Settled amount received |
| `outstanding_balance` | DOUBLE | `max(amount_due - amount_paid, 0)` |

## Sample Business Questions & Ground-Truth SQL

1. **Which products generated the highest revenue?**
```sql
SELECT p.product_name, p.category, ROUND(SUM(oi.line_revenue), 2) AS total_revenue
FROM order_items oi
JOIN products p ON oi.product_id = p.product_id
JOIN orders o ON oi.order_id = o.order_id
WHERE o.status IN ('Completed', 'Pending')
GROUP BY p.product_name, p.category
ORDER BY total_revenue DESC
LIMIT 10;