"""Price forecasts from Home Assistant and the cheapest time for a job.

Dynamic tariffs publish the prices of today (and from the afternoon on, of
tomorrow) as attributes of their price sensor. The integrations name them
differently, so this module reads the common shapes:

* Nord Pool / Energi Data Service: ``raw_today`` / ``raw_tomorrow`` with
  ``{start, end, value}`` (or ``{hour, price}``)
* Nord Pool: ``today`` / ``tomorrow`` as plain lists of 24 (or 96) prices
* EPEX Spot: ``data`` with ``{start_time, end_time, price_per_kwh}``
* Tibber price helpers: ``today`` / ``tomorrow`` with ``{startsAt, total}``
* anything else with a list of ``{start, price}`` under ``prices`` or ``forecast``

A job with ``cheapest: {window: "00:00-06:00", hours: 2}`` runs in the cheapest
stretch of that window. Without a forecast it starts at the window's beginning.
"""

from __future__ import annotations

import datetime
import time
from dataclasses import dataclass
from typing import Any

import timeplan

LIST_KEYS = ("raw_today", "raw_tomorrow", "prices_today", "prices_tomorrow", "today", "tomorrow",
             "data", "prices", "forecast")
START_KEYS = ("start", "start_time", "startsAt", "starts_at", "from", "time", "hour", "datetime", "date")
END_KEYS = ("end", "end_time", "endsAt", "ends_at", "till", "to", "until")
VALUE_KEYS = ("value", "price", "price_per_kwh", "total", "price_eur_kwh", "price_kwh")


class PriceError(ValueError):
    pass


@dataclass(frozen=True)
class Cheapest:
    window: timeplan.Window
    hours: float = 1.0

    def __str__(self) -> str:
        return f"cheapest {self.hours:g} h in {self.window}"


def parse_cheapest(raw: Any, where: str) -> Cheapest | None:
    if not raw:
        return None
    if isinstance(raw, str):
        raw = {"window": raw}
    if not isinstance(raw, dict):
        raise PriceError(f"{where} must look like {{window: \"00:00-06:00\", hours: 2}}")
    try:
        windows = timeplan.parse_windows(raw.get("window"), f"{where}.window")
    except timeplan.RuleError as err:
        raise PriceError(str(err)) from None
    if len(windows) != 1:
        raise PriceError(f"{where}.window must be one window like 00:00-06:00")
    try:
        hours = float(raw.get("hours") or 1)
    except (TypeError, ValueError):
        raise PriceError(f"{where}.hours must be a number") from None
    w = windows[0]
    length = ((w.end - w.start) % 1440 or 1440) / 60
    if not 0.25 <= hours <= length:
        raise PriceError(f"{where}.hours must be between 0.25 and the length of the window ({length:g} h)")
    return Cheapest(w, hours)


# --------------------------------------------------------------------------- #
# Reading forecasts
# --------------------------------------------------------------------------- #
def _midnight(ts: float, days: int = 0) -> float:
    lt = time.localtime(ts)
    return time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday + days, 0, 0, 0, 0, 0, -1))


def _ts(value: Any, base: float) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        if 0 <= value <= 24:                 # an hour of the day
            return base + float(value) * 3600
        return float(value) / (1000 if value > 1e12 else 1)
    text = str(value).strip()
    if not text:
        return None
    try:
        dt = datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        return time.mktime(dt.timetuple())
    return dt.timestamp()


def _first(item: dict, keys: tuple[str, ...]) -> Any:
    for k in keys:
        if k in item and item[k] not in (None, ""):
            return item[k]
    return None


def _slots_from_list(items: list, base: float) -> list[tuple[float, float | None, float]]:
    out: list[tuple[float, float | None, float]] = []
    if items and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in items):
        step = 86400 / len(items)
        return [(base + i * step, base + (i + 1) * step, float(v)) for i, v in enumerate(items)]
    for item in items:
        if not isinstance(item, dict):
            continue
        start = _ts(_first(item, START_KEYS), base)
        value = _first(item, VALUE_KEYS)
        try:
            price = float(value)
        except (TypeError, ValueError):
            continue
        if start is None:
            continue
        out.append((start, _ts(_first(item, END_KEYS), base), price))
    return out


def forecast(state: dict | None, now: float | None = None) -> list[tuple[float, float, float]]:
    """(start, end, price) slots from a Home Assistant state, sorted, without overlaps."""
    if not state:
        return []
    now = time.time() if now is None else now
    attrs = state.get("attributes") if isinstance(state.get("attributes"), dict) else state
    raw: list[tuple[float, float | None, float]] = []
    for key in LIST_KEYS:
        items = attrs.get(key)
        if not isinstance(items, list) or not items:
            continue
        base = _midnight(now, 1 if "tomorrow" in key else 0)
        raw.extend(_slots_from_list(items, base))
    by_start: dict[float, tuple[float, float | None, float]] = {}
    for s in raw:
        by_start.setdefault(round(s[0]), s)
    starts = sorted(by_start)
    out = []
    for i, k in enumerate(starts):
        start, end, price = by_start[k]
        if end is None or end <= start:
            end = by_start[starts[i + 1]][0] if i + 1 < len(starts) else start + 3600
        out.append((start, end, price))
    return out


# --------------------------------------------------------------------------- #
# Planning
# --------------------------------------------------------------------------- #
def window_instance(w: timeplan.Window, now: float) -> tuple[float, float]:
    """The current or next occurrence of a window as (start, end) timestamps."""
    for d in (-1, 0, 1, 2, 3, 4, 5, 6, 7):
        base = _midnight(now, d)
        if time.localtime(base + 43200).tm_wday not in w.days:
            continue
        ws = base + w.start * 60
        we = (base + w.end * 60) if w.end > w.start else (_midnight(now, d + 1) + w.end * 60)
        if we > now:
            return ws, we
    raise PriceError("window never occurs")   # pragma: no cover - parse_days never returns no days


def block_price(slots: list[tuple[float, float, float]], start: float, end: float) -> float | None:
    """Average price over [start, end), None when the forecast does not cover all of it."""
    covered, total = 0.0, 0.0
    for s, e, p in slots:
        a, b = max(s, start), min(e, end)
        if b > a:
            covered += b - a
            total += (b - a) * p
    if end - start - covered > 60:
        return None
    return total / covered if covered else None


def cheapest_start(slots: list[tuple[float, float, float]], ws: float, we: float, hours: float) -> float | None:
    duration = hours * 3600
    candidates = sorted({ws, *[s for s, _e, _p in slots if ws <= s <= we - duration]})
    best: tuple[float, float] | None = None
    for c in candidates:
        if c + duration > we + 1:
            continue
        p = block_price(slots, c, c + duration)
        if p is None:
            continue
        if best is None or p < best[0] - 1e-9:
            best = (p, c)
    return best[1] if best else None


def plan(cheap: Cheapest, slots: list[tuple[float, float, float]], now: float) -> tuple[float, float, float, bool]:
    """(planned start, window start, window end, from forecast?) for the current or next window."""
    ws, we = window_instance(cheap.window, now)
    start = cheapest_start(slots, ws, we, cheap.hours)
    return (start if start is not None else ws), ws, we, start is not None
