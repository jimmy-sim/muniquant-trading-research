"""Offline delayed response check on aligned, validated after-close news.

The live process does not import this file. Keep discovery separate from replay.
"""
from dataclasses import dataclass
from math import sqrt

from .history import HOURS
from .signals import correlation

CUTOFF = 0.60
MIN_BATCH = 5
# (number of days after eligibility, lots on a hit, lots without a hit).
# Direction refers to the sign of the return contrast in the discovery sample.
MODES = {
    "eligible": (0, 2, -1),
    "delayed": (1, 2, -1),
    "equal": (1, 1, -1),
    "hit_only": (1, 1, 0),
    "absence_only": (1, 0, -1),
}


def classify(day, category, sentiment):
    """Return True on one hit, False on absence and None on an unusable batch."""
    batch = [e for e in day.events if e.slot == 0]
    if (len(batch) < MIN_BATCH or
            {e.window for e in batch} != {"after_close", "pre_open"}):
        return None
    count = sum(e.window == "after_close" and e.category == category
                and e.sentiment == sentiment and abs(e.strength) >= CUTOFF for e in batch)
    return bool(count) if count <= 1 else None


def eligible(days, i):
    # Monday to Wednesday publication, Tuesday to Thursday first eligibility,
    # Wednesday to Friday delayed trade. No cross-weekend extrapolation.
    return 0 < i < len(days) and 1 <= days[i].date.weekday() <= 3


def discover(days):
    """Check one predeclared delay on the training slice only.

    Compare the same source dates for both return horizons. Retain at most
    one category/sign with a consistent direction in both halves. Scores
    describe a search, not independent tests of significance.
    """
    categories = sorted({e.category for d in days for e in d.events})
    dates = [i for i in range(1, len(days)-1) if eligible(days, i)]
    returns = [d.prices[-1] / d.prices[0] - 1 for d in days]
    records = []
    for cat in categories:
        for sign in (-1, 1):
            values = [(i, classify(days[i], cat, sign)) for i in dates]
            valid = [(i, hit) for i, hit in values if hit is not None]
            labels = [hit for i, hit in valid]
            n, hits = len(labels), sum(labels)
            row = dict(category=cat, sentiment=sign, total=len(dates), valid=n, hits=hits,
                       accepted=False)
            records.append(row)
            if n < len(dates)/2 or min(hits, n-hits) < 12:
                continue
            now = correlation(labels, [returns[i] for i, hit in valid]) or 0
            later = correlation(labels, [returns[i+1] for i, hit in valid]) or 0
            parts = []
            for early in (True, False):
                pairs = [(hit, returns[i+1]) for i, hit in valid if (i+1 < len(days)//2) == early]
                group = [hit for hit, r in pairs]
                if min(sum(group), len(group)-sum(group)) < 4:
                    parts.append(0.)
                else:
                    parts.append(correlation(group, [r for hit, r in pairs]) or 0.)
            score = abs(later)*sqrt(n)
            row.update(immediate=now, delayed=later, halves=parts, score=score,
                       accepted=score >= 3 and abs(later) > abs(now)
                       and all(half*later > 0 for half in parts))
    winner = max((r for r in records if r["accepted"]), key=lambda r: r["score"], default=None)
    selected = None if winner is None else dict(category=winner["category"],
        sentiment=winner["sentiment"], direction=1 if winner["delayed"] > 0 else -1)
    return dict(cutoff=CUTOFF, min_batch=MIN_BATCH, candidates=records, selected=selected)


@dataclass(frozen=True)
class DelayedRule:
    category: str
    sentiment: int
    direction: int
    mode: str

    def plan(self, days, start, stop):
        """Use each in-session opening batch once. Trade at a scheduled open.

        Use identical source dates for the immediate control and the delayed
        rule. Neither version can use a snapshot before the first live tick.
        """
        if (not 0 <= start < stop <= len(days) or stop-start < 4 or
                self.mode not in MODES or self.sentiment not in (-1, 1) or
                self.direction not in (-1, 1)):
            raise ValueError("Invalid dates, delay or direction")
        offset, hit_size, other_size = MODES[self.mode]
        block = days[start:stop]
        positions = [0]*len(block)
        for i in range(1, len(block)-2):
            if not eligible(block, i):
                continue
            hit = classify(block[i], self.category, self.sentiment)
            if hit is not None:
                positions[i+offset] = self.direction*(hit_size if hit else other_size)
        return [(i*HOURS, positions[i]) for i in range(1, len(block))]
