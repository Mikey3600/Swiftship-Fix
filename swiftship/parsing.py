"""Parsing, normalization, and monetary conversion utilities."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

from swiftship.config import FX_RATES

_SLASH_DT_RE = re.compile(r"^\d{2}/\d{2}/\d{4} \d{2}:\d{2}$")
_MON_DT_RE = re.compile(r"^\d{2}-[A-Za-z]{3}-\d{4} \d{2}:\d{2}$")
MAX_AMOUNT = Decimal("1000000000")
MIN_YEAR = 1970
MAX_YEAR = 2100


def require_non_empty_str(value: Any, field_name: str) -> str:
    if value is None or isinstance(value, bool):
        raise ValueError(f"Missing or invalid {field_name}: {value!r}")
    text = str(value).strip()
    if not text:
        raise ValueError(f"Missing or empty {field_name}: {value!r}")
    return text


def normalize_currency(value: Any, field_name: str = "currency") -> str:
    text = require_non_empty_str(value, field_name).upper()
    if text not in FX_RATES:
        raise ValueError(f"Unsupported {field_name}: {value!r}")
    return text


def to_cents(value: Any, field_name: str = "amount") -> int:
    if value is None or isinstance(value, bool):
        raise ValueError(f"Invalid {field_name}: {value!r}")
    text = str(value).strip()
    if not text:
        raise ValueError(f"Missing or empty {field_name}: {value!r}")
    try:
        dec = Decimal(text)
    except InvalidOperation as exc:
        raise ValueError(f"Invalid {field_name}: {value!r}") from exc
    if not dec.is_finite():
        raise ValueError(f"Invalid {field_name}: {value!r}")
    if dec < 0:
        raise ValueError(f"Negative {field_name}: {value!r}")
    if dec > MAX_AMOUNT:
        raise ValueError(f"Amount exceeds maximum allowed ({MAX_AMOUNT:,}) for {field_name}: {value!r}")
    cents = (dec * Decimal("100")).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return int(cents)


def to_usd_cents(amount_cents: int, currency: str, field_name: str = "currency") -> int:
    curr = normalize_currency(currency, field_name)
    rate = FX_RATES[curr]
    usd_cents = (Decimal(amount_cents) * rate).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return int(usd_cents)


def parse_timestamp(value: Any, field_name: str = "timestamp") -> str:
    """Parse ISO 8601, DD/MM/YYYY HH:MM, or DD-Mon-YYYY HH:MM to UTC ISO-8601 string."""
    text = require_non_empty_str(value, field_name)

    dt: datetime | None = None

    if _SLASH_DT_RE.match(text):
        try:
            dt = datetime.strptime(text, "%d/%m/%Y %H:%M")
        except (ValueError, OverflowError) as exc:
            raise ValueError(f"Invalid {field_name}: {value!r}") from exc
        dt = dt.replace(tzinfo=timezone.utc)
    elif _MON_DT_RE.match(text):
        try:
            dt = datetime.strptime(text, "%d-%b-%Y %H:%M")
        except (ValueError, OverflowError) as exc:
            raise ValueError(f"Invalid {field_name}: {value!r}") from exc
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        iso_candidate = text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text
        try:
            dt = datetime.fromisoformat(iso_candidate)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            else:
                dt = dt.astimezone(timezone.utc)
        except (ValueError, OverflowError) as exc:
            raise ValueError(f"Invalid {field_name}: {value!r}") from exc

    if not (MIN_YEAR <= dt.year <= MAX_YEAR):
        raise ValueError(f"Out-of-range {field_name}: {value!r}")

    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def serialize_raw_record(record: Any) -> str:
    if isinstance(record, str):
        return record
    if isinstance(record, dict) and any(not isinstance(k, str) for k in record):
        normalized = {("__extra__" if k is None else str(k)): v for k, v in record.items()}
        return json.dumps(normalized, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    try:
        return json.dumps(record, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    except (TypeError, ValueError):
        return repr(record)


def quarantine_hash(source: str, raw_record: str) -> str:
    payload = f"{source}\x00{raw_record}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()
