"""Retrospective check for fills outside the pre-trade timing model."""

from dataclasses import dataclass
from statistics import median

from . import fills
from .history import HOURS


@dataclass(frozen=True)
class Observations:
    """Unique quote matches in the next 12 ticks, paired with confirmation time.

    Keep the pre-trade Fresh profile and all frozen forecasts intact. This
    wider window is for completed runs only. Repeated prices need a separate
    timing range, so count those observations as ambiguous and omit them.
    """

    reusable: tuple[tuple[int, int], ...]
    long_idle: tuple[tuple[int, int], ...]
    ambiguous: int = 0

    def __post_init__(self):
        if type(self.ambiguous) is not int or self.ambiguous < 0:
            raise ValueError("Invalid count of ambiguous observations")
        for bucket in (self.reusable, self.long_idle):
            if not bucket:
                raise ValueError("Need both idle groups")
            for lag, elapsed in bucket:
                if (type(lag) is not int or not 0 <= lag < HOURS
                        or type(elapsed) is not int or elapsed <= 0):
                    raise ValueError("Expected a unique lag of 0 to 11 bars and positive integer milliseconds")

    def capped(self):
        """Change only lags above three, keeping pair order and time dependencies."""
        def cap(bucket):
            return tuple((min(lag, 3), ms) for lag, ms in bucket)
        return fills.Fresh(cap(self.reusable), cap(self.long_idle), self.ambiguous)


def compare(prices, plan, observations, draws):
    """Measure the effect of the old lag limit with identical scheduled draws.

    Fail on infeasible paths. A zero-change draw still counts in the median.
    """
    capped = observations.capped()
    updated, baseline = [], []
    changed = 0
    for u in draws:
        raw = fills.schedule(plan, observations, u)[0]
        old = fills.schedule(plan, capped, u)[0]
        changed += raw != old
        new_sr = fills.observed(prices, raw).sr
        old_sr = fills.observed(prices, old).sr
        if new_sr is None or old_sr is None:
            raise ValueError("Undefined replay Sharpe")
        updated.append(new_sr)
        baseline.append(old_sr)
    if not updated:
        raise ValueError("Need paired timing draws")
    shifts = [a - b for a, b in zip(updated, baseline)]
    return dict(draws=len(shifts), changed=changed, observed_sr=median(updated),
                capped_sr=median(baseline), median_change=median(shifts),
                min_change=min(shifts), max_change=max(shifts))
