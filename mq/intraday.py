"""A fixed intraday event study, separate from the daily model selection.

Compare exits two and three bars after the latest qualifying observation.
Holdout data are supplied only on reveal.
"""
from .backtest import Market, Infeasible, book_orders, marks
from .history import HOURS

TOPICS = ("ENERGY_COSTS", "GEOPOLITICS", "SUPPLY_DISRUPTION")
FILTERS = (0, 3 * HOURS, 4 * HOURS)
HOLD = 3


def eligible_slots(days, start, horizon, side, lookback):
    """Use the same opportunity set even when testing a shorter position."""
    if (horizon < 3 or start < 0 or start + horizon > len(days)
            or side not in (-1, 1) or lookback not in FILTERS):
        raise ValueError("Check dates, side and hourly lookback")
    warm = min(start, max(FILTERS) // HOURS)
    prices = marks(days[start-warm:start+horizon])
    exit_at = HOURS * (horizon - 1)
    events = set()
    # Day one is flat. Never initiate from a snapshot or an opening batch.
    for day in range(1, horizon - 1):
        for item in days[start + day].events:
            if (item.window != "intraday" or not 1 <= item.slot < HOURS
                    or item.category not in TOPICS or item.sentiment != side):
                continue
            t = day * HOURS + item.slot
            if t + HOLD > exit_at:
                continue
            # The close immediately preceding eligibility equals the entry open.
            i = warm * HOURS + t
            if lookback:
                if i < lookback or side * (prices[i] - prices[i-lookback]) >= 0:
                    continue
            events.add(t)

    return tuple(sorted(events))


def schedule(events, side, hold):
    """A trigger at the old expiry renews the position without another fill."""
    if type(hold) is not int or hold not in (2, HOLD) or type(side) is not int or side not in (-1, 1):
        raise ValueError("Use a two or three bar hold and a one-lot direction")
    orders = {}
    until = None
    for slot in sorted(set(events)):
        if type(slot) is not int or slot < 1:
            raise ValueError("Expected positive integer execution indices")
        if until is None or slot > until:
            if until is not None:
                orders[until] = 0
            orders[slot] = side
        until = slot + hold
    if until is not None:
        orders[until] = 0
    return orders


def targets(days, start, horizon, side, lookback):
    events = eligible_slots(days, start, horizon, side, lookback)
    return schedule(events, side, HOLD), len(events)


def _score(p, events, side, hold):
    orders = schedule(events, side, hold)
    if orders and max(orders) + 3 > len(p) - 1:
        raise ValueError("Insufficient marks for three-bar execution stress")
    entry_dates = {t // HOURS for t, lot in orders.items() if lot}
    try:
        base = book_orders(p, orders)
        lag = [book_orders(p, {k+i: v for k, v in orders.items()}).sr for i in (1, 2, 3)]
        twice = book_orders(p, orders, Market(cost_bp=5)).sr
    except Infeasible as err:
        return dict(rejected=str(err))
    return dict(sr=base.sr, lag_sr=lag, double_cost_sr=twice, net_pct=base.net_pct,
                costs=base.costs, ex_best_pct=base.ex_best_pct, drawdown_pct=base.drawdown_pct,
                closes=base.closes, wins=base.wins, orders=base.orders,
                triggers=len(events), dates=len(entry_dates), points=base.scenarios())


def exit_comparison(prices, events, side):
    """Same observable triggers. Each duration independently groups renewals.

    The full price vector includes the opening mark at index zero. A trigger
    at k can first earn the move from prices[k] to prices[k+1]. A delay
    shifts both orders without moving the signal or using a future mark.
    """
    slots = tuple(sorted(set(events)))
    base = _score(prices, slots, side, HOLD)
    shorter = _score(prices, slots, side, 2)
    preference = []
    if 'rejected' not in base and 'rejected' not in shorter:
        for main, alt in zip([base['sr'], *base['lag_sr']], [shorter['sr'], *shorter['lag_sr']]):
            if main is None or alt is None or main == alt:
                preference.append(None)
            else:
                preference.append(HOLD if main > alt else 2)
    return dict(base, shorter=shorter, preferred_hold=preference,
                timing_flip=len({x for x in preference if x is not None}) > 1)


def evaluate(days, start, horizon, side, lookback):
    events = eligible_slots(days, start, horizon, side, lookback)
    return exit_comparison(marks(days[start:start+horizon]), events, side)


def compare(days, starts, horizon):
    """Predeclare both signs and the same two horizons. Never rank using the final block."""
    out = {}
    for side, sign in ((-1, "negative"), (1, "positive")):
        for length in FILTERS:
            condition = ("rise" if side == -1 else "fall") + str(length) if length else "all"
            out[sign + "/" + condition] = [
                evaluate(days, start, horizon, side, length) for start in starts
            ]
    return out


def table(results):
    def fmt(x):
        return "—" if x is None else f"{x:.2f}"

    lines = ["", "## Fixed intraday comparisons", "",
             "Six signal rules with two holding periods each, separate from daily selection. One lot for three hours "
             "after eligible energy, supply or geopolitical news. Short negative items after a rise "
             "or long positive items after a fall. All skips the price filter. A new trigger renews "
             "the exit without adding size. Windows are chronological. Flat days count.", "",
             "Sharpe uses decision quotes after costs. The delay columns shift every order by the "
             "same number of bars. Estimate unscheduled execution separately before trading.", "",
             "| Rule | Window | Net % | SR | SR at +1 / +2 / +3 | SR at 2× cost | Entry dates | "
             "Closes / orders | Spread $ | Net % ex best |",
             "|---|---:|---:|---:|---|---:|---:|---|---:|---:|"]
    for name in sorted(results):
        for j, row in enumerate(results[name], 1):
            if "rejected" in row:
                lines.append(f"| {name} | {j} | Infeasible | — | — | — | — | — | — | — |")
                continue
            lag = " / ".join(map(fmt, row["lag_sr"]))
            lines.append(f"| {name} | {j} | {row['net_pct']:+.3f} | {fmt(row['sr'])} | "
                         f"{lag} | {fmt(row['double_cost_sr'])} | {row['dates']} | "
                         f"{row['closes']} / {row['orders']} | {row['costs']:.0f} | "
                         f"{row['ex_best_pct']:+.3f} |")
    if any("shorter" in r for group in results.values() for r in group):
        lines += ["", "### Exit timing sensitivity", "",
                  "Both holds see the same eligible events. Renewals can change the number of closes. "
                  "The last column flags any change in which hold has higher net Sharpe. "
                  "These comparisons do not change the daily shortlist.", "",
                  "| Signal | Window | Two-bar SR at +0 / +1 / +2 / +3 | Closes | Spread $ | "
                  "Higher SR hold at +0 / +1 / +2 / +3 | Changes? |",
                  "|---|---:|---|---:|---:|---|---|"]
        for name in sorted(results):
            for j, r in enumerate(results[name], 1):
                alt = r.get("shorter")
                if not alt or "rejected" in alt or "rejected" in r:
                    lines.append(f"| {name} | {j} | Unavailable | — | — | — | — |")
                    continue
                scores = " / ".join(map(fmt, [alt['sr'], *alt['lag_sr']]))
                choice = " / ".join(str(k) if k else "—" for k in r['preferred_hold'])
                flag = "Yes" if r['timing_flip'] else ("No" if any(r['preferred_hold']) else "—")
                lines.append(f"| {name} | {j} | {scores} | {alt['closes']} | "
                             f"{alt['costs']:.0f} | {choice} | {flag} |")
    return lines
