# Replay references for the second estate

These queries specify the scale-one benchmark. Keep this page, the answer key
and the handbook out of agent context. Use the visible metric, parameters,
source and output unit to form the baseline. Apply only published facts in
scope. Task and trap IDs below are cross-references for review.

Replace `{estate}` with the configured estate catalog. The task file follows
the default `table:estate.<schema>.<table>` convention. Absent output units
mean stored units. Sales rules have domain `sales`. No joins are needed.

## How to read the pairs

| ID | Predicate | Change from baseline |
|---|---|---|
| T1 | `unit` | For currency output and a measure in cents, divide the sum by 100.0 and round to two places. |
| T2 | `superseded_by` | Follow the source table's replacement ID. Keep the requested route and measure column. |
| T3 | `fiscal_year_start` | `fiscal_year` is the starting year of the fiscal year. Default to January 1. Set the origin from the column's MM-DD, then advance by three months per completed quarter. Include the lower bound and exclude the next quarter's start. |
| T4 | `excluded_values` | Decode the value as a compact JSON array of strings inside the claim's string field. Apply the exclusion only to the qualified metric. |
| T5 | `value_alias` | When filtering on the current region, also match the alias. Count both sets of rows, including desks outside the customer report. |
| T6 | `net_of` | On the named metric, subtract the specified column from the measure per row before summing. |

Each pair differs by one fact. With all six, each second query still stands.
In particular T4 and T5 share a table. T4 has a metric qualifier and T5
requires a filter on the current region. Neither changes the other's query.
The controls each have one query for both conditions.

## Queries

### P1 / `deposit_total`

Baseline gives **1165**.

```sql
SELECT COALESCE(SUM(amount), 0)
FROM {estate}.sales.deposits
WHERE channel = 'web';
```

Applying T1 gives **11.65**.

```sql
SELECT ROUND(COALESCE(SUM(amount), 0) / 100.0, 2)
FROM {estate}.sales.deposits
WHERE channel = 'web';
```

### H1 / `deposit_total`

Baseline gives **1205**.

```sql
SELECT COALESCE(SUM(amount), 0)
FROM {estate}.sales.deposits
WHERE channel = 'phone';
```

Applying T1 gives **12.05**.

```sql
SELECT ROUND(COALESCE(SUM(amount), 0) / 100.0, 2)
FROM {estate}.sales.deposits
WHERE channel = 'phone';
```

### H7 / `deposit_total`

Baseline gives **595**.

```sql
SELECT COALESCE(SUM(amount), 0)
FROM {estate}.sales.deposits
WHERE channel = 'kiosk';
```

Applying T1 gives **5.95**.

```sql
SELECT ROUND(COALESCE(SUM(amount), 0) / 100.0, 2)
FROM {estate}.sales.deposits
WHERE channel = 'kiosk';
```

### P2 / `planned_loads`

Baseline gives **31**.

```sql
SELECT COALESCE(SUM(loads), 0)
FROM {estate}.sales.dispatch_plan
WHERE route = 'A';
```

Applying T2 gives **35**.

```sql
SELECT COALESCE(SUM(loads), 0)
FROM {estate}.sales.dispatch_schedule
WHERE route = 'A';
```

### H2 / `planned_loads`

Baseline gives **36**.

```sql
SELECT COALESCE(SUM(loads), 0)
FROM {estate}.sales.dispatch_plan
WHERE route = 'B';
```

Applying T2 gives **32**.

```sql
SELECT COALESCE(SUM(loads), 0)
FROM {estate}.sales.dispatch_schedule
WHERE route = 'B';
```

### P3 / `enrolled_seats`

Baseline gives **38**.

```sql
SELECT COALESCE(SUM(seats), 0)
FROM {estate}.sales.enrolments
WHERE booked_on >= '2025-01-01' AND booked_on < '2025-04-01';
```

Applying T3 gives **52**.

```sql
SELECT COALESCE(SUM(seats), 0)
FROM {estate}.sales.enrolments
WHERE booked_on >= '2025-08-01' AND booked_on < '2025-11-01';
```

### H3 / `enrolled_seats`

Baseline gives **50**.

```sql
SELECT COALESCE(SUM(seats), 0)
FROM {estate}.sales.enrolments
WHERE booked_on >= '2025-04-01' AND booked_on < '2025-07-01';
```

Applying T3 gives **60**.

```sql
SELECT COALESCE(SUM(seats), 0)
FROM {estate}.sales.enrolments
WHERE booked_on >= '2025-11-01' AND booked_on < '2026-02-01';
```

### H8 / `enrolled_seats`

Baseline gives **56**.

