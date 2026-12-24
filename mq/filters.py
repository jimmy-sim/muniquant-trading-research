"""Does excluding complete trades improve a rule after costs and timing? Offline only.

Both plans use 1-based quote indices, with a final day reserved for safety.
Use after fixing a candidate and its natural unfiltered control. No optimization.
"""
from statistics import median

from .backtest import FIELDS, Market
from .fills import observed, schedule
from .history import HOURS


def _trades(plan, end):
    """Isolated round trips only. Refuse a resize, reversal or unmatched exit."""
    previous = 0
    start = size = 0
    trades = []
    for at, target in plan.items():
        if (type(at) is not int or type(target) is not int
                or not previous < at <= end or bool(target) == bool(size)):
            raise ValueError("Use increasing, isolated entries and exits with one day reserved")
        if target:
            start = at
        else:
            trades.append((start, at, size))
        previous, size = at, target
    if size:
        raise ValueError("A trade has no exit")
    return trades


def compare(prices, original, filtered, profile, samples):
    """Compare kept and excluded round trips, then reschedule the kept orders.

    Positive differences favor filtering. A negative savings figure means
    skipped trades were profitable. Numbers are paired by timing draw, with
    per-draw P&L identity verified before taking any medians.
    """
    if not samples or len(prices) < 3*HOURS+1 or (len(prices)-1) % HOURS:
        raise ValueError("Need complete dates and timing draws")
    end = len(prices)-1-HOURS
    all_trades = _trades(original, end)
    keep = set(_trades(filtered, end))
    if not keep.issubset(all_trades):
        raise ValueError("Filtering may only remove entire trades at unchanged size and times")
    count = len(all_trades) - len(keep)
    if not count:
        return None
    market = Market()
    dollars = market.initial/100
    rows = []
    for u in samples:
        if len(u) != len(prices):
            raise ValueError("Each timing draw must match the price horizon")
        combined, _, _ = schedule(original, profile, u)
        separate, _, _ = schedule(filtered, profile, u)
        times = list(combined)
        same, avoided = {}, []
        for index, trade in enumerate(all_trades):
            entry, exit_ = times[2*index:2*index+2]
            size = trade[2]
            if trade in keep:
                same.update({entry:size, exit_:0})
            else:
                spread = abs(size)*(prices[entry]+prices[exit_])*market.cost_bp/10000
                avoided.append(market.tonnes * (spread - size*(prices[exit_]-prices[entry])))
        base = observed(prices, combined)
        matched = observed(prices, same)
        actual = matched if separate == same else observed(prices, separate)
        saved = sum(avoided)
        queue = dollars*(actual.net_pct-matched.net_pct)
        change = dollars*(actual.net_pct-base.net_pct)
        if (base.closes != len(all_trades) or actual.closes != matched.closes
                or actual.closes != len(keep) or abs(change-saved-queue) > 1e-5):
            raise ArithmeticError("Filtered and complete trade ledgers disagree")
        delta = actual.sr-base.sr if actual.sr is not None and base.sr is not None else None
        points = [a-b for a,b in zip(actual.scenarios(),base.scenarios())]
        rows.append((saved, saved-max(0,max(avoided)), queue, change, delta, points))
    savings, ex_best, timing, total, sharpe, values = zip(*rows)
    return dict(original=len(all_trades), kept=len(keep), skipped=count, draws=len(rows),
                below_eight=len(keep)<8, net_avoided=median(savings),
                without_best_save=median(ex_best), retiming=median(timing), net_change=median(total),
                delta_sr=None if None in sharpe else median(sharpe),
                wins=None if None in sharpe else sum(d>0 for d in sharpe),
                fields=FIELDS, delta_points=[median(group) for group in zip(*values)])
