"""Number and duration formatting shared by every frontend."""

from __future__ import annotations


def tokens(n) -> str:
    """1234 -> '1.2k', 56000 -> '56k', 1000000 -> '1M'."""
    n = int(n or 0)
    if n >= 1_000_000:
        return ("%.2fM" % (n / 1e6)).replace(".00M", "M")
    if n >= 10_000:
        return "%dk" % round(n / 1000)
    if n >= 1000:
        return "%.1fk" % (n / 1000)
    return str(n)


def duration(sec) -> str:
    """Seconds -> '45s', '12m', '3h05m', '2d4h'."""
    sec = max(0, int(sec or 0))
    if sec < 60:
        return "%ds" % sec
    m = sec // 60
    if m < 60:
        return "%dm" % m
    h, m = divmod(m, 60)
    if h < 24:
        return "%dh%02dm" % (h, m)
    d, h = divmod(h, 24)
    return "%dd%dh" % (d, h)


def parse_iso(value) -> float | None:
    """ISO-8601 text (trailing Z allowed) -> epoch seconds, or None."""
    if not isinstance(value, str) or not value:
        return None
    from datetime import datetime, timezone
    text = value.strip()
    if text[-1:] in ("Z", "z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        # Python 3.9 only accepts 3 or 6 fraction digits: normalise to 6.
        head, _, rest = text.partition(".")
        digits = "".join(c for c in rest if c.isdigit())
        try:
            dt = datetime.fromisoformat(head + "." + (digits + "000000")[:6] + rest[len(digits):])
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()
