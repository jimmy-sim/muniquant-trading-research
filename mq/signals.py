"""Small, explicit candidate library. All features are available by their decision tick."""

import math
from collections import Counter
from dataclasses import dataclass
from itertools import combinations

from .history import HOURS, WEEK, next_day

# Hold the direction fixed while changing only exposure at 14:00.
SCHEDULES = {"morning": (1, 0), "afternoon": (0, 1), "staged": (1, 2)}


def sign(x):
    return (x > 0) - (x < 0)


@dataclass(frozen=True)
class Rule:
    name: str
    side: int = 1
    exit: str = "signal"
    other: str = ""
    weight: int = 1
    other_side: int = 1

    @property
    def label(self):
        base = ("+" if self.side == 1 else "-") + self.name
        if self.other:
            return f"{self.weight}*{base} " + ("+" if self.other_side == 1 else "-") + self.other
        return base if self.exit == "signal" else base + "/" + self.exit

    @property
    def noon(self):
        return self.name.startswith("noon.")

    @property
    def paired(self):
        return self.name.startswith("agree.")

    @property
    def batch(self):
        return self.name.startswith(("batch.", "explicit."))

    def counterpart(self):
        if not self.batch:
            raise ValueError("Expected a batch rule")
        label, cat = self.name.split(".")
        return Rule(("explicit." if label == "batch" else "batch.") + cat, self.side)

    def plan(self, features, start, stop):
        a = [x * self.side * self.weight for x in features[self.name][start:stop]]
        if len(a) != stop - start or len(a) < 2:
            raise ValueError("Invalid window")
        if self.noon:
            if self.other or self.exit != "signal":
                raise ValueError("Noon signals exit at day close")
            return [(i * HOURS + offset, target) for i, s in enumerate(a[:-1])
                    for offset, target in ((4, s), (HOURS, 0))]
        if self.paired:
            if self.other or self.weight != 1 or self.exit not in ("signal", *SCHEDULES):
                raise ValueError("Opening agreement needs a standalone schedule")
            # Don't require a complete first-day news snapshot at startup.
            a[0] = 0
        if self.batch:
            if self.other or self.weight != 1 or self.exit != "signal":
                raise ValueError("Batch controls need identical one-lot timing")
            a[0] = 0
        if self.exit in SCHEDULES:
            if self.other or self.weight != 1:
                raise ValueError("Compare schedules on a single unscaled signal")
            am, pm = SCHEDULES[self.exit]
            plan = [(i * HOURS + offset, s * size) for i, s in enumerate(a[:-1])
                    for offset, size in ((0, am), (6, pm))]
            return plan + [((len(a) - 1) * HOURS, 0)]
        if self.other:
            if self.other.startswith(("noon.", "agree.", "batch.", "explicit.")) or self.exit != "signal":
                raise ValueError("Combine only same-clock daily targets")
            b = features[self.other][start:stop]
            a = [s + self.other_side * t for s, t in zip(a, b)]
        targets = exits(a, self.exit)
        targets[-1] = 0
        return [(i * HOURS, s) for i, s in enumerate(targets)]


def exits(raw, style):
    """On a new episode, hold for one/two days, or stop after two at most.
    A still-active episode cannot immediately retrigger a timed-out position.
    """
    if style == "signal":
        return list(raw)
    if style == "long":
        return [max(0, s) for s in raw]
    if style == "short":
        return [min(0, s) for s in raw]
    if style not in ("hold1", "hold2", "max2"):
        raise ValueError("Unknown exit")
    result = []
    prior = held = remaining = 0
    for s in raw:
        if style == "max2" and s != held:
            remaining = 0
        if not remaining and s and s != prior:
            held, remaining = s, 1 if style == "hold1" else 2
        result.append(held if remaining else 0)
        remaining = max(0, remaining - 1)
        prior = s
    return result


def categories(training):
    """Define category screens from discovery frequencies alone."""
    counts = Counter(e.category for d in training for e in d.events if e.slot == 0)
    return sorted(counts, key=lambda k: (-counts[k], k))[:9]


def opening_votes(events):
    """Exactly one eligible, nonzero, opening item per voting category."""
    votes = {}
    for event in events:
        if event.slot != 0:
            continue
        name = event.category
        if name in votes or event.window not in ("pre_open", "after_close"):
            votes[name] = 0
        else:
            votes[name] = sign(event.strength)
    return votes


def frequent_agreement(training, cats):
    """Choose by distinct dates alone. Never inspect prices or later windows."""
    counts = Counter()
    for day in training:
        votes = opening_votes(day.events)
        available = sorted(c for c in cats if votes.get(c))
        counts.update((a, b) for a, b in combinations(available, 2) if votes[a] == votes[b])
    ranked = sorted(counts, key=lambda x: (-counts[x], x))
    return {f"agree.{a}.{b}": counts[a, b] for a, b in ranked}