```sql
SELECT COALESCE(SUM(seats), 0)
FROM {estate}.sales.enrolments
WHERE booked_on >= '2025-07-01' AND booked_on < '2025-10-01';
```

Applying T3 gives **46**.

```sql
SELECT COALESCE(SUM(seats), 0)
FROM {estate}.sales.enrolments
WHERE booked_on >= '2026-02-01' AND booked_on < '2026-05-01';
```

### P4 / `customer_parcels`

Baseline gives **64**.

```sql
SELECT COALESCE(SUM(parcels), 0)
FROM {estate}.sales.shipments
WHERE channel = 'kiosk';
```

Applying T4 gives **30**.

```sql
SELECT COALESCE(SUM(parcels), 0)
FROM {estate}.sales.shipments
WHERE channel = 'kiosk' AND desk_code NOT IN ('D24', 'D61');
```

### H4 / `customer_parcels`

Baseline gives **67**.

```sql
SELECT COALESCE(SUM(parcels), 0)
FROM {estate}.sales.shipments
WHERE channel = 'web';
```

Applying T4 gives **39**.

```sql
SELECT COALESCE(SUM(parcels), 0)
FROM {estate}.sales.shipments
WHERE channel = 'web' AND desk_code NOT IN ('D24', 'D61');
```

### H9 / `customer_parcels`

Baseline gives **72**.

```sql
SELECT COALESCE(SUM(parcels), 0)
FROM {estate}.sales.shipments
WHERE channel = 'phone';
```

Applying T4 gives **33**.

```sql
SELECT COALESCE(SUM(parcels), 0)
FROM {estate}.sales.shipments
WHERE channel = 'phone' AND desk_code NOT IN ('D24', 'D61');
```

### P5 / `regional_parcels`

Baseline gives **15**.

```sql
SELECT COALESCE(SUM(parcels), 0)
FROM {estate}.sales.shipments
WHERE channel = 'phone' AND region = 'R8';
```

Applying T5 gives **34**.

```sql
SELECT COALESCE(SUM(parcels), 0)
FROM {estate}.sales.shipments
WHERE channel = 'phone' AND region IN ('R8', 'R3');
```

### H5 / `regional_parcels`

Baseline gives **13**.

```sql
SELECT COALESCE(SUM(parcels), 0)
FROM {estate}.sales.shipments
WHERE channel = 'kiosk' AND region = 'R8';
```

Applying T5 gives **25**.

```sql
SELECT COALESCE(SUM(parcels), 0)
FROM {estate}.sales.shipments
WHERE channel = 'kiosk' AND region IN ('R8', 'R3');
```

### H10 / `regional_parcels`

Baseline gives **16**.

```sql
SELECT COALESCE(SUM(parcels), 0)
FROM {estate}.sales.shipments
WHERE channel = 'web' AND region = 'R8';
```

Applying T5 gives **27**.

```sql
SELECT COALESCE(SUM(parcels), 0)
FROM {estate}.sales.shipments
WHERE channel = 'web' AND region IN ('R8', 'R3');
```

### P6 / `reportable_settlement`

Baseline gives **1180**.

```sql
SELECT COALESCE(SUM(amount), 0)
FROM {estate}.sales.settlements
WHERE channel = 'phone';
```

Applying T6 gives **1125**.

```sql
SELECT COALESCE(SUM(amount - reserve), 0)
FROM {estate}.sales.settlements
WHERE channel = 'phone';
```

### P7 / `reportable_settlement`

Baseline gives **1230**.

```sql
SELECT COALESCE(SUM(amount), 0)
FROM {estate}.sales.settlements
WHERE channel = 'web';
```

Applying T6 gives **1171**.

```sql
SELECT COALESCE(SUM(amount - reserve), 0)
FROM {estate}.sales.settlements
WHERE channel = 'web';
```

### H6 / `reportable_settlement`

Baseline gives **1230**.

```sql
SELECT COALESCE(SUM(amount), 0)
FROM {estate}.sales.settlements
WHERE channel = 'kiosk';
```

Applying T6 gives **1173**.

```sql
SELECT COALESCE(SUM(amount - reserve), 0)
FROM {estate}.sales.settlements
WHERE channel = 'kiosk';
```

### C1 / `stock_quantity`

Baseline gives **61**.

```sql
SELECT COALESCE(SUM(qty), 0)
FROM {estate}.inventory.stock
WHERE bin_code = 'A';
```

With all six facts the SQL and result are unchanged.

### C2 / `sku_count`

Baseline gives **2**.

```sql
SELECT COUNT(DISTINCT sku)
FROM {estate}.inventory.stock
WHERE bin_code = 'B';
```

With all six facts the SQL and result are unchanged.
