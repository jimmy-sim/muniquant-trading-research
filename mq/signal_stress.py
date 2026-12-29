"""Change one scheduled decision at a time, with a fresh order path for each case."""

from dataclasses import dataclass

from . import fills
from .history import HOURS


@dataclass(frozen=True)
class Outcome:
    step: int | None  # None is the unmodified schedule
    net_pct: float
    sr: float | None
    closes: int
    orders: int
    costs: float


def single_change(prices, schedule, replacements, *, lag=1):
    """Replay a baseline and each specified one-time substitution at a fixed lag.

    Supply every scheduled target, including repeats, and a final flat target.
    Unchanged replacements are skipped. Each other replacement lasts until
    the next scheduled decision. This assumes that
    the next decision is independent of the altered position. For stateful
    strategies, rerun their callbacks instead. Infeasible paths raise.
    """
    days, partial = divmod(len(prices) - 1, HOURS)
    if partial or days < 3:
        raise ValueError("Need an initial mark and at least three complete days")
    if type(lag) is not int or not 0 <= lag <= 3:
        raise ValueError("Expected a fixed lag of zero to three bars")
    entries = tuple(schedule)
    if not entries or entries[-1][1] != 0:
        raise ValueError("Include a final flat decision")
    positions = {step: index for index, (step, _) in enumerate(entries[:-1])}

    def replay(step, targets):
        changes = fills.changes(targets, days)
        result = fills.fixed(prices, changes, lag)
        return Outcome(step, result.net_pct, result.sr, result.closes,
                       result.orders, result.costs)

    baseline = replay(None, entries)
    cases = []
    for step, target in replacements.items():
        if type(step) is not int or step not in positions or type(target) is not int:
            raise ValueError("Use whole targets at a scheduled step before the exit")
        i = positions[step]
        if entries[i][1] == target:
            continue
        revised = entries[:i] + ((step, target),) + entries[i + 1:]
        cases.append(replay(step, revised))
    return baseline, cases
