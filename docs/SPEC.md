# Logistics Reconciliation Tool Specification

## 1. Overview & Stack

- **Language:** Python 3.11
- **Storage:** SQLite (monetary amounts stored as integer cents)
- **Data Processing:** pandas
- **UI:** Streamlit
- **Testing:** pytest

## 2. Reference Time (`as_of`)

- `as_of` is fixed at `2026-12-30T00:00:00Z` and is configurable.

## 3. Data Sources

- **ERP orders** (CSV/JSON)
- **Carrier tracking webhooks** (JSON)
- **Billing ledger** (JSON/CSV) with `record_type` set to `carrier_charge` or `refund_claim`

## 4. Currency, FX, and Monetary Representation

- **Reporting currency:** `USD`
- **Fixed FX rates (to USD):**
  - `EUR`: `1.10`
  - `GBP`: `1.25`
  - `INR`: `0.012`
- Use `Decimal` with `ROUND_HALF_UP` for all monetary calculations and FX conversions.
- Store money as integer cents.

## 5. Date & Timestamp Parsing

- **Accepted formats:**
  - ISO 8601
  - `DD/MM/YYYY HH:MM`
  - `DD-Mon-YYYY HH:MM`
- Values without a timezone are treated as UTC.
- Slash dates (`DD/MM/YYYY HH:MM`) are always day first.

## 6. Ingestion, Deduplication, and Quarantine Rules

- **Status derivation:** Status comes from event timestamps, never arrival order.
- **Missing carrier code:** Missing carrier code on an order is loaded as `UNKNOWN`.
- **Duplicate keys:** `order_id`, `event_id`, `invoice_id`.
  - Identical repeats are ignored.
  - Same key with different content goes to quarantine.
- **Unreadable records:** Go to quarantine with:
  - `source`
  - raw record
  - exact reason
- Nothing is silently dropped.

## 7. Contracted Rates

Contracted rate per shipment (USD):

| Carrier | Rate (USD) |
| --- | ---: |
| `FDX` | 500 |
| `DHL` | 450 |
| `UPS` | 480 |

## 8. Reconciliation Rules & Financial Impact

### Rate Variance (Overbilling)

- **Tolerance:** the greater of `5 USD` and `2%` of the contracted rate.
  - `FDX` (500 USD): max(5, 10) = 10 USD
  - `DHL` (450 USD): max(5, 9) = 9 USD
  - `UPS` (480 USD): max(5, 9.60) = 9.60 USD
- If `billed - contracted` exceeds the tolerance, impact is the **full difference** (`billed - contracted`).

### Cancelled Order Billed

- If a cancelled order is billed, impact is the **whole invoice**.

### Duplicate Billing

- A second `invoice_id` with the same `order_id`, amount, and currency.
- Impact is the **whole second invoice**.
- Flag it **only** as `duplicate`.

### SLA Breach

- A non-cancelled order delivered after `promised_at`, or undelivered when `as_of` is past `promised_at`.
- **Impact:** linked `refund_claim` amount if present; otherwise:
  - `10%` of order value for `Enterprise`
  - `5%` of order value for `Standard`

### Stalled Shipment

- Latest event is `PickedUp`, `InTransit`, `Delayed`, or `OutForDelivery` and is more than 48 hours before `as_of`.
- **Impact:** the same penalty percentage as SLA breach (`10%` of order value for `Enterprise`, `5%` for `Standard`), but `0` if the order already has an SLA breach.

### Orphan Record

- Tracking or billing record with no valid ERP order.
- **Impact:**
  - Billing: invoice amount
  - Tracking: `0`

### Conflict

- A non-`Delivered` event timestamped after a `Delivered` event, or any shipment event on a cancelled order.
- **Impact:** `0`
