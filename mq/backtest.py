"""One market order per decision, signed whole lots and net hourly marks."""

import math
import random
from dataclasses import dataclass
from statistics import median

from .history import HOURS
from .scoring import points

# Illustrative fields only. The first is the guide's example.
FIELDS = ((-2, 3), (-4, 6), (-10, 10))


@dataclass(frozen=True)
class Market:
    initial: float = 1_000_000
    tonnes: int = 25
    cost_bp: float = 2.5
    order_limit: int = 5
    lot_limit: int = 20


@dataclass(frozen=True)
class Timing:
    """Empirical or assumed delays, in bars. Repeated values represent frequency."""
    opening: tuple[int, ...]
    scheduled: tuple[int, ...]

    def __post_init__(self):
        for sample in (self.opening, self.scheduled):
            if not sample or any(type(x) is not int or not 0 <= x <= 3 for x in sample):
                raise ValueError("Supply opening and scheduled delays of 0 to 3 bars")

    def draw(self, days, seed):
        # Shared draws by opportunity, even when one candidate sends no order.
        rng = random.Random(seed)
        return (rng.choice(self.opening), *(rng.choice(self.scheduled)
                                             for _ in range(2 * days - 1)))


class Infeasible(ValueError):
    """An actual order would require a different execution policy."""


@dataclass(frozen=True)
class Run:
    sr: float | None
    net_pct: float
    costs: float
    drawdown_pct: float
    exposure_pct: float
    orders: int
    closes: int
    wins: int
    long_count: int
    long_net: float
    short_net: float
    ex_best_pct: float
    peak_lots: int
    active_bars: int
    returns: tuple[float, ...]

    def scenarios(self):
        if self.sr is None and self.closes:
            raise Infeasible("Undefined Sharpe with positive closes")
        return [float(points(self.sr, self.closes, lo, hi)) for lo, hi in FIELDS]


def marks(days):
    return (days[0].prices[0], *(x for d in days for x in d.prices[1:]))


def run(prices, plan, delays=0, market=Market()):
    """Plan items are (first eligible return index, target). One slot at open
    and optionally another at noon per date. A fill at index t earns return t
    onward and incurs its cost on the mark ending return t-1.
    """
    n = len(prices) - 1
    if n < 2 * HOURS or n % HOURS:
        raise ValueError("Need full days including a final exit day")
    if isinstance(delays, int):
        if not 0 <= delays <= 3:
            raise ValueError("Delay outside tested range")
        delays = (delays,) * (2 * n // HOURS)
    if len(delays) != 2 * n // HOURS or any(type(d) is not int or not 0 <= d <= 3 for d in delays):
        raise ValueError("Wrong number or range of delays")
    targets = {}
    prev = -1
    want = 0
    for slot, target in plan:
        day, offset = divmod(slot, HOURS)
        if (type(target) is not int or type(slot) is not int or slot <= prev or
                offset not in (0, 4) or slot > n - HOURS or (slot == n - HOURS and target)):
            raise ValueError("Check decision time, whole lots and final-day reserve")
        prev = slot
        if want == target:
            continue
        # Before the first tick there is no live order. Later opening
        # decisions can trade at the preceding session's closing mark.
        when = max(1, slot) + delays[2 * day + int(bool(offset))]
        if when in targets:
            raise Infeasible("Delayed actions coincide")
        targets[when] = target
        want = target
    if want:
        raise ValueError("Plan must include a flat exit before the last day")

    capital = peak = market.initial
    lot = peak_lots = active = 0
    cost = dd = exposure = running = 0.0
    returns = []
    longs, shorts = [], []
    opened = None
    for t in range(1, n + 1):
        price = prices[t]
        move = 0.0
        if lot:
            active += 1
            move = (price - prices[t - 1]) * lot * market.tonnes
            running += move
        if t in targets:
            new = targets[t]
            delta = abs(new - lot)
            if delta > market.order_limit or abs(new) > market.lot_limit:
                raise Infeasible("Order or lot cap exceeded")
            per_lot = price * market.tonnes * market.cost_bp / 10_000
            fee = per_lot * delta
            cost += fee
            move -= fee
            if (new and (lot * new <= 0 or abs(new) > abs(lot))
                    and abs(new) * (price * market.tonnes + per_lot) > capital + move):
                raise Infeasible("New exposure exceeds equity under conservative ask check")
            if lot and lot * new <= 0:
                if opened is None or t <= opened:
                    raise Infeasible("No full bar held")
                (longs if lot > 0 else shorts).append(running - abs(lot) * per_lot)
                running = 0.0
                fee -= abs(lot) * per_lot
                opened = None
            if new:
                if opened is None:
                    opened = t
                running -= fee
            lot = new
            peak_lots = max(peak_lots, abs(new))
        returns.append(move / capital)
        capital += move
        if capital <= 0:
            raise Infeasible("Nonpositive equity")
        if lot:
            exposure = max(exposure, abs(lot) * price * market.tonnes / capital)
        peak = max(peak, capital)
        dd = max(dd, 1 - capital / peak)
    trades = longs + shorts
    net = capital - market.initial
    if lot or not math.isclose(sum(trades), net, abs_tol=1e-5):
        raise ArithmeticError("Trade ledger differs from hourly P&L")
    # Float implementation for repeated simulations. Tested against the Decimal scorer.
    mean = math.fsum(returns) / n
    sigma = math.sqrt(math.fsum((r - mean) ** 2 for r in returns) / (n - 1))
    sr = max(-10, min(10, mean / sigma * math.sqrt(252 * HOURS))) if sigma else None
    return Run(sr, net * 100 / market.initial, cost, 100 * dd, 100 * exposure,
               len(targets), len(trades), sum(t > 0 for t in trades), len(longs),
               sum(longs), sum(shorts), (net - max(trades, default=0)) * 100 / market.initial,
               peak_lots, active, tuple(returns))


def timing_summary(runs):
    """Report one actual median-SR path and separate timing quantiles."""
    rows = sorted(runs, key=lambda r: r.sr if r.sr is not None else -math.inf)
    middle = rows[len(rows) // 2]
    result = {k: v for k, v in vars(middle).items() if k != "returns"}
    result["sr_p10"] = rows[(len(rows) - 1) // 10].sr
    result["sr_p90"] = rows[9 * (len(rows) - 1) // 10].sr
    result["points"] = [median(x) for x in zip(*(r.scenarios() for r in rows))]
    return result