def boundary_votes(day, cat):
    """Two matched controls on the same opening. Return None if not usable."""
    if 5 < day.date.day < 26:
        return None
    opening = [e for e in day.events if e.slot == 0]
    pre = [e for e in opening if e.window == "pre_open"]
    if len(opening) < 4 or not pre or any(e.sentiment not in (-1, 1) for e in opening):
        return None
    signs = [e.sentiment for e in pre if e.category == cat]
    if signs.count(-1) > 1:
        return None
    if -1 in signs:
        return 1, 1
    return -1, -int(1 in signs)


def boundary_support(training, cats):
    """One category by discovery counts, without looking at returns."""
    counts = {}
    for cat in cats[:3]:
        split = Counter(boundary_votes(day, cat) for day in training)
        yes = split[1, 1]
        no = split[-1, -1] + split[-1, 0]
        if yes and no:
            counts[cat] = dict(negative=yes, other=no, explicit=split[-1, -1])
    order = sorted(counts, key=lambda c: (-min(counts[c]["negative"], counts[c]["other"]), c))
    return {c: counts[c] for c in order}


def build(days, cats, agreement="", batch_category=""):
    out = {}
    closes = []
    streak = 0
    if agreement:
        _, left, right = agreement.split(".")
    for i, day in enumerate(days):
        weekday = WEEK[day.date.weekday()]
        opening = [e for e in day.events if e.slot == 0]
        early = [e for e in day.events if 0 < e.slot <= 4]
        row = {
            "streak3": -sign(streak) if abs(streak) >= 3 else 0,
            "sma20": -sign(closes[-1] - math.fsum(closes[-20:]) / 20) if i >= 20 else 0,
            "move3": sign(closes[-1] - closes[-4]) if i >= 4 else 0,
            "month_end": int(next_day(day.date).month != day.date.month),
            "month_start": int(i > 0 and days[i - 1].date.month != day.date.month),
            "open.all": sign(math.fsum(e.strength for e in opening)),
            "noon.all": sign(math.fsum(e.strength for e in early)),
        }
        if agreement:
            votes = opening_votes(opening)
            a, b = votes.get(left, 0), votes.get(right, 0)
            row[agreement] = a if a == b else 0
        if batch_category:
            both, observed = boundary_votes(day, batch_category) or (0, 0)
            row["batch." + batch_category] = both
            row["explicit." + batch_category] = observed
        for w in WEEK:
            row["weekday." + w] = int(weekday == w)
        for cat in cats:
            batch = [e for e in opening if e.category == cat]
            row["open.signed." + cat] = sign(math.fsum(e.strength for e in batch))
            row["open.present." + cat] = int(bool(batch))
            row["noon.signed." + cat] = sign(math.fsum(e.strength for e in early if e.category == cat))
        # Prior practice hypothesis. Check only three common categories,
        # and require an observed item for either direction.
        boundary = day.date.day <= 5 or day.date.day >= 26
        for cat in cats[:3]:
            signed = {sign(e.strength) for e in opening
                      if e.window == "pre_open" and e.category == cat}
            for label, value in (("neg", -1), ("pos", 1)):
                row[f"boundary.{label}.{cat}"] = int(boundary and value in signed)
        if cats:
            # Presence only. Silence is not a sell order.
            present = any(e.category == cats[0] and e.window == "pre_open" for e in opening)
            for w in WEEK:
                row[f"pre.{cats[0]}.{w}"] = int(present and weekday == w)
        for name, value in row.items():
            out.setdefault(name, []).append(value)
        # This close first participates in the following day's opening decision.
        change = sign(day.prices[-1] - day.prices[0])
        streak = streak + change if sign(streak) == change else change
        closes.append(day.prices[-1])
    return out


def family(rule):
    if rule.other:
        return "blend"
    if rule.paired:
        return "agreement"
    if rule.batch:
        return "batch"
    if rule.name.startswith("boundary."):
        return "boundary"
    if rule.name.startswith(("open.", "pre.", "noon.")):
        return "news"
    if rule.name.startswith(("weekday.", "month_")):
        return "calendar"
    return "price"


def correlation(a, b):
    """Pearson correlation of aligned net hourly returns, including flat bars."""
    if len(a) != len(b) or len(a) < 2:
        raise ValueError("Need aligned full paths")
    x, y = math.fsum(a) / len(a), math.fsum(b) / len(b)
    den = math.sqrt(math.fsum((v - x) ** 2 for v in a) * math.fsum((v - y) ** 2 for v in b))
    return math.fsum((v - x) * (w - y) for v, w in zip(a, b)) / den if den else None
