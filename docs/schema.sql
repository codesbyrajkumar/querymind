CREATE TABLE customers (
    customer_id VARCHAR,
    customer_name VARCHAR,
    segment VARCHAR,
    region VARCHAR,
    country VARCHAR,
    signup_date TIMESTAMP,
    credit_limit DOUBLE
);

CREATE TABLE products (
    product_id VARCHAR,
    product_name VARCHAR,
    category VARCHAR,
    subcategory VARCHAR,
    unit_price DOUBLE,
    unit_cost DOUBLE,
    is_active BOOLEAN
);

CREATE TABLE orders (
    order_id VARCHAR,
    customer_id VARCHAR,
    order_date TIMESTAMP,
    order_month VARCHAR,
    region VARCHAR,
    channel VARCHAR,
    status VARCHAR,
    gross_amount DOUBLE,
    discount_amount DOUBLE,
    net_amount DOUBLE,
    total_cost DOUBLE,
    profit DOUBLE
);

CREATE TABLE order_items (
    item_id VARCHAR,
    order_id VARCHAR,
    product_id VARCHAR,
    quantity BIGINT,
    unit_price DOUBLE,
    unit_cost DOUBLE,
    discount_rate DOUBLE,
    line_revenue DOUBLE,
    line_cost DOUBLE,
    line_profit DOUBLE
);

CREATE TABLE payments (
    payment_id VARCHAR,
    order_id VARCHAR,
    customer_id VARCHAR,
    payment_date TIMESTAMP,
    due_date TIMESTAMP,
    payment_method VARCHAR,
    payment_status VARCHAR,
    amount_due DOUBLE,
    amount_paid DOUBLE,
    outstanding_balance DOUBLE
);