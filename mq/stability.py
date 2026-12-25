"""Chronological directional evidence at fixed size. Offline diagnostics only.

Each date is one observation, even when many signals or fills occur. Charge
the exit to the final exposed interval and the entry to the next one. A
reversal therefore pays both sides, including on an overnight boundary.
"""
from math import fsum, isfinite
from random import Random

from . import fills
from .attribution import loss_stress, spread_test
from .backtest import Infeasible, Market
from .history import HOURS

GROUP = 5
MIN_DATES = 10
MIN_GROUPS = 5
DRAWS = 501
SEED = 8623


def _part(dates):
    """Keep only grouped sums needed to compare windows. Flat dates stay on the clock."""
    groups = []
    for i in range(0, len(dates), GROUP):
        block = [d for d in dates[i:i+GROUP] if d is not None]
        groups.append([len(block), fsum(x[0] for x in block)])
    active = [d for d in dates if d is not None]
    n = len(active)
    def mean(j):
        return fsum(x[j] for x in active) / n if n else None

    return dict(days=len(dates), active=n, occupied=sum(count > 0 for count, _ in groups),
                gross_bp=mean(0), cost_bp=mean(1), net_bp=mean(2), lag_net_bp=mean(3),
                groups=groups)


def window(prices, plan, start, *, simulated_pct=None, market=Market()):
    """Measure a single predeclared rule with local, executable target-change indices.

    Pass start as the zero-based date index in the original history. prices
    begins at the opening mark. Index 1 is the first executable tick. The
    one-bar comparison shifts both ends of each interval while retaining
    its original date and denominator, so delayed exits cannot add samples.
    """
    n = len(prices) - 1
    if (type(start) is not int or start < 0 or n % HOURS or n < 3 * HOURS
            or any(not isfinite(p) or p <= 0 for p in prices)):
        raise ValueError("Expected a valid start and complete positive marks")
    if simulated_pct is not None and not isfinite(simulated_pct):
        raise ValueError("Expected finite simulated return")
    unit, _ = fills.split_size(plan)
    if plan and max(plan) > n - HOURS:
        raise ValueError("Reserve the last day")
    # Score timing at the original size. Score direction at a common one-lot cap.
    reason = stress = None
    try:
        run = fills.observed(prices, plan, market)
        immediate = run.net_pct
        if run.closes:
            stress = spread_test(immediate * market.initial / 100 + run.costs, run.costs)
    except Infeasible as err:
        # A leg of a feasible net position may breach limits by itself.
        # Keep directional evidence, but never treat that P&L as executable.
        immediate, reason = None, str(err)
    days = n // HOURS
    dates = [None] * days
    position = 0
    for t in range(1, n):
        prior = position
        position = unit.get(t, position)
        if not position:
            continue
        day = t // HOURS
        if dates[day] is None:
            dates[day] = [0., 0., 0., 0.]
        enter = position != prior
        exit_now = t+1 in unit
        base = prices[day * HOURS]
        a, b, c = prices[t:t+3]
        gross = position * (b-a) * 10000 / base
        spread = market.cost_bp * (a*enter + b*exit_now) / base
        delayed = (position * (c-b) * 10000 - market.cost_bp*(b*enter + c*exit_now)) / base
        row = dates[day]
        row[0] += gross
        row[1] += spread
        row[2] += gross - spread
        row[3] += delayed
    mid = days // 2
    part = _part(dates)
    risk = None
    if stress is not None and _enough(part):
        risk = loss_stress(run, market.initial, seed=SEED, group_days=GROUP)
    return dict(start=start, **part, first=_part(dates[:mid]), last=_part(dates[mid:]),
                immediate_pct=immediate, infeasible=reason, simulated_pct=simulated_pct,
                spread_test=stress, loss_stress=risk)


def _enough(part):
    return part["active"] >= MIN_DATES and part["occupied"] >= MIN_GROUPS


def _pool(parts):
    count = sum(p["active"] for p in parts)
    def weighted(key):
        return fsum(p["active"] * p[key] for p in parts if p["active"]) / count if count else None
    return dict(active=count, days=sum(p["days"] for p in parts),
                occupied=sum(p["occupied"] for p in parts), gross_bp=weighted("gross_bp"),
                net_bp=weighted("net_bp"), lag_net_bp=weighted("lag_net_bp"))


