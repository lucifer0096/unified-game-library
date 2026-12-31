"""Acquired-date normalisation to ISO YYYY-MM-DD (issue #11).

Real store exports use three different date formats:
- Steam licenses:  ``17 May, 2024``
- Epic purchases:  ``Dec 20, 2026``
- GOG orders:      ``2025-03-29`` (ISO)

``normalize_acquired_date`` accepts those three (plus ISO datetimes and the
demo CSV's ISO dates) and returns ``YYYY-MM-DD``. Anything else returns
``None`` -- callers store NULL and count it as unparseable; dates are never
guessed.
"""

from __future__ import annotations

from datetime import datetime

_FORMATS = (
    "%Y-%m-%d",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%d %H:%M:%S",
    "%d %B, %Y",   # Steam: 17 May, 2024
    "%d %B %Y",    # Steam variant without comma
    "%d %b, %Y",
    "%d %b %Y",
    "%b %d, %Y",   # Epic: Dec 20, 2026
    "%B %d, %Y",   # Epic variant, full month name
    "%Y/%m/%d",
)


def normalize_acquired_date(value) -> str | None:
    """Return ISO ``YYYY-MM-DD`` for a known store date format, else None."""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    for fmt in _FORMATS:
        try:
            return datetime.strptime(text, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return None


def is_unparseable_date(value) -> bool:
    """True when a non-empty date string is present but not in a known format."""
    if value is None:
        return False
    text = str(value).strip()
    return bool(text) and normalize_acquired_date(text) is None
