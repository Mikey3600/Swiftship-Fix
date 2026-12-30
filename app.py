"""Single-screen Streamlit dashboard for Swiftship logistics reconciliation."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import streamlit as st

from scripts.make_seed import generate_seed
from swiftship.config import DEFAULT_AS_OF
from swiftship.db import connect_db
from swiftship.ingest import ingest_folder
from swiftship.reconcile import (
    get_exceptions,
    get_filter_options,
    get_kpis,
    get_quarantine_records,
    get_record_details,
    get_top_fixes,
    reconcile,
)

DB_PATH = Path("swiftship.db")
SEED_DIR = Path("data/seed")

TYPE_LABELS = {
    "sla_breach": "Late or Missed Delivery (SLA)",
    "billing_overcharge": "Billing Overcharge",
    "stalled": "Stalled Shipment",
    "orphan": "Unmatched Record (Orphan)",
    "conflict": "Tracking Conflict",
}

SUBTYPE_LABELS = {
    "late_delivery": "Delivered Late",
    "missed_delivery": "Past Due, Not Delivered",
    "rate_variance": "Above Contracted Rate",
    "cancelled_order_billed": "Cancelled Order Billed",
    "duplicate": "Duplicate Invoice",
    "stalled_in_transit": "No Scan Over 48 Hours",
    "billing_orphan": "Invoice Without Order",
    "tracking_orphan": "Tracking Without Order",
    "event_after_delivered": "Event After Delivery",
    "event_on_cancelled_order": "Event On Cancelled Order",
}


def _usd(cents: int) -> str:
    return f"${cents / 100:,.2f}"


@st.cache_resource
def _prepare_database() -> str:
    if not (SEED_DIR / "orders.csv").exists():
        generate_seed(SEED_DIR)
    if DB_PATH.exists():
        DB_PATH.unlink()
    ingest_folder(SEED_DIR, DB_PATH)
    conn = connect_db(DB_PATH)
    try:
        reconcile(conn, as_of=DEFAULT_AS_OF)
    finally:
        conn.close()
    return str(DB_PATH)


def main() -> None:
    st.set_page_config(page_title="Swiftship Reconciliation", layout="wide")
    st.title("Swiftship Logistics Reconciliation")
    st.caption(f"Snapshot reference date: {DEFAULT_AS_OF} | Reporting currency: USD")

    db_file = _prepare_database()
    conn = connect_db(db_file)
    try:
        options = get_filter_options(conn)

        # Filters in one compact row
        f1, f2, f3 = st.columns(3)
        carrier = f1.selectbox("Carrier", ["All", *options["carriers"]])
        tier = f2.selectbox("Customer Tier", ["All", *options["tiers"]])
        type_choices = ["All", *options["types"]]
        exc_type = f3.selectbox(
            "Issue Type",
            type_choices,
            format_func=lambda t: "All" if t == "All" else TYPE_LABELS.get(t, t),
        )

        # KPIs computed directly by reconcile functions
        kpis = get_kpis(conn, carrier=carrier, tier=tier, exc_type=exc_type)
        k1, k2, k3, k4 = st.columns(4)
        k1.metric("Total $ at Risk", _usd(kpis["total_at_risk_cents"]))
        k2.metric(
            "SLA Breach Rate",
            f"{kpis['sla_breach_rate'] * 100:.1f}%",
            help=f"{kpis['breached_orders']} late/missed of {kpis['non_cancelled_orders']} active orders",
        )
        k3.metric(
            "Overcharges Found",
            f"{kpis['overcharge_count']} ({_usd(kpis['overcharge_cents'])})",
        )
        k4.metric("Quarantined Records", str(kpis["quarantine_count"]))

        tab_main, tab_quarantine = st.tabs(["Exceptions & Top Fixes", "Quarantine"])

        with tab_main:
            # Top 3 fixes table
            st.subheader("Top 3 Fixes by Dollar Impact")
            top_fixes = get_top_fixes(conn, limit=3, carrier=carrier, tier=tier, exc_type=exc_type)
            if top_fixes:
                top_df = pd.DataFrame(
                    [
                        {
                            "Issue Type": TYPE_LABELS.get(item["type"], item["type"]),
                            "Count": item["count"],
                            "Dollar Impact": _usd(item["impact_cents"]),
                        }
                        for item in top_fixes
                    ]
                )
                st.dataframe(top_df, use_container_width=True, hide_index=True)
            else:
                st.info("No exceptions match the current filters.")

            # Exceptions table with row selection
            st.subheader("Exceptions")
            exceptions = get_exceptions(conn, carrier=carrier, tier=tier, exc_type=exc_type)
            if exceptions:
                exc_df = pd.DataFrame(
                    [
                        {
                            "Issue Type": TYPE_LABELS.get(e["type"], e["type"]),
                            "Reason": SUBTYPE_LABELS.get(e["subtype"], e["subtype"]),
                            "Order ID": e["order_id"],
                            "Carrier": e["carrier"],
                            "Tier": e["tier"],
                            "Impact": _usd(e["impact_cents"]),
                        }
                        for e in exceptions
                    ]
                )
                event = st.dataframe(
                    exc_df,
                    use_container_width=True,
                    hide_index=True,
                    on_select="rerun",
                    selection_mode="single-row",
                )
                selected_rows = event.selection.rows if event and event.selection else []
                selected_idx = selected_rows[0] if selected_rows else 0
                selected_exc = exceptions[selected_idx]

                # Side-by-side record inspection
                st.subheader(f"Record Details: {selected_exc['order_id']}")
                details = get_record_details(conn, selected_exc["order_id"])
                c_erp, c_trk, c_inv = st.columns(3)

                with c_erp:
                    st.markdown("**ERP Order**")
                    if details["order"] is None:
                        st.warning(
                            f"Missing ERP order record for '{selected_exc['order_id']}'."
                        )
                    else:
                        ord_rec = details["order"]
                        st.json(
                            {
                                "order_id": ord_rec["order_id"],
                                "tier": ord_rec["tier"],
                                "carrier": ord_rec["carrier"],
                                "value": _usd(ord_rec["value_usd_cents"]),
                                "currency": ord_rec["currency"],
                                "promised_at": ord_rec["promised_at"],
                                "status": ord_rec["status"],
                            }
                        )

                with c_trk:
                    st.markdown("**Tracking Events**")
                    if not details["events"]:
                        st.info(
                            f"No tracking events found for '{selected_exc['order_id']}'."
                        )
                    else:
                        st.dataframe(
                            pd.DataFrame(details["events"])[
                                ["event_id", "event_type", "event_time"]
                            ],
                            use_container_width=True,
                            hide_index=True,
                        )

                with c_inv:
                    st.markdown("**Billing Records**")
                    if not details["invoices"]:
                        st.info(
                            f"No billing records found for '{selected_exc['order_id']}'."
                        )
                    else:
                        inv_view = [
                            {
                                "invoice_id": inv["invoice_id"],
                                "type": inv["record_type"],
                                "carrier": inv["carrier"],
                                "amount_usd": _usd(inv["amount_usd_cents"]),
                                "currency": inv["currency"],
                            }
                            for inv in details["invoices"]
                        ]
                        st.dataframe(
                            pd.DataFrame(inv_view),
                            use_container_width=True,
                            hide_index=True,
                        )
            else:
                st.info("No exceptions found for the selected filters.")

        with tab_quarantine:
            st.subheader("Quarantined Records")
            quarantine_rows = get_quarantine_records(conn)
            if quarantine_rows:
                q_df = pd.DataFrame(quarantine_rows).rename(
                    columns={
                        "source": "Source File",
                        "raw_record": "Raw Record",
                        "reason": "Rejection Reason",
                    }
                )
                st.dataframe(q_df, use_container_width=True, hide_index=True)
            else:
                st.success("No records in quarantine.")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
