"""Day/time rules shared by quiet hours and scheduled wakes.

Quiet hours are a list of windows, scheduled wakes a list of points in time.
Both start with an optional day spec::

    01:00-07:00                 every day
    mon-fri 22:30-06:00         weekdays, the night into the next morning
    sat,sun 00:00-09:00         weekend
    weekdays 18:00              (scheduled wake) Mon–Fri at 18:00

Days: mon tue wed thu fri sat sun (German mo di mi do fr sa so works too),
ranges like ``mon-fri`` and the words daily / weekdays / weekend
(täglich / werktags / wochenende).

A window that runs past midnight belongs to the day it starts on: with
``fri 22:00-02:00`` Saturday 01:00 is quiet, Friday 01:00 is not.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Any

DAY_NAMES = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_ALIASES = {
    "mo": 0, "mon": 0, "monday": 0, "montag": 0,
    "di": 1, "tue": 1, "tues": 1, "tuesday": 1, "dienstag": 1,
    "mi": 2, "wed": 2, "wednesday": 2, "mittwoch": 2,
    "do": 3, "thu": 3, "thur": 3, "thursday": 3, "donnerstag": 3,
    "fr": 4, "fri": 4, "friday": 4, "freitag": 4,
    "sa": 5, "sat": 5, "saturday": 5, "samstag": 5,
    "so": 6, "sun": 6, "sunday": 6, "sonntag": 6,
}
_GROUPS = {
    "daily": range(7), "everyday": range(7), "täglich": range(7), "taeglich": range(7), "all": range(7),
    "weekdays": range(5), "workdays": range(5), "werktags": range(5), "wochentags": range(5),
    "weekend": (5, 6), "wochenende": (5, 6),
}
ALL_DAYS = frozenset(range(7))
_TIME = r"(\d{1,2}):(\d{2})"
_WINDOW_RE = re.compile(rf"^\s*(?:(.*?)\s+)?{_TIME}\s*-\s*{_TIME}\s*$")
_POINT_RE = re.compile(rf"^\s*(?:(.*?)\s+)?{_TIME}\s*$")


class RuleError(ValueError):
    pass


def parse_days(spec: str | None) -> frozenset[int]:
    if not spec or not spec.strip():
        return ALL_DAYS
    days: set[int] = set()
    for part in re.split(r"[,\s]+", spec.strip().lower()):
        if not part:
            continue
        if part in _GROUPS:
            days.update(_GROUPS[part])
        elif "-" in part:
            a, _, b = part.partition("-")
            if a not in _ALIASES or b not in _ALIASES:
                raise RuleError(f"unknown day range '{part}'")
            i, j = _ALIASES[a], _ALIASES[b]
            days.update(range(i, j + 1) if i <= j else [*range(i, 7), *range(0, j + 1)])
        elif part in _ALIASES:
            days.add(_ALIASES[part])
        else:
            raise RuleError(f"unknown day '{part}'")
    return frozenset(days)


def format_days(days: frozenset[int]) -> str:
    if days == ALL_DAYS:
        return ""
    if days == frozenset(range(5)):
        return "mon-fri"
    if days == frozenset((5, 6)):
        return "sat,sun"
    return ",".join(DAY_NAMES[d] for d in sorted(days))


def _minutes(h: str, m: str) -> int:
    hh, mm = int(h), int(m)
    if hh > 23 or mm > 59:
        raise RuleError(f"invalid time {h}:{m}")
    return hh * 60 + mm


def _hm(minute: int) -> str:
    return f"{minute // 60:02d}:{minute % 60:02d}"


@dataclass(frozen=True)
class Window:
    days: frozenset[int]
    start: int   # minutes since midnight
    end: int

    def contains(self, now: time.struct_time) -> bool:
        minute = now.tm_hour * 60 + now.tm_min
        today, yesterday = now.tm_wday, (now.tm_wday - 1) % 7
        if self.start < self.end:
            return today in self.days and self.start <= minute < self.end
        # Runs past midnight: the part before midnight belongs to today,
        # the part after midnight to the day it started on (yesterday).
        return (today in self.days and minute >= self.start) or (yesterday in self.days and minute < self.end)

    def __str__(self) -> str:
        days = format_days(self.days)
        return f"{days + ' ' if days else ''}{_hm(self.start)}-{_hm(self.end)}"


@dataclass(frozen=True)
class Point:
    days: frozenset[int]
    minute: int

    def __str__(self) -> str:
        days = format_days(self.days)
        return f"{days + ' ' if days else ''}{_hm(self.minute)}"


def _as_list(value: Any) -> list[str]:
    if value in (None, "", False):
        return []
    if isinstance(value, (list, tuple)):
        return [str(v).strip() for v in value if str(v).strip()]
    return [s.strip() for s in re.split(r"[;\n]", str(value)) if s.strip()]


def parse_windows(value: Any, where: str) -> tuple[Window, ...]:
    out = []
    for item in _as_list(value):
        m = _WINDOW_RE.match(item)
        if not m:
            raise RuleError(f"{where}: '{item}' must look like 01:00-07:00 or mon-fri 22:00-06:00")
        try:
            days = parse_days(m.group(1))
            start, end = _minutes(m.group(2), m.group(3)), _minutes(m.group(4), m.group(5))
        except RuleError as err:
            raise RuleError(f"{where}: {err} in '{item}'") from None
        if start == end:
            raise RuleError(f"{where}: start and end are the same in '{item}'")
        out.append(Window(days, start, end))
    return tuple(out)


def parse_points(value: Any, where: str) -> tuple[Point, ...]:
    out = []
    for item in _as_list(value):
        m = _POINT_RE.match(item)
        if not m:
            raise RuleError(f"{where}: '{item}' must look like 18:00 or mon-fri 18:00")
        try:
            out.append(Point(parse_days(m.group(1)), _minutes(m.group(2), m.group(3))))
        except RuleError as err:
            raise RuleError(f"{where}: {err} in '{item}'") from None
    return tuple(out)


def in_any(windows: tuple[Window, ...], now: time.struct_time | None = None) -> bool:
    now = now or time.localtime()
    return any(w.contains(now) for w in windows)


def due_points(points: tuple[Point, ...], since: float, until: float) -> list[Point]:
    """Points whose time lies in (since, until] – checked minute by minute (max. one day)."""
    hits: list[Point] = []
    if not points or until <= since:
        return hits
    t = (int(since) // 60 + 1) * 60          # first full minute after ``since``
    stop = min(until, since + 86400)
    while t <= stop:
        lt = time.localtime(t)
        minute = lt.tm_hour * 60 + lt.tm_min
        hits.extend(p for p in points if p.minute == minute and lt.tm_wday in p.days and p not in hits)
        t += 60
    return hits


def format_list(items: tuple[Any, ...]) -> list[str]:
    return [str(i) for i in items]