def _uncertainty(earlier, recent):
    """Independent non-overlapping five-date groups, stratified by window.

    Resample within each window with replacement. Reweight by sampled active
    date counts. This is a sensitivity range conditional on the chosen rule.
    """
    rng = Random(SEED)
    def draw(parts):
        n, total = 0, 0.
        for part in parts:
            groups = part["groups"]
            for count, value in rng.choices(groups, k=len(groups)):
                n += count
                total += value
        return total/n if n else None

    values = []
    for _ in range(DRAWS):
        a, b = draw(earlier), draw([recent])
        if a is not None and b is not None:
            values.append(b-a)
    values.sort()
    if len(values) < DRAWS * .95:
        return None
    return [values[(len(values)-1)//10], values[9*(len(values)-1)//10]]


def _compare(earlier, latest, *, interval):
    ref = _pool(earlier)
    result = dict(reference=ref, change_bp=None, range_bp=None, flags=[])
    flags = result["flags"]
    if not latest["active"]:
        flags.append("no activity")
        return result
    if (ref["active"] >= MIN_DATES and
            latest["active"] * ref["days"] * 2 <= ref["active"] * latest["days"]):
        flags.append("activity halved")
    if not (_enough(ref) and _enough(latest)):
        flags.append("thin sample")
        return result
    old, new = ref["gross_bp"], latest["gross_bp"]
    result["change_bp"] = new-old
    if interval:
        result["range_bp"] = _uncertainty(earlier, latest)
    if old > 0 and new <= 0:
        flags.append("direction lost")
    elif old > 0 and new <= old/2:
        flags.append("gross edge halved")
    if ref["net_bp"] > 0 and latest["net_bp"] <= 0:
        flags.append("net edge lost")
    if ref["lag_net_bp"] > 0 and latest["lag_net_bp"] <= 0:
        flags.append("one-bar edge lost")
    return result


def review(windows):
    """The newest window is judged against earlier windows only. No re-ranking."""
    if len(windows) < 2 or any(a["days"] != b["days"] or a["start"] + a["days"] != b["start"]
                              for a, b in zip(windows, windows[1:])):
        raise ValueError("Use two or more consecutive, equal, disjoint windows")
    last = windows[-1]
    comparison = _compare(windows[:-1], last, interval=True)
    tail = _compare([last["first"]], last["last"], interval=False)
    flags = comparison["flags"].copy()
    if "net edge lost" in tail["flags"] or "direction lost" in tail["flags"]:
        flags.append("weak second half")
    if last["active"] and last["net_bp"] <= 0 and "net edge lost" not in flags:
        flags.append("no net edge")
    simulated = last["simulated_pct"]
    if last["immediate_pct"] is None:
        flags.append("infeasible at decision quotes")
    elif simulated is not None and simulated > 0 and last["immediate_pct"] < .5 * simulated:
        flags.append("timing dependent")
    return dict(comparison=comparison, tail=tail, flags=flags)


def warnings(evidence, key):
    """Surface weak legs even when the combined direction remains profitable."""
    if key not in evidence:
        return ""
    own = evidence[key]
    messages = list(own["review"]["flags"])
    for component in own.get("components", []):
        if component not in evidence:
            messages.append(f"{component} (unavailable)")
            continue
        flags = evidence[component]["review"]["flags"]
        if flags:
            messages.append(f"{component} ({', '.join(flags)})")
    return ", ".join(messages)


def evidence_table(evidence, order, **kwargs):
    labels = list(dict.fromkeys([*order, *sorted(evidence)]))
    rows = [(k, evidence[k]["windows"], evidence[k]["review"]) for k in labels if k in evidence]
    return ["", *report(rows, **kwargs)] if rows else []


def report(rows, *, title="Signal deterioration"):
    """Rows are (display label, chronological window list, saved review)."""
    if not rows:
        return []
    def fmt(num):
        return "—" if num is None else f"{num:.1f}"

    def margin(window):
        test = window.get("spread_test")
        if test is None:
            return "—"
        if test["gross"] == test["spread"] == 0:
            return "flat"
        pct = test["erosion_pct"]
        return f"{pct:.1f}%" if pct is not None else "loss"

    def losses(window):
        r = window.get("loss_stress")
        return f"{r['losses']/r['draws']:.1%}" if r else "—"

    lines = [f"### {title}", "",
             "Read left to right. Each exposed date counts once at one lot. "
             "Moves are signed basis points per active date. Net includes spread. "
             "The one-bar stress shifts entries and exits together. The comparison pools prior dates.",
             "At planned size, break-even shows how much gross profit could fall before spread wipes "
             "it out at decision quotes. Loss means costs already exceed the move. A dash means unavailable.",
             "", "| Rule | Active dates | Gross bp | Break-even | Loss draws | Latest net / +1 bar | Gross change p10 to p90 | Review |",
             "|---|---|---|---|---|---:|---:|---|"]
    for name, blocks, test in rows:
        last = blocks[-1]
        span = test["comparison"]["range_bp"]
        limits = " to ".join(map(fmt, span)) if span else "—"
        counts = " / ".join(str(p["active"]) for p in blocks)
        gross = " / ".join(fmt(p["gross_bp"]) for p in blocks)
        margins = " / ".join(map(margin, blocks))
        loss_rates = " / ".join(map(losses, blocks))
        status = ", ".join(test["flags"]) or "no warning"
        lines.append(f"| {name} | {counts} | {gross} | {margins} | {loss_rates} | {fmt(last['net_bp'])} / "
                     f"{fmt(last['lag_net_bp'])} | {limits} | {status} |")
    lines += ["", "Loss draws show how often resampling five-day groups of net P&L at planned size "
              "and decision quotes produces a loss. This measures sensitivity to the path. "
              "A range containing zero leaves the decline uncertain. "
              "Timing dependent means more than half the simulated net gain came from "
              "better fills than at the decision quotes, evaluated at the original size. "
              "Review the simpler rule or frozen fallback on a warning. The ranking stays fixed."]
    return lines
