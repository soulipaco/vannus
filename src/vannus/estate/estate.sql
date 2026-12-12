-- Synthetic estate (DESIGN §7.8). All data is invented. amount is in cents.
-- No foreign keys are declared. {estate} is the configured estate alias.
CREATE SCHEMA IF NOT EXISTS {estate}.sales;
CREATE SCHEMA IF NOT EXISTS {estate}.finance;
CREATE SCHEMA IF NOT EXISTS {estate}.inventory;

CREATE TABLE {estate}.sales.customers AS
SELECT * FROM (VALUES
  (101, 10, 'north'), (110, 11, 'south'), (111, 11, 'south'), (120, 12, 'north'),
  (121, 12, 'north'), (130, 13, 'west'), (131, 13, 'west')
) AS t(customer_key, customer_id, region);

-- deprecated
CREATE TABLE {estate}.sales.customers_v1 AS
SELECT * FROM (VALUES
  (10, 'east'), (11, 'south'), (12, 'east'), (13, 'west')
) AS t(customer_id, region);

CREATE TABLE {estate}.sales.orders AS
SELECT order_id, customer_id, customer_key, amount, CAST(deleted_at AS TIMESTAMP) AS deleted_at FROM (VALUES
  (1, 10, 101, 1200, NULL), (2, 11, 111, 700, NULL), (3, 10, 101, 900, NULL), (4, 12, 121, 900, NULL),
  (5, 11, 111, 500, '2026-01-05'), (6, 13, 131, 300, NULL), (7, 10, 101, 500, NULL), (8, 13, 131, 250, NULL)
) AS t(order_id, customer_id, customer_key, amount, deleted_at);

CREATE TABLE {estate}.sales.order_lines AS
SELECT * FROM (VALUES
  (1, 1, 'blue'), (2, 1, 'blue'), (3, 2, 'blue'), (4, 3, 'green'), (5, 3, 'green'), (6, 3, 'green'),
  (7, 4, 'green'), (8, 5, 'blue'), (9, 6, 'red'), (10, 7, 'amber'), (11, 7, 'amber'), (12, 8, 'yellow')
) AS t(line_id, order_id, color);

-- role finance only
CREATE TABLE {estate}.finance.margins AS
SELECT * FROM (VALUES ('a', 0.2), ('b', 0.35)) AS t(product, margin_ratio);

CREATE TABLE {estate}.inventory.stock AS
SELECT * FROM (VALUES ('s1', 12), ('s2', 24)) AS t(sku, qty);
