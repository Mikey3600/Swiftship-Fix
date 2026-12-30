# Top 3 Exceptions Diagnosis

Generated from SQLite snapshot as of `2026-12-30T00:00:00Z` (reporting currency: USD).
Causes below reflect only what is present in the ERP, tracking, and billing tables.

## 1. SEED-ORD-038 — stalled (stalled_in_transit)

- **Carrier / Tier:** `UPS` / `Enterprise`
- **Dollar Impact:** $1,499.40
- **Root Cause (from data only):** Order `SEED-ORD-038` has latest event `OutForDelivery` (`SEED-EV-0107`) at `2026-12-26T21:00:00Z`, which is 75 hours before snapshot `2026-12-30T00:00:00Z` (more than 48 hours). The data does not show why tracking scans stopped.
- **Invoiced vs Contracted:** Invoice `SEED-INV-0041` billed $480.00 against contracted rate $480.00 (UPS).
- **Next Step & Deadline:** Request a live carrier trace for `SEED-ORD-038` and update the customer by `2027-01-01`.

## 2. SEED-ORD-012 — sla_breach (missed_delivery)

- **Carrier / Tier:** `FDX` / `Enterprise`
- **Dollar Impact:** $1,492.25
- **Root Cause (from data only):** Order `SEED-ORD-012` was still undelivered at snapshot `2026-12-30T00:00:00Z`, past the promised time `2026-12-28T08:00:00Z`. The latest recorded event is `InTransit` at `2026-12-15T23:00:00Z`. The data does not show why delivery has not completed.
- **Invoiced vs Contracted:** Invoice `SEED-INV-0014` billed $504.00 against contracted rate $500.00 (FDX).
- **Next Step & Deadline:** Send the customer update and review credit/claim of $1,492.25 by `2027-01-01`.

## 3. SEED-ORD-058 — stalled (stalled_in_transit)

- **Carrier / Tier:** `DHL` / `Enterprise`
- **Dollar Impact:** $1,428.90
- **Root Cause (from data only):** Order `SEED-ORD-058` has latest event `OutForDelivery` (`SEED-EV-0164`) at `2026-12-23T19:00:00Z`, which is 149 hours before snapshot `2026-12-30T00:00:00Z` (more than 48 hours). The data does not show why tracking scans stopped.
- **Invoiced vs Contracted:** Invoice `SEED-INV-0061` billed $450.00 against contracted rate $450.00 (DHL).
- **Next Step & Deadline:** Request a live carrier trace for `SEED-ORD-058` and update the customer by `2027-01-01`.
