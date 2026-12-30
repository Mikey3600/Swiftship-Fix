"""Single-screen Neo-Brutalist Streamlit dashboard for Swiftship logistics reconciliation."""

from __future__ import annotations

import html
from pathlib import Path

import pandas as pd
import streamlit as st

from scripts.make_seed import generate_seed
from swiftship.actions import ACTIONS, list_quarantine, log_action, read_log, replay_record
from swiftship.config import DEFAULT_AS_OF
from swiftship.db import connect_db
from swiftship.ingest import ingest_folder
from swiftship.reconcile import (
    get_by_carrier,
    get_by_type,
    get_exceptions,
    get_filter_options,
    get_kpis,
    get_quarantine_records,
    get_record_details,
    get_top_fixes,
    reconcile,
)

DB_PATH = Path("swiftship.db")
AUDIT_PATH = Path("audit.db")
SEED_DIR = Path("data/seed")

REPORT_FILES = [
    ("Customer Handover", Path("CUSTOMER_HANDOVER.md")),
    ("Root-Cause Diagnosis", Path("docs/DIAGNOSIS.md")),
    ("Carrier Dispute Email", Path("docs/emails/carrier_dispute.md")),
    ("Customer Update Email", Path("docs/emails/customer_update.md")),
]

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

NEO_BRUTALIST_CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;700&family=Space+Grotesk:wght@600;700&display=swap');

html, body, .stApp, [class*="css"] {
    font-family: 'DM Sans', sans-serif !important;
    color: #000000;
}

.stApp {
    background-color: #f4f4f5;
}

h1, h2, h3, h4, .nb-title, .nb-kpi-value, .nb-section-title {
    font-family: 'Space Grotesk', sans-serif !important;
    letter-spacing: -0.025em;
}

/* Sidebar */
section[data-testid="stSidebar"] {
    background-color: #ffffff;
    border-right: 2px solid #000000;
}

section[data-testid="stSidebar"] [data-testid="stSelectbox"] > div > div {
    background-color: #ffffff;
    border: 2px solid #000000;
    border-radius: 0.5rem;
    box-shadow: 4px 4px 0px 0px #000000;
}

.nb-sidebar-heading {
    font-family: 'Space Grotesk', sans-serif;
    font-size: 1.05rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.02em;
    border-bottom: 2px solid #000000;
    padding-bottom: 0.4rem;
    margin-bottom: 1rem;
}

/* Header Banner */
.nb-header {
    background-color: #ffe17c;
    background-image: radial-gradient(rgba(0, 0, 0, 0.10) 1.5px, transparent 1.5px);
    background-size: 32px 32px;
    border: 2px solid #000000;
    box-shadow: 8px 8px 0px 0px #000000;
    padding: 1.25rem 1.5rem;
    margin-bottom: 1.5rem;
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: center;
    gap: 1rem;
}

.nb-title {
    font-size: 2rem;
    font-weight: 700;
    line-height: 1.1;
    margin: 0;
    color: #000000;
}

.nb-subtitle {
    font-size: 0.92rem;
    font-weight: 500;
    margin: 0.35rem 0 0 0;
    color: #171e19;
}

.nb-pill {
    background-color: #ffffff;
    color: #000000;
    border: 2px solid #000000;
    border-radius: 999px;
    box-shadow: 4px 4px 0px 0px #000000;
    padding: 0.4rem 0.95rem;
    font-family: 'Space Grotesk', sans-serif;
    font-size: 0.85rem;
    font-weight: 700;
    white-space: nowrap;
}

/* KPI Cards */
.nb-kpi-card {
    border: 2px solid #000000;
    box-shadow: 4px 4px 0px 0px #000000;
    padding: 1rem 1.1rem;
    min-height: 112px;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    margin-bottom: 0.75rem;
}

