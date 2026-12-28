"""Offline comparison of a proposed strategy against each simpler version."""

from math import fsum, isfinite
from statistics import median

from . import concentration, fills
from .attribution import grouped_cash
from .backtest import Market
from .history import HOURS
from .selection import paired_review


def _difference(a, b):
    return None if a.sr is None or b.sr is None else a.sr - b.sr


def _less_best_week(left, right):
    # Subtract *before* finding the strongest week. A good week for both
    # strategies is not necessarily a good week for the added signal.
    capital = Market().initial
    a, b = (grouped_cash(r, capital) for r in (left, right))
    if a is None or b is None:
        return None
    extra = [x - y for x, y in zip(a, b, strict=True)]
    return fsum(extra) - max(0., max(extra))


def compare(prices, plans, profile, *, lead, draws=31, seed=1731):
    """One historical window. Positive differences favor the lead.

    Pass predeclared target changes, including the final exit, for each
    version. Share the random draw at each decision time. Removing a signal
    can change idle time, trade count, reversals and the cost of later orders.
    Rebuild every order queue independently. Keep empty plans in the report.
    """
    if lead not in plans or len(plans) < 2:
        raise ValueError("Name the proposed rule and at least one simpler version")
    days, remainder = divmod(len(prices) - 1, HOURS)
    if remainder or any(not isfinite(x) or x <= 0 for x in prices):
        raise ValueError("Expected complete days of positive marks")
    samples = fills.draws(days, draws, seed)
    runs, fixed = {}, {}
    for label, plan in plans.items():
        if fills.changes(plan.items(), days) != plan:
            raise ValueError("Expected actual changes from the first tick onward")
        runs[label] = [fills.observed(prices, fills.schedule(plan, profile, u)[0])
                       for u in samples]
        fixed[label] = [fills.fixed(prices, plan, lag) for lag in range(4)]

    result = {}
    left = runs[lead]
    for label, right in runs.items():
        if label == lead:
            continue
        evidence = paired_review(left, right, seed)
        gaps = [_difference(x, y) for x, y in zip(left, right, strict=True)]
        defined = [g for g in gaps if g is not None]
        fixed_gaps = [_difference(x, y) for x, y in zip(fixed[lead], fixed[label], strict=True)]
        extra = [(a.net_pct - b.net_pct) * Market().initial / 100
                 for a, b in zip(left, right, strict=True)]
        rest = [_less_best_week(a, b) for a, b in zip(left, right, strict=True)]
        floor = None if None in rest else sorted(rest)[(draws - 1) // 10]
        rolling = [concentration.cash_left(a, b) for a, b in zip(left, right, strict=True)]
        rolling_floor = None if None in rolling else sorted(rolling)[(draws - 1) // 10]
        sensitivity = concentration.paired_sharpe(left, right)
        flags = list(evidence["flags"])
        sampled_loss = len(defined) == draws and max(defined) < 0
        fixed_loss = None not in fixed_gaps and max(fixed_gaps) < 0
        if sampled_loss:
            flags.append("simpler rule leads on every sampled delay")
        if fixed_loss:
            flags.append("simpler rule leads at all four fixed delays")
        if floor is None:
            flags.append("insufficient complete weeks")
        elif median(extra) > 1e-6 and floor <= 1e-6:
            flags.append("extra profit vulnerable to one week or timing")
        elif floor > 1e-6 and rolling_floor is not None and rolling_floor <= 1e-6:
            flags.append("extra profit depends on five days spanning two groups")
        gap = evidence["median_sr"] or 0
        if sensitivity["low"] is None:
            flags.append("undefined Sharpe after five-day omission")
        elif (gap > 0 >= sensitivity["low"] or gap < 0 <= sensitivity["high"]):
            flags.append("five days can erase the Sharpe lead")
        # Flag strong conflicts for review. Keep the declared order intact.
        points = evidence["points"]
        review = (sampled_loss and fixed_loss and right[0].closes >= 8
                  and max(points) <= 0 and min(points) < 0)
        result[label] = dict(
            closes=(left[0].closes, right[0].closes),
            draws=draws, defined=len(defined), wins=sum(d > 0 for d in defined),
            ties=sum(d == 0 for d in defined), delta_sr=evidence["median_sr"],
            fixed_delta_sr=fixed_gaps, delta_points=points, review_simpler=review,
            resampled=evidence["path"], delta_cash=median(extra),
            ex_week_p10=floor, ex_rolling_p10=rolling_floor,
            rolling_sr=sensitivity, flags=flags)
    return result
