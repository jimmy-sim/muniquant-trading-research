"""Read the reviewed hourly History format. Never import the supplied bot or client."""

import csv
import hashlib
import io
import math
import random
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

HOURS = 12
WEEK = ("Mon", "Tue", "Wed", "Thu", "Fri")
HOUR = timedelta(hours=1)


@dataclass(frozen=True)
class Event:
    slot: int  # first tradable bar within the destination day, zero is 08:00
    category: str
    strength: float  # signed
    window: str
    zero_sentiment: int = 0  # preserve an observed sign at zero strength

    @property
    def sentiment(self):
        return (int(self.strength > 0) - int(self.strength < 0)) or self.zero_sentiment


@dataclass(frozen=True)
class Day:
    date: date
    prices: tuple[float, ...]  # 08:00 open followed by the 12 hourly closes
    events: tuple[Event, ...] = ()


@dataclass(frozen=True)
class History:
    days: tuple[Day, ...]
    digest: str
    pending: int = 0  # news first tradable beyond the last historical bar


def next_day(day):
    return day + timedelta(days=3 if day.weekday() == 4 else 1)


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def stamp(value):
    return datetime.strptime(value, "%Y-%m-%d %H:%M")


def prices(row):
    values = tuple(float(row[k]) for k in ("open", "high", "low", "close"))
    o, h, l, c = values
    require(all(math.isfinite(p) and p > 0 for p in values)
            and l <= min(o, c) <= max(o, c) <= h, "Invalid OHLC")
    volume = int(row["volume_lots"])
    require(volume >= 0, "Negative volume")
    return *values, volume


def read_history(folder: Path) -> History:
    digest = hashlib.sha256()

    def table(name, columns):
        data = (folder / (name + ".csv")).read_bytes()
        digest.update(hashlib.sha256(data).digest())
        reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig"), newline=""))
        fields = reader.fieldnames or []
        require(len(fields) == len(set(fields)) and set(columns.split()) <= set(fields),
                f"Check {name}.csv headers")
        rows = list(reader)
        require(all(None not in row and all(row[c] and row[c].strip() for c in columns.split())
                    for row in rows), f"Incomplete {name} row")
        return rows

    cols = "weekday open high low close volume_lots"
    daily = table("prices_daily", "date " + cols)
    hourly = table("prices_hourly", "timestamp bar_end avg_spread_usd " + cols)
    news = table("news", "news_id timestamp weekday window category sentiment strength "
                         "headline tradable_from_bar")
    require(daily and len(hourly) == HOURS * len(daily), "Expected 12 bars per date")
    paths = {}
    clock = {}
    prev = None
    last = None
    for i, row in enumerate(daily):
        day = date.fromisoformat(row["date"])
        require(day.weekday() < 5 and row["weekday"] == WEEK[day.weekday()]
                and (prev is None or day == next_day(prev)), f"Calendar gap or duplicate at {day}")
        prev = day
        bars = []
        for h in range(HOURS):
            entry = hourly[i * HOURS + h]
            start = datetime(day.year, day.month, day.day, 8 + h)
            require(entry["weekday"] == row["weekday"] and stamp(entry["timestamp"]) == start
                    and stamp(entry["bar_end"]) == start + HOUR, f"Bad clock at {start}")
            require(0 <= float(entry["avg_spread_usd"]) < math.inf, "Invalid spread")
            bar = prices(entry)
            require(last is None or bar[0] == last, f"Discontinuous price at {start}")
            last = bar[3]
            bars.append(bar)
            clock[start] = (day, h)
        o, hi, lo, c, v = zip(*bars)
        require(prices(row) == (o[0], max(hi), min(lo), c[-1], sum(v)),
                f"Daily rollup mismatch at {day}")
        paths[day] = (o[0], *c)

    ids = set()
    events = {d: [] for d in paths}
    pending = 0
    for row in news:
        require(row["news_id"] not in ids, "Repeated news ID")
        ids.add(row["news_id"])
        pub = stamp(row["timestamp"])
        tradable = stamp(row["tradable_from_bar"])
        require(pub.date() in paths and row["weekday"] == WEEK[pub.weekday()],
                "News outside publication calendar")
        window = "pre_open" if pub.hour < 8 else "after_close" if pub.hour >= 20 else "intraday"
        require(row["window"] == window and tradable >= pub, "News publication timing mismatch")
        if window == "pre_open":
            expected = pub.replace(hour=8, minute=0)
        elif pub.hour >= 19:
            expected = datetime.combine(next_day(pub.date()), datetime.min.time()).replace(hour=8)
        else:
            expected = pub.replace(minute=0) + (HOUR if pub.minute else timedelta())
        require(tradable == expected, "Inspect unexpected first tradable bar")
        category = row["category"]
        strength = float(row["strength"])
        sign = {"positive": 1, "negative": -1}.get(row["sentiment"])
        require(re.fullmatch("[A-Z][A-Z0-9_]{0,63}", category) and sign and 0 <= strength <= 1,
                "Unexpected news metadata")
        if tradable not in clock:
            require(tradable > max(clock), "Missing tradable bar")
            pending += 1
            continue
        day, slot = clock[tradable]
        events[day].append(Event(slot, category, sign * strength, window, sign if not strength else 0))
    return History(tuple(Day(d, p, tuple(events[d])) for d, p in paths.items()),
                   digest.hexdigest(), pending)


def fixture(size=1040, seed=811):
    """Original, deterministic teaching market. A weak planted opening effect."""
    rng = random.Random(seed)
    days = []
    day = date(2019, 1, 2)
    last = 2500.0
    for _ in range(size):
        sign = rng.choice((-1, 0, 0, 1))
        events = [Event(0, "DEMO", sign * 0.8, "pre_open")] if sign else []
        events.append(Event(3, "OTHER", rng.uniform(-1, 1), "intraday"))
        path = [last]
        for h in range(HOURS):
            last += rng.gauss(0, 4) + (sign * 6 if h == 0 else 0)
            path.append(last)
        days.append(Day(day, tuple(path), tuple(events)))
        day = next_day(day)
    return History(tuple(days), hashlib.sha256(repr(days).encode()).hexdigest())


def response_fixture(size=1040, seed=811):
    """Owned example. At 11:00 the second event predicts moves starting at noon."""
    days = []
    last = 2500.
    for day in fixture(size, seed).days:
        signal = day.events[-1]
        path = [last]
        for i in range(HOURS):
            effect = 2 * signal.sentiment if signal.slot < i <= signal.slot + 3 else 0
            last += day.prices[i+1] - day.prices[i] + effect
            path.append(last)
        days.append(Day(day.date, tuple(path), day.events))
    return History(tuple(days), hashlib.sha256(repr(days).encode()).hexdigest())
