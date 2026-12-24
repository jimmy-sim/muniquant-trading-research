"""Offline replay under fresh account checks. All times in milliseconds.

A sample pairs the delay to a matching fill quote with elapsed time through
the confirmation read. Delays are estimates from a past simulation. Never
use these samples to authorize an order or change the execution module.
"""
import random
from dataclasses import dataclass, replace
from statistics import median

from .backtest import Infeasible, Market, book_orders, hourly_sharpe, timing_summary
from .history import HOURS

TICK_MS = 500
IDLE_MS = 30_000


@dataclass(frozen=True)
class Fresh:
    reusable: tuple[tuple[int, int], ...]
    long_idle: tuple[tuple[int, int], ...]
    ambiguous: int = 0

    def __post_init__(self):
        for sample in (self.reusable, self.long_idle):
            if not sample:
                raise ValueError("Both idle buckets need samples")
            for lag, elapsed in sample:
                if (type(lag) is not int or not 0 <= lag <= 3 or
                        type(elapsed) is not int or elapsed <= 0):
                    raise ValueError("Expected pairs of 0–3 bars and positive integer milliseconds")
        if type(self.ambiguous) is not int or self.ambiguous < 0:
            raise ValueError("Invalid count of excluded orders")


def draws(horizon, n, seed):
    """Common randomness per decision slot, including slots one rule skips."""
    if not (horizon >= 3 and n > 0 and n % 2):
        raise ValueError("Use at least three dates and a positive odd draw count")
    rng = random.Random(seed)
    return [tuple(rng.random() for _ in range(horizon * HOURS + 1)) for _ in range(n)]


def changes(plan, horizon):
    """Convert an unfilled target plan into a chronological decision map."""
    previous = -1
    position = 0
    result = {}
    end = (horizon - 1) * HOURS
    for t, target in plan:
        if (type(t) is not int or type(target) is not int or not previous < t <= end
                or (target and t == end)):
            raise ValueError("Invalid time, lots or last-day reserve")
        previous = t
        if target == position:
            continue
        # No live order before tick one, even for a known opening target.
        when = max(t, 1)
        if when in result:
            raise Infeasible("Two changes require the first tick")
        result[when] = position = target
    if position:
        raise ValueError("Missing flat exit")
    return result


def combine(first, second):
    """Net simultaneous lot targets before computing actual orders and fees."""
    a = b = old = 0
    result = {}
    for t in sorted(first.keys() | second.keys()):
        a, b = first.get(t, a), second.get(t, b)
        if a + b != old:
            result[t] = old = a + b
    return result


