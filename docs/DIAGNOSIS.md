# Top 3 Exceptions Diagnosis

Generated from SQLite snapshot as of `2026-12-30T00:00:00Z` (reporting currency: USD).
Causes below reflect only what is present in the ERP, tracking, and billing tables.

## 1. ORD-001 — sla_breach (late_delivery)

- **Carrier / Tier:** `FDX` / `Enterprise`
- **Dollar Impact:** $1,000.00
- **Root Cause (from data only):** Order `ORD-001` was delivered at `2026-12-21T10:00:00Z`, which is after the promised time `2026-12-20T18:00:00Z`. The tracking feed does not record the underlying reason for the delay.
- **Invoiced vs Contracted:** Invoice `INV-1` billed $540.00 against contracted rate $500.00 (FDX).
- **Next Step & Deadline:** Send the customer update and review credit/claim of $1,000.00 by `2027-01-01`.

## 2. ORD-004 — billing_overcharge (cancelled_order_billed)

- **Carrier / Tier:** `FDX` / `Standard`
- **Dollar Impact:** $500.00
- **Root Cause (from data only):** Order `ORD-004` has status `cancelled` in the ERP, but invoice `INV-4` billed $500.00. The data does not show whether the cancellation notice reached the carrier.
- **Invoiced vs Contracted:** Invoice `INV-4` billed $500.00 against contracted rate $500.00 (FDX).
- **Next Step & Deadline:** Dispute invoice `INV-4` for $500.00 with `FDX` by `2027-01-04`.

## 3. ORD-005 — billing_overcharge (duplicate)

- **Carrier / Tier:** `DHL` / `Standard`
- **Dollar Impact:** $450.00
- **Root Cause (from data only):** Invoice `INV-6` duplicates `INV-5` for order `ORD-005` with the same amount and currency ($450.00). The data does not show why the carrier issued a second invoice.
- **Invoiced vs Contracted:** Invoice `INV-5` billed $450.00 against contracted rate $450.00 (DHL).
- **Next Step & Deadline:** Dispute duplicate invoice `INV-6` for $450.00 with `DHL` by `2027-01-04`.
