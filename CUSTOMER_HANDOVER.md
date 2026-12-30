# SwiftShip Logistics: Handover
**For:** VP of Operations  
**From:** Mayank Raj

## 1. What we found
This run uses **sample data**, not your live shipments. Across those sample records, you have **$23,456.36** at risk across your three carriers. Most of this comes from three places:

* **Missed and late deliveries:** $12,593.87 (26 orders — 15 past due and still not delivered, 11 delivered late).
* **Stalled shipments:** $5,305.78 (27 shipments with no tracking update for over 48 hours).
* **Billing overcharges:** $4,235.01 (18 invoices — 5 billed on cancelled orders for $2,390, 3 duplicate bills for $1,464, and 10 charges above the contract rate for $381.01).

The remaining $1,321.70 is from 4 unmatched invoices that don't link to any order in your system.

The dollar figures for late deliveries and stalled shipments are assumptions, not real carrier penalties. Where a refund claim was already on file, we used that number; otherwise, we used 10% of the order value for Enterprise and 5% for Standard. Stalled shipments use those same rates.

**Fix the billing overcharges first.** Even though late deliveries cost more on paper, the $3,854 from duplicate bills and cancelled orders is the clearest to check and dispute.

Keep in mind that these numbers come from just three weeks of sample tracking data (December 9 to December 29, 2026) and 64 orders, plus invoices that don't have dates attached yet. That is too small a window to predict your true monthly losses. Your team estimated you lose $18,000 a month when you include manual spreadsheet work. That means your monthly savings opportunity could be up to that amount, though we can't confirm it yet—for now, the realistic starting point is the $3,854 in billing disputes from this sample. We need three full months of your actual records before treating anything as a baseline.

## 2. What works today
You can open the dashboard and see your total money at risk, filter by carrier or issue type, review the Top 3 Fixes, and click any flagged order to compare the ERP record, tracking feed, and carrier invoice side by side. You can also export lists, view rejected records, and use draft emails after checking them.

What it *cannot* do yet: it does not connect live to your ERP or carrier portals. Right now, it only shows the files we manually loaded for you.

## 3. Weeks 2 to 4
* **Week 2:** Your IT team needs to set up a daily export of your orders, tracking events, and carrier invoices (with invoice dates included).
* **Week 3:** Send us your exact SLA refund rules and carrier contract rates so we can stop relying on estimates.
* **Week 4:** Run the dashboard side-by-side with your finance team's current reconciliation process to make sure the numbers match.

## 4. If the data feed stops
You'll notice when no new tracking file arrives from your IT team or carrier feed. **Do not send dispute emails to carriers or delay customer updates until the missing data is loaded.** Call your IT support team. They will load the missing file and restart the dashboard.

## 5. If rejected records pile up
Open the Quarantine tab on the dashboard. It shows the exact reason a record was blocked. Right now there are 6 sample records sitting there—bad dates, a missing order ID, a negative dollar amount, an unrecognized record type, and an unsupported currency.

Ask whoever owns the source system (your warehouse team or the carrier portal) to fix the bad entry at the source before reloading. If the same error keeps popping up two days in a row, call IT so they can check the export format.

## 6. Proposed 30-day goals

| Measure | Today | Proposed Target |
| :--- | :--- | :--- |
| Money recovered from billing disputes | $0 | $3,854 disputed; recovery tracked as carriers reply |
| Late or missed delivery rate | 44.1% | Under 30% |
| Cancelled orders billed | 5 | 0 |
| Duplicate invoices billed | 3 | 0 |
| Unmatched invoices | 4 | 0 |
| Rejected records in Quarantine | 6 | 0 |

## 7. Please confirm
We used assumed carrier rates, a tolerance limit for charges above the contract rate, a **10%** (Enterprise) / **5%** (Standard) penalty estimate when no refund claim existed, and fixed exchange rates for currency conversion. Please send your actual rates and penalty rules so we can confirm them.