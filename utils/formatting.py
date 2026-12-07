"""Clinical formatting helpers respecting precision and missing-value rules."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))


def to_ist_aware(dt: datetime) -> datetime:
    """Normalize naive or tz-aware datetimes to IST-aware for safe temporal comparison."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=IST)
    return dt.astimezone(IST)


def fmt_value(val: float | int | None, decimals: int = 1, unit: str = "") -> str:
    """Format numeric clinical measurements safely; never replace None with 0."""
    if val is None:
        return "Information unavailable"
    formatted = f"{val:.{decimals}f}"
    return f"{formatted} {unit}".strip() if unit else formatted


def fmt_pct(val: float | None, decimals: int = 1) -> str:
    if val is None:
        return "Information unavailable"
    return f"{val:.{decimals}f}%"


def mask_uhid_for_log(uhid: str) -> str:
    """Mask patient UHID before writing to technical logs."""
    clean = str(uhid or "").strip()
    if len(clean) <= 4:
        return "****"
    return "*" * (len(clean) - 4) + clean[-4:]
