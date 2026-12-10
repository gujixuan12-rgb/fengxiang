"""Small shared helpers: time formatting in the configured timezone, number formatting, logging."""
import datetime as dt
import sys
import time

_TZ = None


def set_timezone(name):
    global _TZ
    _TZ = None
    if not name:
        return
    try:
        from zoneinfo import ZoneInfo
        _TZ = ZoneInfo(name)
    except Exception as e:  # missing tzdata on Windows, typo, ...
        log(f"timezone {name!r} not available ({type(e).__name__}); using local time")


def local(ts=None):
    ts = time.time() if ts is None else ts
    if _TZ is None:
        return dt.datetime.fromtimestamp(ts).astimezone()
    return dt.datetime.fromtimestamp(ts, _TZ)


def fmt(ts=None, pattern="%Y-%m-%d %H:%M"):
    return local(ts).strftime(pattern)


def day_start(ts=None):
    d = local(ts)
    return int(d.replace(hour=0, minute=0, second=0, microsecond=0).timestamp())


def w10k(n, zh=True):
    """1234567 -> 123.5万 (zh) / 1.2M (en)."""
    if n is None:
        return "-"
    n = int(n)
    if zh:
        return f"{n / 1e8:.1f}亿" if n >= 1e8 else f"{n / 1e4:.1f}万" if n >= 1e4 else str(n)
    return f"{n / 1e9:.1f}B" if n >= 1e9 else f"{n / 1e6:.1f}M" if n >= 1e6 else f"{n / 1e3:.1f}K" if n >= 1e3 else str(n)


def num(v):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


def log(*a):
    print(fmt(None, "%m-%d %H:%M:%S"), *a, file=sys.stderr, flush=True)
