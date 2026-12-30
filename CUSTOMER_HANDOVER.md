# SwiftShip Logistics: Handover
**For:** VP of Operations  
**From:** Mayank Raj

## 1. What we found
This run uses **sample data**, not your live shipments. Across those sample records, you have **$23,456.36** at risk across your three carriers: FedEx ($9,320.25), UPS ($8,989.31), and DHL ($5,146.80). Most of this comes from three places:

* **Missed and late deliveries:** $12,593.87 (26 orders — 15 past due and still not delivered, 11 delivered late).
* **Stalled shipments:** $5,305.78 (27 shipments with no tracking update for over 48 hours).
* **Billing overcharges:** $4,235.01 (18 invoices — 5 billed on cancelled orders for $2,390, 3 duplicate bills for $1,464, and 10 charges above the contract rate for $381.01).

The remaining $1,321.70 is from 4 unmatched invoices that don't link to any order in your system. There are also 12 timeline conflicts (like a delivery scan showing up after an order was already marked cancelled) that have no dollar figure attached yet but need a look.

The dollar figures for late deliveries and stalled shipments are assumptions, not real carrier penalties. Where a refund claim was already on file, we used that number; otherwise, we used 10% of the order value for Enterprise and 5% for Standard. Stalled shipments use those same rates.

**Fix the billing overcharges first.** Even though late deliveries cost more on paper, the $3,854 from duplicate bills and cancelled orders is cut-and-dried. These are the clearest to check and dispute.

Keep in mind that these numbers come from just three weeks of sample tracking data (December 9 to December 29, 2026) and 64 orders, plus invoices that don't have dates attached yet. That is too small a window to predict your true monthly losses. Your team estimated you lose $18,000 a month when you include manual spreadsheet work, which we can't confirm yet. We need three full months of your actual records before treating anything as a baseline.

## 2. What works today
You can open the dashboard and see your total money at risk, filter by carrier or issue type, review the Top 3 Fixes, and click any flagged order to compare the ERP record, tracking feed, and carrier invoice side by side. You can also export lists to CSV, view rejected records, and grab draft emails to check before sending for carrier disputes and customer updates.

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
| Late or missed delivery rate | 44.1% | Under 30% |
| Cancelled orders billed | 5 | 0 |
| Duplicate invoices billed | 3 | 0 |
| Stalled shipments | 27 | Under 5 |
| Unmatched invoices | 4 | 0 |
| Rejected records in Quarantine | 6 | 0 |

## 7. Please confirm
1. We used assumed carrier rates, a tolerance limit for charges above the contract rate, a **10%** (Enterprise) / **5%** (Standard) penalty estimate when no refund claim existed, and fixed exchange rates for currency conversion. Please send your actual contract rates, tolerances, SLA penalty rules, and preferred exchange rate source so we can confirm these match your books.
2. We assumed you want to dispute **100%** of any invoice billed on a cancelled order or billed twice. Is that your current policy?
3. We treated 4 invoices whose order ID matches no order as needing review. Should we hold payment on these automatically until operations verifies them?
4. Twelve timeline conflicts (such as tracking updates after a delivery scan) are currently marked as $0 at risk. Do you want your team reviewing these every week, or only if a customer complains?
