"""Generate deterministic synthetic seed data in data/seed/ matching docs/SPEC.md.

Usage:
    python scripts/make_seed.py
"""

from __future__ import annotations

import csv
import json
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

SEED = 42
AS_OF = datetime(2026, 12, 30, 0, 0, 0, tzinfo=timezone.utc)
CARRIERS = ["FDX", "DHL", "UPS"]
TIERS = ["Enterprise", "Standard"]
CURRENCIES = ["USD", "EUR", "GBP", "INR"]
CONTRACTED_USD = {"FDX": 500, "DHL": 450, "UPS": 480}
FX_TO_USD = {"USD": 1.0, "EUR": 1.10, "GBP": 1.25, "INR": 0.012}


def _format_date(dt: datetime, fmt_idx: int) -> str:
    utc = dt.astimezone(timezone.utc)
    choice = fmt_idx % 3
    if choice == 0:
        return utc.strftime("%Y-%m-%dT%H:%M:%SZ")
    if choice == 1:
        return utc.strftime("%d/%m/%Y %H:%M")
    return utc.strftime("%d-%b-%Y %H:%M")


def generate_seed(output_dir: Path | str = "data/seed") -> dict[str, int]:
    rng = random.Random(SEED)
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    orders: list[dict[str, object]] = []
    events: list[dict[str, object]] = []
    invoices: list[dict[str, object]] = []

    num_valid_orders = 64
    cancelled_ids: list[str] = []
    active_ids: list[str] = []
    missing_carrier_ids: list[str] = []

    for i in range(1, num_valid_orders + 1):
        order_id = f"SEED-ORD-{i:03d}"
        tier = TIERS[i % 2]
        carrier = CARRIERS[i % 3]
        if i in {10, 25, 42}:
            carrier = ""
            missing_carrier_ids.append(order_id)

        value = rng.randint(500, 15000)
        currency = "USD" if i % 4 != 0 else rng.choice(["EUR", "GBP", "INR"])
        promised_dt = AS_OF + timedelta(days=rng.randint(-12, 8), hours=rng.randint(0, 23))
        promised_at = _format_date(promised_dt, i)

        status = "cancelled" if i in {5, 17, 31, 48, 59} else "active"
        if status == "cancelled":
            cancelled_ids.append(order_id)
        else:
            active_ids.append(order_id)

        orders.append(
            {
                "order_id": order_id,
                "tier": tier,
                "carrier": carrier,
                "value": value,
                "currency": currency,
                "promised_at": promised_at,
                "status": status,
            }
        )

    # Duplicate ERP rows (identical repeats of valid orders)
    for dup_idx in (0, 2, 7):
        orders.append(dict(orders[dup_idx]))

    # Unreadable order records (2 distinct kinds)
    orders.append(
        {
            "order_id": "SEED-BAD-ORD-1",
            "tier": "Standard",
            "carrier": "FDX",
            "value": 1200,
            "currency": "USD",
            "promised_at": "not-a-valid-date",
            "status": "active",
        }
    )
    orders.append(
        {
            "order_id": "SEED-BAD-ORD-2",
            "tier": "Enterprise",
            "carrier": "DHL",
            "value": -450,
            "currency": "USD",
            "promised_at": "2026-12-25T12:00:00Z",
            "status": "active",
        }
    )

    # Tracking events for orders
    ev_counter = 1
    out_of_order_buffer: list[dict[str, object]] = []

    for idx, order in enumerate(orders[:num_valid_orders]):
        order_id = str(order["order_id"])
        status = str(order["status"])
        base_dt = AS_OF - timedelta(days=rng.randint(3, 18), hours=rng.randint(1, 12))

        if status == "cancelled":
            # Include a shipment event on some cancelled orders to trigger conflict rules too
            if idx in {4, 16}:
                events.append(
                    {
                        "event_id": f"SEED-EV-{ev_counter:04d}",
                        "order_id": order_id,
                        "event_type": "PickedUp",
                        "event_time": _format_date(base_dt, ev_counter),
                    }
                )
                ev_counter += 1
            continue

        # Build chronological lifecycle of 3 events per active order
        pattern = idx % 5
        if pattern == 0:
            stages = ["PickedUp", "InTransit", "Delivered"]
        elif pattern == 1:
            stages = ["PickedUp", "Delayed", "InTransit"]
        elif pattern == 2:
            stages = ["PickedUp", "InTransit", "OutForDelivery"]
        elif pattern == 3:
            stages = ["PickedUp", "InTransit", "Delivered"]
        else:
            stages = ["PickedUp", "OutForDelivery", "Delivered"]

        order_events: list[dict[str, object]] = []
        for s_idx, event_type in enumerate(stages):
            ev_dt = base_dt + timedelta(hours=(s_idx + 1) * rng.randint(10, 36))
            if ev_dt > AS_OF:
                ev_dt = AS_OF - timedelta(hours=rng.randint(2, 30) - s_idx)
            order_events.append(
                {
                    "event_id": f"SEED-EV-{ev_counter:04d}",
                    "order_id": order_id,
                    "event_type": event_type,
                    "event_time": _format_date(ev_dt, ev_counter),
                }
            )
            ev_counter += 1

        # Deliberately emit some orders' events out of order
        if idx % 4 == 0:
            order_events.reverse()
            out_of_order_buffer.extend(order_events)
        else:
            events.extend(order_events)

    # Interleave out-of-order events
    events.extend(out_of_order_buffer)

    # Add extra events for delivered orders to exceed 180 unique events cleanly
    for idx in range(25):
        order_id = active_ids[idx]
        ev_dt = AS_OF - timedelta(days=20 - (idx % 10), hours=idx % 12)
        events.append(
            {
                "event_id": f"SEED-EV-{ev_counter:04d}",
                "order_id": order_id,
                "event_type": "LabelCreated",
                "event_time": _format_date(ev_dt, ev_counter),
            }
        )
        ev_counter += 1

    # Orphan tracking events
    for orphan_idx in range(1, 5):
        ev_dt = AS_OF - timedelta(days=orphan_idx, hours=3)
        events.append(
            {
                "event_id": f"SEED-EV-{ev_counter:04d}",
                "order_id": f"ORPHAN-TRK-{orphan_idx:03d}",
                "event_type": rng.choice(["PickedUp", "InTransit", "OutForDelivery"]),
                "event_time": _format_date(ev_dt, orphan_idx),
            }
        )
        ev_counter += 1

    # Duplicate webhooks with the same event_id (identical repeats)
    for dup_i in (0, 5, 12, 20):
        events.append(dict(events[dup_i]))

    # Unreadable tracking events (2 distinct kinds)
    events.append(
        {
            "event_id": "SEED-BAD-EV-1",
            "order_id": active_ids[0],
            "event_type": "InTransit",
            "event_time": "32/13/2026 99:00",
        }
    )
    events.append(
        {
            "event_id": "SEED-BAD-EV-2",
            "order_id": "",
            "event_type": "Delivered",
            "event_time": "2026-12-28T10:00:00Z",
        }
    )

    # Billing ledger invoices
    inv_counter = 1
    for i, order in enumerate(orders[:num_valid_orders]):
        order_id = str(order["order_id"])
        carrier = str(order["carrier"]) or "FDX"
        base_usd = CONTRACTED_USD.get(carrier, 480)

        # Include some slight variance and some overbilling
        if i % 7 == 0:
            usd_amount = base_usd + rng.randint(15, 75)
        elif i % 11 == 0:
            usd_amount = base_usd + 4  # within tolerance
        else:
            usd_amount = base_usd

        currency = CURRENCIES[i % len(CURRENCIES)]
        fx = FX_TO_USD[currency]
        amount = round(usd_amount / fx, 2)

        inv = {
            "invoice_id": f"SEED-INV-{inv_counter:04d}",
            "order_id": order_id,
            "carrier": carrier,
            "amount": amount,
            "currency": currency,
            "record_type": "carrier_charge",
        }
        invoices.append(inv)
        inv_counter += 1

        # Duplicate billing: a second invoice_id with same order_id, amount, currency
        if i in {1, 8, 22}:
            invoices.append(
                {
                    "invoice_id": f"SEED-INV-{inv_counter:04d}",
                    "order_id": order_id,
                    "carrier": carrier,
                    "amount": amount,
                    "currency": currency,
                    "record_type": "carrier_charge",
                }
            )
            inv_counter += 1

    # Refund claims (record_type = refund_claim)
    for idx in (3, 9, 15, 21):
        order = orders[idx]
        carrier = str(order["carrier"]) or "DHL"
        currency = rng.choice(["USD", "EUR", "GBP"])
        invoices.append(
            {
                "invoice_id": f"SEED-INV-{inv_counter:04d}",
                "order_id": str(order["order_id"]),
                "carrier": carrier,
                "amount": rng.choice([75, 120, 200, 350]),
                "currency": currency,
                "record_type": "refund_claim",
            }
        )
        inv_counter += 1

    # Orphan billing records
    for orphan_idx in range(1, 5):
        invoices.append(
            {
                "invoice_id": f"SEED-INV-{inv_counter:04d}",
                "order_id": f"ORPHAN-BIL-{orphan_idx:03d}",
                "carrier": CARRIERS[orphan_idx % 3],
                "amount": rng.choice([100, 250, 480]),
                "currency": CURRENCIES[orphan_idx % len(CURRENCIES)],
                "record_type": "carrier_charge",
            }
        )
        inv_counter += 1

    # Unreadable billing records (2 distinct kinds)
    invoices.append(
        {
            "invoice_id": "SEED-BAD-INV-1",
            "order_id": active_ids[1],
            "carrier": "UPS",
            "amount": 300,
            "currency": "XYZ",
            "record_type": "carrier_charge",
        }
    )
    invoices.append(
        {
            "invoice_id": "SEED-BAD-INV-2",
            "order_id": active_ids[2],
            "carrier": "FDX",
            "amount": 500,
            "currency": "USD",
            "record_type": "unknown_type",
        }
    )

    # Write orders.csv
    orders_path = out / "orders.csv"
    with orders_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(
            fh,
            fieldnames=["order_id", "tier", "carrier", "value", "currency", "promised_at", "status"],
        )
        writer.writeheader()
        writer.writerows(orders)

    # Write tracking.json
    tracking_path = out / "tracking.json"
    tracking_path.write_text(json.dumps(events, indent=2), encoding="utf-8")

    # Write billing.json
    billing_path = out / "billing.json"
    billing_path.write_text(json.dumps(invoices, indent=2), encoding="utf-8")

    return {
        "orders_rows": len(orders),
        "events_rows": len(events),
        "invoices_rows": len(invoices),
        "cancelled_orders": len(cancelled_ids),
        "missing_carrier_orders": len(missing_carrier_ids),
    }


if __name__ == "__main__":
    stats = generate_seed()
    print(f"Generated data/seed/: {stats}")
