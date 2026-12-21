"""Sleep prediction: learn from the stored wakes when a server is usually needed::

    servers:
      big:
        predict:
          prewake: true             # wake shortly before the usual time, so nobody waits
          lead_minutes: 10
          early_sleep_minutes: 15   # when it is usually not needed in the next hours: sleep after 15 min idle
          min_share: 0.5            # a slot counts as "usual" when used in half of the weeks
          weeks: 6                  # how far back to look

The model counts, per weekday and hour, in how many of the last weeks a request (or a DNS
lookup) woke the server and the wake was really used. False wakes don't count.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

DAY_NAMES = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
WEEK = 7 * 86400


class PredictError(ValueError):
    pass


@dataclass(frozen=True)
class PredictConfig:
    prewake: bool = False
    lead_minutes: float = 10.0
    early_sleep_minutes: float = 0.0
    min_share: float = 0.5
    weeks: int = 6
    low_share: float = 0.15         # below this a slot counts as "usually not needed"


def parse_predict(raw: Any, where: str) -> PredictConfig | None:
    if raw is None or raw is False:
        return None
    if raw is True:
        return PredictConfig(prewake=True)
    if not isinstance(raw, dict):
        raise PredictError(f"{where} must be true or a mapping (prewake, lead_minutes, early_sleep_minutes …)")
    if not raw.get("enabled", True):
        return None

    def num(name: str, default: float, low: float, high: float) -> float:
        v = raw.get(name)
        try:
            n = float(default if v in (None, "") else v)
        except (TypeError, ValueError):
            raise PredictError(f"{where}.{name} must be a number") from None
        if not low <= n <= high:
            raise PredictError(f"{where}.{name} must be between {low:g} and {high:g}")
        return n

    return PredictConfig(prewake=bool(raw.get("prewake", True)), lead_minutes=num("lead_minutes", 10, 0, 120),
                         early_sleep_minutes=num("early_sleep_minutes", 0, 0, 1440),
                         min_share=num("min_share", 0.5, 0.1, 1), weeks=int(num("weeks", 6, 2, 26)))


@dataclass
class Slot:
    weeks: set = field(default_factory=set)
    minutes: list = field(default_factory=list)   # minute of the hour of the first wake per week

    def median_minute(self) -> int:
        m = sorted(self.minutes)
        return m[len(m) // 2] if m else 0


@dataclass
class Model:
    weeks: int                                    # weeks the history really covers (at most cfg.weeks)
    slots: dict = field(default_factory=dict)     # (weekday, hour) -> Slot

    def share(self, wday: int, hour: int) -> float:
        s = self.slots.get((wday, hour))
        return len(s.weeks) / self.weeks if s and self.weeks else 0.0

    def grid(self) -> list[list[float]]:
        """7 × 24 shares, Monday first – for the dashboard heatmap."""
        return [[round(self.share(d, h), 2) for h in range(24)] for d in range(7)]


def build(wakes: list[float], weeks: int, now: float, first_seen: float | None = None) -> Model:
    """wakes: timestamps of used wakes of one server. first_seen: oldest stored event (limits the weeks)."""
    span = weeks
    if first_seen:
        span = max(1, min(weeks, int((now - first_seen) // WEEK) or 1))
    model = Model(span)
    since = now - span * WEEK
    for ts in sorted(wakes):
        if ts < since or ts > now:
            continue
        lt = time.localtime(ts)
        week = int((now - ts) // WEEK)
        slot = model.slots.setdefault((lt.tm_wday, lt.tm_hour), Slot())
        if week in slot.weeks:
            continue
        slot.weeks.add(week)
        slot.minutes.append(lt.tm_min)
    return model


def _hour_start(ts: float) -> float:
    lt = time.localtime(ts)
    return time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, lt.tm_hour, 0, 0, 0, 0, -1))


def next_use(model: Model, now: float, min_share: float, horizon_hours: int = 36) -> dict | None:
    """The next slot that is usually used: {"at": usual first wake, "share", "slot": slot start}."""
    if model.weeks < 2:
        return None
    start = _hour_start(now)
    for i in range(horizon_hours + 1):
        slot_start = _hour_start(start + i * 3600 + 1800)   # +30 min: safe across DST changes
        lt = time.localtime(slot_start)
        share = model.share(lt.tm_wday, lt.tm_hour)
        if share >= min_share:
            at = slot_start + model.slots[(lt.tm_wday, lt.tm_hour)].median_minute() * 60
            if at + 300 < now:
                continue
            return {"at": at, "share": round(share, 2), "slot": slot_start}
    return None


def quiet_ahead(model: Model, now: float, hours: int = 2, low_share: float = 0.15) -> bool:
    """True when the server is usually not needed now and in the next hours (enough history only)."""
    if model.weeks < 2:
        return False
    start = _hour_start(now)
    for i in range(hours + 1):
        lt = time.localtime(_hour_start(start + i * 3600 + 1800))
        if model.share(lt.tm_wday, lt.tm_hour) >= low_share:
            return False
    return True


def usual_times(model: Model, min_share: float, lang: str = "en") -> list[str]:
    """Readable usual times like "mon–fri 20–21, sat 11–12": neighbouring hours of a day are
    merged, and so are neighbouring days with the same hours."""
    names = DAY_NAMES if lang != "de" else ("Mo", "Di", "Mi", "Do", "Fr", "Sa", "So")
    per_day = []
    for d in range(7):
        hours = [h for h in range(24) if model.share(d, h) >= min_share]
        runs: list[list[int]] = []
        for h in hours:
            if runs and h == runs[-1][-1] + 1:
                runs[-1].append(h)
            else:
                runs.append([h])
        per_day.append([f"{r[0]:02d}–{(r[-1] + 1) % 24:02d}" for r in runs])
    out = []
    for span in sorted({s for spans in per_day for s in spans}):
        days = [d for d in range(7) if span in per_day[d]]
        groups: list[list[int]] = []
        for d in days:
            if groups and d == groups[-1][-1] + 1:
                groups[-1].append(d)
            else:
                groups.append([d])
        label = ", ".join(names[g[0]] if len(g) == 1 else f"{names[g[0]]}–{names[g[-1]]}" for g in groups)
        out.append((days[0], f"{label} {span}"))
    return [text for _, text in sorted(out)]