def schedule(plan, profile, uniforms, *, idle_ms=IDLE_MS):
    """Conservative serial processing. A blocked decision waits for verification.

    The sampled lag is in quote indices, not a wall-clock time. Round additional
    waiting to the nearest tick and never model a second fill on the same tick.
    Reject paths that would consume the last mark or overrun the entry buffer.
    """
    result = {}
    ready = None
    last = cold = waited = 0
    for slot, target in plan.items():
        due = slot * TICK_MS
        idle = ready is None or due - ready >= idle_ms
        bucket = profile.long_idle if idle else profile.reusable
        cold += int(idle)
        lag, elapsed = bucket[int(uniforms[slot] * len(bucket))]
        wait = max(0, (ready or 0) - due)
        waited += int(wait > 0)
        if target and wait > 2000:
            raise Infeasible("Modeled entry backlog exceeds two seconds")
        fill = max(last + 1, slot + lag + (wait + TICK_MS // 2) // TICK_MS)
        if fill >= len(uniforms) - 1:
            raise Infeasible("No mark after final fill")
        ready = max(due + wait + elapsed, fill * TICK_MS)
        result[fill] = target
        last = fill
    return result, cold, waited


def observed(prices, orders, market=Market()):
    """Working convention matching previous displays. Keep all internal flat hours."""
    if orders and max(orders) >= len(prices) - 1:
        raise Infeasible("Exit spread would be absent from observed path")
    run = book_orders(prices, orders, market, before_fill=True)
    returns = run.returns[1:]
    return replace(run, returns=returns, sr=hourly_sharpe(returns))


def fixed(prices, plan, lag, cost=2.5):
    return observed(prices, {k + lag: v for k, v in plan.items()}, Market(cost_bp=cost))


def split_size(plan):
    """Project each *total position* onto [-1, 1]. Keep excess as a separate position.

    Both pieces are monotone functions of the target. For a given order
    each nonzero piece trades in its original direction, so their cash
    flows and spread add exactly when evaluated at the same quotes.
    """
    base, extra = {}, {}
    old = excess = 0
    previous = 0
    for t, q in plan.items():
        if type(t) is not int or t <= previous or type(q) is not int:
            raise ValueError("Need increasing quote indices and whole targets")
        unit = min(1, max(-1, q))
        if unit != old:
            base[t] = old = unit
        if q - unit != excess:
            extra[t] = excess = q - unit
        previous = t
    if old or excess:
        raise ValueError("Expected a flat exit")
    return base, extra


def sizing_check(prices, plan, profile, samples, runs=None):
    """Paired spread and timing check. Diagnostics only, never modifies targets.

    First compare at the very same fills. Then replay one lot with the same
    random numbers but its own order queue. Removing a resize can turn a
    warm connection into a cold one. Episodes count continuous positions
    above one lot, closed on a reduction to one or less or on a reversal.
    """
    base, extra = split_size(plan)
    if not extra:
        return None
    if not samples or (runs is not None and len(samples) != len(runs)):
        raise ValueError("Need one full result per draw")
    full, capped, changed = [], [], []
    initial = Market().initial
    for i, u in enumerate(samples):
        timed, _, _ = schedule(plan, profile, u)
        unit, excess = split_size(timed)
        original = observed(prices, timed) if runs is None else runs[i]
        same = observed(prices, unit)
        added = observed(prices, excess)
        if (original.closes != same.closes or
                abs(original.net_pct - same.net_pct - added.net_pct) > 1e-8 or
                abs(original.costs - same.costs - added.costs) > 1e-5):
            raise ArithmeticError("Sizing ledger mismatch")
        own, _, _ = schedule(base, profile, u)
        capped.append(same if own == unit else observed(prices, own))
        full.append(original)
        changed.append(added)
    deltas = sorted(a.sr - b.sr for a, b in zip(full, capped)
                    if a.sr is not None and b.sr is not None)
    defined = len(deltas) == len(full)
    ex_best = median(a.ex_best_pct for a in changed) * initial / 100
    delta = median(deltas) if defined else None
    return dict(episodes=changed[0].closes, cap_sr=timing_summary(capped)["sr"],
                cap_orders=capped[0].orders, closes=capped[0].closes,
                extra_net=median(a.net_pct for a in changed) * initial / 100,
                extra_cost=median(a.costs for a in changed), ex_best=ex_best,
                delta_sr=delta, delta_p10=deltas[(len(deltas)-1)//10] if defined else None,
                supported=defined and delta > 0 and ex_best > 1e-5)


def evaluate(prices, plan, profile, samples):
    """Matched timing stress. Never retry or discard a bad timing draw."""
    paths = [schedule(plan, profile, u) for u in samples]
    runs = [observed(prices, orders) for orders, _, _ in paths]
    summary = timing_summary(runs)
    i = summary["sample_index"]
    orders, cold, waits = paths[i]
    # Apply doubled spread to *each* sampled timing, not an immediate-fill path.
    doubled = [observed(prices, pos, Market(cost_bp=5)) for pos, _, _ in paths]
    summary.update(long_idle=cold, waited=waits,
                   all_positive=sum(r.net_pct > 0 for r in runs),
                   worst_drawdown=max(r.drawdown_pct for r in runs),
                   after_sr=book_orders(prices, orders).sr,
                   double_cost_sr=timing_summary(doubled)["sr"],
                   lag_sr=[fixed(prices, plan, lag).sr for lag in range(4)])
    return summary, runs
