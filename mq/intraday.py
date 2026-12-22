"""A fixed intraday event study, separate from the daily model selection.

One-lot orders change only at their first eligible bar or after three bars
without another qualifying event. Holdout data are supplied only on reveal.
"""
from .backtest import Market, Infeasible, book_orders, marks
from .history import HOURS

TOPICS = ("ENERGY_COSTS", "GEOPOLITICS", "SUPPLY_DISRUPTION")
FILTERS = (0, 3 * HOURS, 4 * HOURS)
HOLD = 3


def targets(days, start, horizon, side, lookback):
    """Return changes on a local clock. The initial tick can never earn hour 1."""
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

    orders = {}
    until = None
    for slot in sorted(events):
        if until is None or slot > until:
            if until is not None:
                orders[until] = 0
            orders[slot] = side
        until = slot + HOLD
    if until is not None:
        orders[until] = 0
    return orders, len(events)


def evaluate(days, start, horizon, side, lookback):
    orders, hits = targets(days, start, horizon, side, lookback)
    p = marks(days[start:start+horizon])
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
                triggers=hits, dates=len(entry_dates), points=base.scenarios())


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
             "Six additional checks, separate from daily selection. One lot for three hours "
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
    return lines
