CREATE SCHEMA IF NOT EXISTS {estate}.sales;
CREATE SCHEMA IF NOT EXISTS {estate}.finance;
CREATE SCHEMA IF NOT EXISTS {estate}.inventory;

CREATE TABLE {estate}.sales.deposits AS
SELECT * FROM (VALUES
  (101, 'web', 645), (102, 'kiosk', 230), (103, 'phone', 480),
  (104, 'kiosk', 365), (105, 'web', 520), (106, 'phone', 725)
) AS t(deposit_id, channel, amount);

CREATE TABLE {estate}.sales.dispatch_plan AS
SELECT * FROM (VALUES
  (21, 'A', 14), (22, 'B', 25), (23, 'A', 17), (24, 'B', 11)
) AS t(batch_id, route, loads);

CREATE TABLE {estate}.sales.dispatch_schedule AS
SELECT * FROM (VALUES
  (21, 'A', 16), (22, 'B', 22), (23, 'A', 19), (24, 'B', 10)
) AS t(batch_id, route, loads);

CREATE TABLE {estate}.sales.enrolments AS
SELECT enrolment_id, CAST(booked_on AS DATE) AS booked_on, seats FROM (VALUES
  (31, '2025-01-21', 12), (32, '2025-02-14', 17), (33, '2025-03-19', 9),
  (34, '2025-04-03', 21), (35, '2025-05-08', 13), (36, '2025-06-17', 16),
  (37, '2025-07-26', 15), (38, '2025-08-16', 23), (39, '2025-09-10', 18),
  (40, '2025-10-12', 11), (41, '2025-11-09', 14), (42, '2025-12-05', 22),
  (43, '2026-01-31', 24), (44, '2026-02-01', 20), (45, '2026-03-15', 7),
  (46, '2026-04-24', 19), (47, '2026-05-06', 26), (48, '2026-06-11', 8),
  (49, '2026-07-18', 10), (50, '2026-08-13', 21), (51, '2026-09-04', 16),
  (52, '2026-10-28', 12), (53, '2026-11-20', 15), (54, '2026-12-10', 23)
) AS t(enrolment_id, booked_on, seats);

CREATE TABLE {estate}.sales.shipments AS
SELECT * FROM (VALUES
  (51, 'web',   'D17', 'R8', 16), (52, 'web',   'D24', 'R3', 11),
  (53, 'web',   'D46', 'R5', 23), (54, 'web',   'D61', 'R2', 17),
  (55, 'kiosk', 'D61', 'R8', 13), (56, 'kiosk', 'D46', 'R3', 12),
  (57, 'kiosk', 'D24', 'R2', 21), (58, 'kiosk', 'D17', 'R5', 18),
  (59, 'phone', 'D46', 'R2', 14), (60, 'phone', 'D17', 'R3', 19),
  (61, 'phone', 'D61', 'R5', 24), (62, 'phone', 'D24', 'R8', 15)
) AS t(shipment_id, channel, desk_code, region, parcels);

CREATE TABLE {estate}.sales.settlements AS
SELECT * FROM (VALUES
  (71, 'web', 840, 41, 28), (72, 'phone', 660, 28, 19), (73, 'kiosk', 750, 36, 24),
  (74, 'phone', 520, 27, 16), (75, 'kiosk', 480, 21, 17), (76, 'web', 390, 18, 12)
) AS t(settlement_id, channel, amount, reserve, fee);

CREATE TABLE {estate}.inventory.stock AS
SELECT * FROM (VALUES
  ('K4', 'A', 22), ('K6', 'B', 19), ('K7', 'A', 39), ('K9', 'B', 12)
) AS t(sku, bin_code, qty);

CREATE TABLE {estate}.finance.bands AS
SELECT * FROM (VALUES ('F2', 8), ('F7', 14)) AS t(band, days);
