"""Cinematic Dark Mode Streamlit dashboard for Swiftship logistics reconciliation."""

from __future__ import annotations

import html
from pathlib import Path

import pandas as pd
import streamlit as st

from scripts.make_seed import generate_seed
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
SEED_DIR = Path("data/seed")

REPORT_FILES = [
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

CINEMATIC_DARK_CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Space+Grotesk:wght@600;700&display=swap');

@keyframes livePulse {
    0%   { opacity: 1; transform: scale(1); }
    50%  { opacity: 0.45; transform: scale(0.85); }
    100% { opacity: 1; transform: scale(1); }
}

html, body, .stApp, [class*="css"] {
    font-family: 'Inter', sans-serif !important;
    color: #FFFFFF;
}

.stApp {
    background-color: #050505;
    background-image:
        radial-gradient(640px 280px at 18% 0%, rgba(124, 58, 237, 0.20), transparent 65%),
        radial-gradient(520px 240px at 85% 4%, rgba(6, 182, 212, 0.12), transparent 60%);
    background-attachment: fixed;
}

/* Sidebar */
section[data-testid="stSidebar"] {
    background-color: rgba(17, 17, 17, 0.85);
    backdrop-filter: blur(8px);
    -webkit-backdrop-filter: blur(8px);
    border-right: 1px solid rgba(255, 255, 255, 0.1);
}

section[data-testid="stSidebar"] [data-testid="stSelectbox"] > div > div {
    background-color: rgba(17, 17, 17, 0.78);
    backdrop-filter: blur(8px);
    -webkit-backdrop-filter: blur(8px);
    border: 1px solid rgba(255, 255, 255, 0.1);
    border-radius: 0.5rem;
    color: #FFFFFF;
    box-shadow: none;
    transition: border-color 0.2s ease;
}

section[data-testid="stSidebar"] [data-testid="stSelectbox"] > div > div:hover {
    border-color: rgba(6, 182, 212, 0.6);
}

.cd-sidebar-label {
    font-family: 'Space Grotesk', sans-serif;
    font-size: 0.75rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.18em;
    color: #999999;
    border-bottom: 1px solid rgba(255, 255, 255, 0.1);
    padding-bottom: 0.55rem;
    margin-bottom: 1rem;
}

/* Sticky Top Header */
.cd-header {
    position: sticky;
    top: 0;
    z-index: 50;
    background-color: rgba(17, 17, 17, 0.82);
    backdrop-filter: blur(8px);
    -webkit-backdrop-filter: blur(8px);
    border: 1px solid rgba(255, 255, 255, 0.1);
    border-radius: 0.75rem;
    padding: 1.05rem 1.4rem;
    margin-bottom: 1.25rem;
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: center;
    gap: 1rem;
    overflow: hidden;
}

.cd-header::before {
    content: "";
    position: absolute;
    inset: -40% auto auto -10%;
    width: 320px;
    height: 180px;
    background: #7C3AED;
    filter: blur(85px);
    opacity: 0.22;
    pointer-events: none;
}

.cd-brand-row {
    display: flex;
    align-items: center;
    gap: 0.55rem;
    margin-bottom: 0.2rem;
    position: relative;
}

.cd-live-dot {
    width: 8px;
    height: 8px;
    border-radius: 999px;
    background-color: #EF4444;
    display: inline-block;
    animation: livePulse 1.6s ease-in-out infinite;
}

.cd-brand {
    font-family: 'Space Grotesk', sans-serif;
    font-size: 0.78rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.2em;
    color: #999999;
}

.cd-title {
    font-family: 'Space Grotesk', sans-serif;
    font-size: 1.65rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: -0.02em;
    line-height: 1.1;
    margin: 0;
    color: #FFFFFF;
    position: relative;
}

.cd-pill {
    background-color: rgba(5, 5, 5, 0.72);
    border: 1px solid rgba(255, 255, 255, 0.14);
    border-radius: 999px;
    padding: 0.38rem 0.9rem;
    font-family: 'Inter', sans-serif;
    font-size: 0.75rem;
    font-weight: 600;
    letter-spacing: 0.12em;
    text-transform: uppercase;
    color: #FFFFFF;
    white-space: nowrap;
    position: relative;
}

/* KPI Cards */
.cd-kpi-card {
    position: relative;
    background-color: rgba(17, 17, 17, 0.78);
    backdrop-filter: blur(8px);
    -webkit-backdrop-filter: blur(8px);
    border: 1px solid rgba(255, 255, 255, 0.1);
    border-radius: 0.75rem;
    padding: 1.05rem 1.15rem;
    min-height: 112px;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    margin-bottom: 0.75rem;
    box-shadow: none;
    overflow: hidden;
    transition: border-color 0.2s ease, transform 0.2s ease;
}

.cd-kpi-card:hover {
    border-color: rgba(255, 255, 255, 0.22);
    transform: translateY(-1px);
}

.cd-kpi-glow::before {
    content: "";
    position: absolute;
    right: -30px;
    top: -30px;
    width: 110px;
    height: 110px;
    background: #7C3AED;
    filter: blur(48px);
    opacity: 0.26;
    pointer-events: none;
}

.cd-kpi-label {
    font-size: 0.7rem;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.16em;
    color: #999999;
    position: relative;
}

.cd-kpi-value {
    font-family: 'Space Grotesk', sans-serif;
    font-size: 1.7rem;
    font-weight: 700;
    letter-spacing: -0.02em;
    line-height: 1.15;
    color: #FFFFFF;
    margin-top: 0.35rem;
    position: relative;
}

.cd-kpi-meta {
    font-size: 0.76rem;
    color: #999999;
    margin-top: 0.28rem;
    position: relative;
}

.cd-accent-cyan { color: #06B6D4; }
.cd-accent-pink { color: #EC4899; }
.cd-accent-purple { color: #A78BFA; }

/* Section Labels */
.cd-section-label {
    font-family: 'Space Grotesk', sans-serif;
    font-size: 0.74rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.18em;
    color: #999999;
    margin: 0.85rem 0 0.5rem 0;
}

/* Panels & Key-Value Table */
.cd-panel {
    background-color: rgba(17, 17, 17, 0.78);
    backdrop-filter: blur(8px);
    -webkit-backdrop-filter: blur(8px);
    border: 1px solid rgba(255, 255, 255, 0.1);
    border-radius: 0.75rem;
    padding: 0.85rem 1rem;
    margin-bottom: 0.75rem;
}

.cd-kv-table {
    width: 100%;
    border-collapse: collapse;
    font-size: 0.86rem;
}

.cd-kv-table tr {
    border-bottom: 1px solid rgba(255, 255, 255, 0.08);
}

.cd-kv-table tr:last-child {
    border-bottom: none;
}

.cd-kv-table th {
    text-align: left;
    font-size: 0.72rem;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.12em;
    color: #999999;
    padding: 0.45rem 0.5rem 0.45rem 0;
    width: 44%;
}

.cd-kv-table td {
    text-align: right;
    font-weight: 500;
    color: #FFFFFF;
    padding: 0.45rem 0;
    word-break: break-word;
}

.cd-alert {
    background-color: rgba(124, 58, 237, 0.14);
    backdrop-filter: blur(8px);
    -webkit-backdrop-filter: blur(8px);
    border: 1px solid rgba(236, 72, 153, 0.55);
    border-radius: 0.75rem;
    padding: 0.9rem 1rem;
    color: #FFFFFF;
    font-size: 0.88rem;
    font-weight: 600;
}

.cd-empty {
    background-color: rgba(17, 17, 17, 0.68);
    border: 1px solid rgba(255, 255, 255, 0.1);
    border-radius: 0.75rem;
    padding: 0.8rem 0.95rem;
    color: #999999;
    font-size: 0.86rem;
}

/* Primary Buttons & Download Buttons */
.stButton > button,
.stDownloadButton > button {
    background: linear-gradient(to right, #06B6D4, #EC4899) !important;
    color: #FFFFFF !important;
    border: 1px solid rgba(255, 255, 255, 0.15) !important;
    border-radius: 0.6rem !important;
    box-shadow: none !important;
    font-family: 'Space Grotesk', sans-serif !important;
    font-size: 0.78rem !important;
    font-weight: 700 !important;
    text-transform: uppercase !important;
    letter-spacing: 0.08em !important;
    padding: 0.5rem 1rem !important;
    transition: transform 0.2s ease, opacity 0.2s ease !important;
}

.stButton > button:hover,
.stDownloadButton > button:hover {
    transform: scale(1.02) !important;
    opacity: 0.94 !important;
    box-shadow: none !important;
}

/* Tabs */
div[data-baseweb="tab-list"] {
    gap: 0.5rem;
    border-bottom: 1px solid rgba(255, 255, 255, 0.1);
    padding-bottom: 0.55rem;
    margin: 0.75rem 0 1rem 0;
}

button[data-baseweb="tab"] {
    background-color: rgba(17, 17, 17, 0.78) !important;
    backdrop-filter: blur(8px);
    -webkit-backdrop-filter: blur(8px);
    color: #999999 !important;
    border: 1px solid rgba(255, 255, 255, 0.1) !important;
    border-radius: 0.55rem !important;
    box-shadow: none !important;
    padding: 0.45rem 0.95rem !important;
    font-family: 'Space Grotesk', sans-serif !important;
    font-size: 0.74rem !important;
    font-weight: 700 !important;
    letter-spacing: 0.12em !important;
    transition: color 0.2s ease, border-color 0.2s ease !important;
}

button[data-baseweb="tab"][aria-selected="true"] {
    color: #FFFFFF !important;
    border-color: rgba(6, 182, 212, 0.65) !important;
    background-color: rgba(17, 17, 17, 0.96) !important;
}

/* Dataframes, Bordered Containers & Expanders */
div[data-testid="stDataFrame"],
div[data-testid="stVerticalBlockBorderWrapper"],
div[data-testid="stExpander"] {
    background-color: rgba(17, 17, 17, 0.78) !important;
    backdrop-filter: blur(8px);
    -webkit-backdrop-filter: blur(8px);
    border: 1px solid rgba(255, 255, 255, 0.1) !important;
    border-radius: 0.75rem !important;
    box-shadow: none !important;
}

div[data-testid="stExpander"] {
    margin-bottom: 0.75rem;
}
</style>
"""


def _usd(cents: int) -> str:
    return f"${cents / 100:,.2f}"


def _kpi_card(label: str, value: str, meta: str, accent_cls: str = "", glow: bool = False) -> str:
    glow_cls = " cd-kpi-glow" if glow else ""
    val_cls = f" {accent_cls}" if accent_cls else ""
    return (
        f'<div class="cd-kpi-card{glow_cls}">'
        f'<div class="cd-kpi-label">{html.escape(label)}</div>'
        f'<div class="cd-kpi-value{val_cls}">{html.escape(value)}</div>'
        f'<div class="cd-kpi-meta">{html.escape(meta)}</div>'
        f"</div>"
    )


def _kv_table(rows: list[tuple[str, str]]) -> str:
    body = "".join(
        f"<tr><th>{html.escape(k)}</th><td>{html.escape(v)}</td></tr>"
        for k, v in rows
    )
    return f'<div class="cd-panel"><table class="cd-kv-table">{body}</table></div>'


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
    st.set_page_config(page_title="SWIFTSHIP // Reconciliation", layout="wide")
    st.markdown(CINEMATIC_DARK_CSS, unsafe_allow_html=True)

    # Sticky top header bar
    st.markdown(
        f"""
        <div class="cd-header">
            <div>
                <div class="cd-brand-row">
                    <span class="cd-live-dot"></span>
                    <span class="cd-brand">SWIFTSHIP</span>
                </div>
                <h1 class="cd-title">LOGISTICS RECONCILIATION</h1>
            </div>
            <div class="cd-pill">AS_OF &nbsp; {html.escape(DEFAULT_AS_OF)}</div>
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
            st.markdown('<div class="cd-sidebar-label">Filters</div>', unsafe_allow_html=True)
            carrier = st.selectbox("Carrier", ["All", *options["carriers"]])
            tier = st.selectbox("Customer Tier", ["All", *options["tiers"]])
            type_choices = ["All", *options["types"]]
            exc_type = st.selectbox(
                "Issue Type",
                type_choices,
                format_func=lambda t: "All" if t == "All" else TYPE_LABELS.get(t, t),
            )

        # KPI Row (4 glassmorphic cards)
        kpis = get_kpis(conn, carrier=carrier, tier=tier, exc_type=exc_type)
        k1, k2, k3, k4 = st.columns(4)
        k1.markdown(
            _kpi_card(
                "Total $ at Risk",
                _usd(kpis["total_at_risk_cents"]),
                "Filtered exposure (USD)",
                accent_cls="cd-accent-cyan",
                glow=True,
            ),
            unsafe_allow_html=True,
        )
        k2.markdown(
            _kpi_card(
                "SLA Breach Rate",
                f"{kpis['sla_breach_rate'] * 100:.1f}%",
                f"{kpis['breached_orders']} of {kpis['non_cancelled_orders']} active orders",
                accent_cls="cd-accent-purple",
            ),
            unsafe_allow_html=True,
        )
        k3.markdown(
            _kpi_card(
                "Overcharges Found",
                _usd(kpis["overcharge_cents"]),
                f"{kpis['overcharge_count']} billing exception(s)",
                accent_cls="cd-accent-pink",
            ),
            unsafe_allow_html=True,
        )
        k4.markdown(
            _kpi_card(
                "Quarantined Records",
                str(kpis["quarantine_count"]),
                "Held from reconciliation",
                glow=True,
            ),
            unsafe_allow_html=True,
        )

        # Charts row (2 side-by-side dark charts)
        chart_left, chart_right = st.columns(2)
        with chart_left:
            st.markdown('<div class="cd-section-label">Dollar Impact by Issue Type</div>', unsafe_allow_html=True)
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
                    st.bar_chart(type_chart_df, color="#06B6D4", height=230)
                else:
                    st.markdown('<div class="cd-empty">No dollar impact for current filters.</div>', unsafe_allow_html=True)

        with chart_right:
            st.markdown('<div class="cd-section-label">Dollar Impact by Carrier</div>', unsafe_allow_html=True)
            with st.container(border=True):
                by_carrier = get_by_carrier(conn, carrier=carrier, tier=tier, exc_type=exc_type)
                if by_carrier:
                    carrier_chart_df = pd.DataFrame(
                        {
                            "Carrier": list(by_carrier.keys()),
                            "USD": [v / 100.0 for v in by_carrier.values()],
                        }
                    ).set_index("Carrier")
                    st.bar_chart(carrier_chart_df, color="#EC4899", height=230)
                else:
                    st.markdown('<div class="cd-empty">No carrier dollar impact for current filters.</div>', unsafe_allow_html=True)

        # Tabs
        tab_main, tab_quarantine, tab_reports = st.tabs(
            ["EXCEPTIONS & TOP 3 FIXES", "QUARANTINE", "REPORTS & EMAILS"]
        )

        with tab_main:
            st.markdown('<div class="cd-section-label">Top 3 Fixes by Dollar Impact</div>', unsafe_allow_html=True)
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
                st.markdown('<div class="cd-empty">No exceptions match the current filters.</div>', unsafe_allow_html=True)

            exceptions = get_exceptions(conn, carrier=carrier, tier=tier, exc_type=exc_type)
            head_col, dl_col = st.columns([3, 1])
            with head_col:
                st.markdown('<div class="cd-section-label">Exceptions</div>', unsafe_allow_html=True)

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
                selected_exc = exceptions[selected_idx]

                # Record Details Panel
                st.markdown(
                    f'<div class="cd-section-label">Record Details // {html.escape(selected_exc["order_id"])}</div>',
                    unsafe_allow_html=True,
                )
                details = get_record_details(conn, selected_exc["order_id"])
                c_erp, c_trk, c_inv = st.columns([1.1, 1.3, 1.3])

                with c_erp:
                    st.markdown("**ERP Order**")
                    if details["order"] is None:
                        st.markdown(
                            f'<div class="cd-alert">ORPHAN RECORD: Missing ERP order for '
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
                            f'<div class="cd-empty">No tracking events found for '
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
                            f'<div class="cd-empty">No billing records found for '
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
                st.markdown('<div class="cd-empty">No exceptions found for the selected filters.</div>', unsafe_allow_html=True)

        with tab_quarantine:
            st.markdown('<div class="cd-section-label">Quarantined Records</div>', unsafe_allow_html=True)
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
                st.markdown('<div class="cd-empty">No records in quarantine.</div>', unsafe_allow_html=True)

        with tab_reports:
            st.markdown('<div class="cd-section-label">Generated Reports & Draft Emails</div>', unsafe_allow_html=True)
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
                            f'<div class="cd-empty">File not found: {html.escape(report_path.as_posix())}. '
                            f'Run scripts/make_reports.py to generate it.</div>',
                            unsafe_allow_html=True,
                        )
    finally:
        conn.close()


if __name__ == "__main__":
    main()
