"""Stress contiguous five-day stretches of a filled replay without changing orders."""
from itertools import accumulate
from math import fsum, sqrt
from statistics import median

from .attribution import grouped_cash
from .backtest import Market
from .history import HOURS


def outside_best(daily):
    """Leave losses intact if even the best stretch lost money."""
    if len(daily) <= 5:
        return None
    best = max(fsum(daily[i:i+5]) for i in range(len(daily) - 4))
    return fsum(daily) - max(0., best)


def cash_left(run, control=None):
    """Use the same dates on both sides of an incremental comparison."""
    daily = grouped_cash(run, Market().initial, group_days=1)
    if daily is None:
        raise ValueError("Expected whole days from an observed replay")
    if control is not None:
        other = grouped_cash(control, Market().initial, group_days=1)
        if other is None:
            raise ValueError("Expected whole days from the control")
        daily = [x - y for x, y in zip(daily, other, strict=True)]
    return outside_best(daily)


def closes_left(run, orders):
    """Attribute a close to its fill day. A reversal closes once, resizing never does."""
    days, remainder = divmod(len(run.returns) + 1, HOURS)
    counts = [0] * days
    previous = position = 0
    for tick, target in orders.items():
        if not previous < tick < days * HOURS or position == target:
            raise ValueError("Expected filled changes in chronological order")
        if position and position * target <= 0:
            counts[(tick - 1) // HOURS] += 1
        previous, position = tick, target
    if remainder or position or len(orders) != run.orders or sum(counts) != run.closes:
        raise ValueError("Completed trades disagree with the observed replay")
    remaining = outside_best(counts)
    return None if remaining is None else int(remaining)


def review(runs, orders):
    """The best cash window and busiest window may differ, even on the same path."""
    cash = [cash_left(run) for run in runs]
    trades = [closes_left(r, o) for r, o in zip(runs, orders, strict=True)]
    if not cash or None in cash or None in trades:
        return dict(rolling_p10=None, outside_busiest=None)
    return dict(rolling_p10=sorted(cash)[(len(cash)-1)//10], outside_busiest=min(trades))


def _omissions(run):
    """Full-path Sharpe excluding each five-date window. Keep all other flat hours."""
    r = run.returns
    days, remainder = divmod(len(r) + 1, HOURS)
    if remainder:
        raise ValueError("Expected an observed replay of whole days")
    # observed() omits the first hour. Sum the retained prefix and suffix
    # directly so deleting a large move cannot swamp a small remainder.
    daily = [r[max(0, i*HOURS-1):(i+1)*HOURS-1] for i in range(days)]
    sums = [fsum(d) for d in daily]
    squares = [fsum(x*x for x in d) for d in daily]
    left, right = [list(accumulate(v, initial=0.)) for v in (sums, reversed(sums))]
    left2, right2 = [list(accumulate(v, initial=0.)) for v in (squares, reversed(squares))]
    for i in range(days-4):
        j = days-i-5
        n = (days-5)*HOURS - int(i > 0)
        total, ss = left[i]+right[j], left2[i]+right2[j]
        if n < 2 or ss == 0:
            yield None
            continue
        v = ss - total**2/n
        if v <= 1e-12*ss:
            keep = r[:max(0, i*HOURS-1)] + r[(i+5)*HOURS-1:]
            v = fsum((x - total/n)**2 for x in keep) if min(keep) != max(keep) else 0.
        yield max(-10, min(10, total/n*sqrt(252*HOURS*(n-1)/v))) if v else None


def paired_sharpe(left, right):
    """Range of median gaps over matched omissions. Never drop a bad draw silently."""
    if not left or len(left) != len(right):
        raise ValueError("Expected equal nonempty timing samples")
    paths = [list(_omissions(run)) for run in (*left, *right)]
    size = len(left)
    gaps = []
    for values in zip(*paths, strict=True):
        if None not in values:
            gaps.append(median(a-b for a, b in zip(values[:size], values[size:], strict=True)))
    complete = gaps and len(gaps) == len(paths[0])
    return dict(windows=len(paths[0]), valid=len(gaps),
                low=min(gaps) if complete else None, high=max(gaps) if complete else None)
