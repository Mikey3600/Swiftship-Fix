"""Configuration constants matching docs/SPEC.md."""

from decimal import Decimal

DEFAULT_AS_OF = "2026-12-30T00:00:00Z"

REPORTING_CURRENCY = "USD"

FX_RATES: dict[str, Decimal] = {
    "USD": Decimal("1.00"),
    "EUR": Decimal("1.10"),
    "GBP": Decimal("1.25"),
    "INR": Decimal("0.012"),
}

CONTRACTED_RATES_USD: dict[str, Decimal] = {
    "FDX": Decimal("500"),
    "DHL": Decimal("450"),
    "UPS": Decimal("480"),
}

VALID_TIERS = {"Enterprise", "Standard"}
VALID_ORDER_STATUSES = {"active", "cancelled"}
VALID_RECORD_TYPES = {"carrier_charge", "refund_claim"}
VALID_EVENT_TYPES = {
    "LabelCreated",
    "PickedUp",
    "InTransit",
    "Delayed",
    "OutForDelivery",
    "Delivered",
    "Exception",
    "Returned",
}
STALLED_EVENT_TYPES = {"PickedUp", "InTransit", "Delayed", "OutForDelivery"}