.nb-kpi-yellow { background-color: #ffe17c; color: #000000; }
.nb-kpi-white  { background-color: #ffffff; color: #000000; }
.nb-kpi-sage   { background-color: #b7c6c2; color: #000000; }
.nb-kpi-dark   { background-color: #171e19; color: #ffffff; }

.nb-kpi-label {
    font-size: 0.8rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    opacity: 0.9;
}

.nb-kpi-value {
    font-size: 1.75rem;
    font-weight: 700;
    line-height: 1.15;
    margin-top: 0.35rem;
}

.nb-kpi-meta {
    font-size: 0.78rem;
    font-weight: 500;
    margin-top: 0.25rem;
    opacity: 0.88;
}

/* Section Cards & Containers */
.nb-section-title {
    font-size: 1.1rem;
    font-weight: 700;
    margin: 0.6rem 0 0.5rem 0;
    color: #000000;
}

.nb-panel {
    background-color: #ffffff;
    border: 2px solid #000000;
    box-shadow: 4px 4px 0px 0px #000000;
    padding: 0.9rem 1rem;
    margin-bottom: 0.75rem;
}

.nb-kv-table {
    width: 100%;
    border-collapse: collapse;
    font-size: 0.88rem;
}

.nb-kv-table tr {
    border-bottom: 1.5px solid #000000;
}

.nb-kv-table tr:last-child {
    border-bottom: none;
}

.nb-kv-table th {
    text-align: left;
    font-family: 'Space Grotesk', sans-serif;
    font-weight: 700;
    padding: 0.42rem 0.5rem 0.42rem 0;
    width: 42%;
    color: #171e19;
}

.nb-kv-table td {
    text-align: right;
    font-weight: 500;
    padding: 0.42rem 0;
    color: #000000;
    word-break: break-word;
}

.nb-alert {
    background-color: #ffe17c;
    color: #000000;
    border: 2px solid #000000;
    box-shadow: 4px 4px 0px 0px #000000;
    padding: 0.85rem 1rem;
    font-weight: 700;
    font-size: 0.9rem;
}

.nb-empty-box {
    background-color: #f4f4f5;
    color: #171e19;
    border: 2px solid #000000;
    padding: 0.75rem 0.9rem;
    font-weight: 500;
    font-size: 0.88rem;
}

/* Buttons & Download Buttons */
.stButton > button,
.stDownloadButton > button {
    background-color: #000000 !important;
    color: #ffffff !important;
    border: 2px solid #000000 !important;
    border-radius: 0.75rem !important;
    box-shadow: 4px 4px 0px 0px #000000 !important;
    font-family: 'Space Grotesk', sans-serif !important;
    font-weight: 700 !important;
    padding: 0.45rem 1rem !important;
    transition: transform 0.08s ease, box-shadow 0.08s ease !important;
}

.stButton > button:hover,
.stDownloadButton > button:hover {
    transform: translate(4px, 4px) !important;
    box-shadow: none !important;
    background-color: #171e19 !important;
    color: #ffffff !important;
}

.stButton > button:focus,
.stDownloadButton > button:focus {
    box-shadow: 4px 4px 0px 0px #000000 !important;
    outline: none !important;
}

/* Tabs */
div[data-baseweb="tab-list"] {
    gap: 0.5rem;
    border-bottom: 2px solid #000000;
    padding-bottom: 0.5rem;
    margin-bottom: 1rem;
}

button[data-baseweb="tab"] {
    background-color: #ffffff !important;
    color: #000000 !important;
    border: 2px solid #000000 !important;
    border-radius: 0.5rem !important;
    box-shadow: 4px 4px 0px 0px #000000 !important;
    padding: 0.45rem 1rem !important;
    font-family: 'Space Grotesk', sans-serif !important;
    font-weight: 700 !important;
}

button[data-baseweb="tab"][aria-selected="true"] {
    background-color: #ffe17c !important;
    color: #000000 !important;
}

/* Dataframes & Bordered Containers */
div[data-testid="stDataFrame"],
div[data-testid="stVerticalBlockBorderWrapper"] {
    border: 2px solid #000000 !important;
    box-shadow: 4px 4px 0px 0px #000000 !important;
    background-color: #ffffff !important;
    border-radius: 0 !important;
}

div[data-testid="stExpander"] {
    border: 2px solid #000000 !important;
    box-shadow: 4px 4px 0px 0px #000000 !important;
    background-color: #ffffff !important;
    border-radius: 0 !important;
    margin-bottom: 0.75rem;
}
</style>
"""


def _usd(cents: int) -> str:
    return f"${cents / 100:,.2f}"


def _kpi_card(label: str, value: str, meta: str, variant: str) -> str:
    return (
        f'<div class="nb-kpi-card nb-kpi-{variant}">'
        f'<div class="nb-kpi-label">{html.escape(label)}</div>'
        f'<div class="nb-kpi-value">{html.escape(value)}</div>'
        f'<div class="nb-kpi-meta">{html.escape(meta)}</div>'
        f"</div>"
    )


def _kv_table(rows: list[tuple[str, str]]) -> str:
    body = "".join(
        f"<tr><th>{html.escape(k)}</th><td>{html.escape(v)}</td></tr>"
        for k, v in rows
    )
    return f'<div class="nb-panel"><table class="nb-kv-table">{body}</table></div>'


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
    st.markdown(NEO_BRUTALIST_CSS, unsafe_allow_html=True)

    # Header bar
    st.markdown(
        f"""
        <div class="nb-header">
            <div>
                <h1 class="nb-title">Swiftship Reconciliation</h1>
                <p class="nb-subtitle">Reporting currency: USD &nbsp;|&nbsp; Source: SQLite ledger</p>
            </div>
            <div class="nb-pill">as_of: {html.escape(DEFAULT_AS_OF)}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    db_file = _prepare_database()
    conn = connect_db(db_file)
    try:
        options = get_filter_options(conn)

        # Sidebar filters
        with st.sidebar:
            st.markdown('<div class="nb-sidebar-heading">Filters</div>', unsafe_allow_html=True)
            carrier = st.selectbox("Carrier", ["All", *options["carriers"]])
            tier = st.selectbox("Customer Tier", ["All", *options["tiers"]])
            type_choices = ["All", *options["types"]]
            exc_type = st.selectbox(
                "Issue Type",
                type_choices,
                format_func=lambda t: "All" if t == "All" else TYPE_LABELS.get(t, t),
            )

        # KPI Row (from reconcile functions)
        kpis = get_kpis(conn, carrier=carrier, tier=tier, exc_type=exc_type)
        k1, k2, k3, k4 = st.columns(4)
        k1.markdown(
            _kpi_card(
                "Total $ at Risk",
                _usd(kpis["total_at_risk_cents"]),
                "Filtered reconciliation exposure",
                "yellow",
            ),
            unsafe_allow_html=True,
        )
        k2.markdown(
            _kpi_card(
                "SLA Breach Rate",
                f"{kpis['sla_breach_rate'] * 100:.1f}%",
                f"{kpis['breached_orders']} of {kpis['non_cancelled_orders']} active orders",
                "white",
            ),
            unsafe_allow_html=True,
        )
        k3.markdown(
            _kpi_card(
                "Overcharges Found",
                _usd(kpis["overcharge_cents"]),
                f"{kpis['overcharge_count']} billing exception(s)",
                "sage",
            ),
            unsafe_allow_html=True,
        )
        k4.markdown(
            _kpi_card(
                "Quarantined Records",
                str(kpis["quarantine_count"]),
                "Held from reconciliation",
                "dark",
            ),
            unsafe_allow_html=True,
        )

        # Compact side-by-side bar charts
        chart_left, chart_right = st.columns(2)
        with chart_left:
            st.markdown('<div class="nb-section-title">Dollar Impact by Issue Type</div>', unsafe_allow_html=True)
            with st.container(border=True):
                by_type = get_by_type(conn, carrier=carrier, tier=tier, exc_type=exc_type)
                positive_type = {k: v for k, v in by_type.items() if v > 0}
                if positive_type:
                    type_chart_df = pd.DataFrame(
                        {
                            "Issue Type": [TYPE_LABELS.get(k, k) for k in positive_type.keys()],
                            "USD": [v / 100.0 for v in positive_type.values()],
                        }
                    ).set_index("Issue Type")
                    st.bar_chart(type_chart_df, color="#ffe17c", height=220)
                else:
                    st.markdown('<div class="nb-empty-box">No dollar impact for current filters.</div>', unsafe_allow_html=True)

        with chart_right:
            st.markdown('<div class="nb-section-title">Dollar Impact by Carrier</div>', unsafe_allow_html=True)
            with st.container(border=True):
                by_carrier = get_by_carrier(conn, carrier=carrier, tier=tier, exc_type=exc_type)
                if by_carrier:
                    carrier_chart_df = pd.DataFrame(
                        {
                            "Carrier": list(by_carrier.keys()),
                            "USD": [v / 100.0 for v in by_carrier.values()],
                        }
                    ).set_index("Carrier")
                    st.bar_chart(carrier_chart_df, color="#171e19", height=220)
                else:
                    st.markdown('<div class="nb-empty-box">No carrier dollar impact for current filters.</div>', unsafe_allow_html=True)

        tab_main, tab_quarantine, tab_reports = st.tabs(
            ["Exceptions & Top 3 Fixes", "Quarantine", "Reports & Emails"]
        )

        with tab_main:
            st.markdown('<div class="nb-section-title">Top 3 Fixes by Dollar Impact</div>', unsafe_allow_html=True)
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
                st.markdown('<div class="nb-empty-box">No exceptions match the current filters.</div>', unsafe_allow_html=True)

            exceptions = get_exceptions(conn, carrier=carrier, tier=tier, exc_type=exc_type)
            head_col, dl_col = st.columns([3, 1])
            with head_col:
                st.markdown('<div class="nb-section-title">Exceptions</div>', unsafe_allow_html=True)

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
                with dl_col:
                    st.download_button(
                        "Download Filtered CSV",
                        data=exc_df.to_csv(index=False).encode("utf-8"),
                        file_name="swiftship_filtered_exceptions.csv",
                        mime="text/csv",
                        use_container_width=True,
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
                if selected_idx >= len(exceptions):
                    selected_idx = 0
                selected_exc = exceptions[selected_idx]

                # Side-by-side Record Details
                st.markdown(
                    f'<div class="nb-section-title">Record Details — {html.escape(selected_exc["order_id"])}</div>',
                    unsafe_allow_html=True,
                )
                # Decision buttons, saved to the audit log
                for column, action in zip(st.columns(3), ACTIONS):
                    if column.button(action, key=f"act_{action}", use_container_width=True):
                        log_action(
                            AUDIT_PATH,
                            selected_exc["order_id"],
                            TYPE_LABELS.get(selected_exc["type"], selected_exc["type"]),
                            SUBTYPE_LABELS.get(selected_exc["subtype"], selected_exc["subtype"]),
                            action,
                        )
                        st.success(f"{action} saved for {selected_exc['order_id']}.")

                details = get_record_details(conn, selected_exc["order_id"])
                c_erp, c_trk, c_inv = st.columns([1.1, 1.3, 1.3])

                with c_erp:
                    st.markdown("**ERP Order**")
                    if details["order"] is None:
                        st.markdown(
                            f'<div class="nb-alert">ORPHAN ALERT: Missing ERP order record for '
                            f'{html.escape(selected_exc["order_id"])}.</div>',
                            unsafe_allow_html=True,
                        )
                    else:
                        ord_rec = details["order"]
                        st.markdown(
                            _kv_table(
                                [
                                    ("Order ID", str(ord_rec["order_id"])),
                                    ("Tier", str(ord_rec["tier"])),
                                    ("Carrier", str(ord_rec["carrier"])),
                                    ("Value (USD)", _usd(ord_rec["value_usd_cents"])),
                                    ("Currency", str(ord_rec["currency"])),
                                    ("Promised At", str(ord_rec["promised_at"])),
                                    ("Status", str(ord_rec["status"])),
                                ]
                            ),
                            unsafe_allow_html=True,
                        )

                with c_trk:
                    st.markdown("**Tracking Events**")
                    if not details["events"]:
                        st.markdown(
                            f'<div class="nb-empty-box">No tracking events found for '
                            f'{html.escape(selected_exc["order_id"])}.</div>',
                            unsafe_allow_html=True,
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
                        st.markdown(
                            f'<div class="nb-empty-box">No billing records found for '
                            f'{html.escape(selected_exc["order_id"])}.</div>',
                            unsafe_allow_html=True,
                        )
                    else:
                        inv_view = [
                            {
                                "Invoice ID": inv["invoice_id"],
                                "Type": inv["record_type"],
                                "Carrier": inv["carrier"],
                                "Amount (USD)": _usd(inv["amount_usd_cents"]),
                                "Currency": inv["currency"],
                            }
                            for inv in details["invoices"]
                        ]
                        st.dataframe(
                            pd.DataFrame(inv_view),
                            use_container_width=True,
                            hide_index=True,
                        )
            else:
                st.markdown('<div class="nb-empty-box">No exceptions found for the selected filters.</div>', unsafe_allow_html=True)

            st.markdown('<div class="nb-section-title">Audit Log</div>', unsafe_allow_html=True)
            log_rows = read_log(AUDIT_PATH)
            if log_rows:
                log_df = pd.DataFrame(log_rows).rename(
                    columns={
                        "logged_at": "Time (UTC)",
                        "order_id": "Order ID",
                        "exception_type": "Issue Type",
                        "reason": "Reason",
                        "action": "Action",
                    }
                )
                st.dataframe(log_df, use_container_width=True, hide_index=True)
            else:
                st.markdown('<div class="nb-empty-box">No actions recorded yet.</div>', unsafe_allow_html=True)

        with tab_quarantine:
            st.markdown('<div class="nb-section-title">Quarantined Records</div>', unsafe_allow_html=True)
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
                st.markdown('<div class="nb-empty-box">No records in quarantine.</div>', unsafe_allow_html=True)

            st.markdown('<div class="nb-section-title">Fix and Replay a Record</div>', unsafe_allow_html=True)
            if "replay_message" in st.session_state:
                st.success(st.session_state.pop("replay_message"))
            held = list_quarantine(conn)
            if held:
                by_hash = {r["record_hash"]: r for r in held}
                chosen = st.selectbox(
                    "Record to fix",
                    list(by_hash),
                    format_func=lambda h: f"{by_hash[h]['source']}: {by_hash[h]['reason']}",
                )
                edited = st.text_area(
                    "Correct the values, then replay",
                    value=by_hash[chosen]["raw_record"],
                    key=f"edit_{chosen}",
                    height=120,
                )
                if st.button("Replay record"):
                    ok, message = replay_record(conn, chosen, edited)
                    if ok:
                        st.session_state["replay_message"] = message
                        st.rerun()
                    else:
                        st.error(message)

            if st.button("Reset demo data"):
                _prepare_database.clear()
                st.rerun()

        with tab_reports:
            st.markdown('<div class="nb-section-title">Generated Reports & Draft Emails</div>', unsafe_allow_html=True)
            for label, report_path in REPORT_FILES:
                with st.expander(f"{label} — {report_path.as_posix()}", expanded=(report_path.name == "DIAGNOSIS.md")):
                    if report_path.exists():
                        content = report_path.read_text(encoding="utf-8")
                        st.download_button(
                            f"Download {report_path.name}",
                            data=content.encode("utf-8"),
                            file_name=report_path.name,
                            mime="text/markdown",
                            key=f"dl_{report_path.as_posix()}",
                        )
                        st.markdown(content)
                    else:
                        st.markdown(
                            f'<div class="nb-empty-box">File not found: {html.escape(report_path.as_posix())}. '
                            f'Run scripts/make_reports.py to generate it.</div>',
                            unsafe_allow_html=True,
                        )
    finally:
        conn.close()


if __name__ == "__main__":
    main()