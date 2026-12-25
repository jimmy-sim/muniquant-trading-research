"""Offline cash attribution for completed, initially flat trading windows."""
from dataclasses import dataclass
from math import fsum, isclose, isfinite
from random import Random

from .history import HOURS


def spread_test(gross, spread):
    """Shrink a positive gross gain at fixed trades, size and dollar spread.

    The break-even percentage is undefined when the gain is already below
    costs or nonpositive. Exclude any improvement from the eventual fills.
    """
    if not isfinite(gross) or not isfinite(spread) or spread < 0:
        raise ValueError("Need finite profit and nonnegative trading costs")
    return dict(gross=gross, spread=spread,
                erosion_pct=100 * (gross - spread) / gross if gross > 0 and gross >= spread else None,
                half_net=gross / 2 - spread if gross > 0 else None)


def grouped_cash(run, initial, group_days=5):
    """Dollar changes in consecutive groups of complete dates, including idle days."""
    if type(group_days) is not int or group_days <= 0 or not isfinite(initial) or initial <= 0:
        raise ValueError("Expected a positive whole group length and positive capital")
    width = HOURS * group_days
    # observed() omits the opening interval. Restore it to align group boundaries.
    returns = (0., *run.returns)
    if len(returns) % width or len(returns) < 2 * width:
        return None
    equity = initial
    groups = []
    for i in range(0, len(returns), width):
        start = equity
        for r in returns[i:i+width]:
            equity += equity * r
        groups.append(equity - start)
    if not isclose(fsum(groups), initial * run.net_pct / 100, abs_tol=1e-5):
        raise ArithmeticError("Grouped changes do not reconcile with the replay")
    return groups


def loss_stress(run, initial, *, seed, group_days=5, draws=1001):
    """Resample marked P&L at decision quotes without splicing or trading prices."""
    if type(draws) is not int or draws <= 0:
        raise ValueError("Expected a positive whole draw count")
    groups = grouped_cash(run, initial, group_days)
    if groups is None:
        return None
    rng = Random(seed)
    samples = sorted(fsum(rng.choices(groups, k=len(groups))) for _ in range(draws))
    return dict(groups=len(groups), draws=draws, losses=sum(x < -1e-6 for x in samples),
                p10=samples[(draws-1)//10], p90=samples[9*(draws-1)//10])


@dataclass(frozen=True)
class Order:
    step: int
    target: int  # position after this fill
    mid: float   # decision mark
    quote: float  # decision ask on a buy, bid on a sale
    fill: float


@dataclass(frozen=True)
class Ledger:
    closes: int
    turnover: float  # half the sum of absolute changes valued at decision marks
    gross: float
    spread: float
    execution: float  # positive when filled better than the quoted side

    @property
    def net(self):
        return self.gross - self.spread + self.execution


def summarize(orders, tonnes=25):
    """Expect one weighted fill price per change and increasing decision steps."""
    if type(tonnes) is not int or tonnes <= 0:
        raise ValueError("Need a positive whole lot size")
    last = -1
    lots = closes = 0
    turnover, gross, spread, execution = [], [], [], []
    for o in orders:
        if (type(o.step) is not int or o.step <= last or type(o.target) is not int
                or o.target == lots or any(type(p) not in (int, float) or not isfinite(p) or p <= 0
                                           for p in (o.mid, o.quote, o.fill))):
            raise ValueError("Expected ordered changes in whole lots at positive prices")
        quantity = (o.target - lots) * tonnes
        cost = quantity * (o.quote - o.mid)
        if cost < 0:
            raise ValueError("Decision quote on the wrong side of the mark")
        if lots and lots * o.target <= 0:
            closes += 1
        turnover.append(abs(quantity) * o.mid / 2)
        gross.append(-quantity * o.mid)
        spread.append(cost)
        execution.append(quantity * (o.quote - o.fill))
        last, lots = o.step, o.target
    if lots:
        raise ValueError("Open position at the end of the window")
    return Ledger(closes, fsum(turnover), fsum(gross), fsum(spread), fsum(execution))


def compare(previous, current):
    """Explain the dollar gap from the average of equal-length reference windows.

    First change the trade count, then turnover per close, then each rate
    per dollar traded. The terms sum to current net. The order matters,
    so this is descriptive accounting rather than causal inference.
    """
    previous = tuple(previous)
    count = sum(w.closes for w in previous)
    volume = fsum(w.turnover for w in previous)
    if not count or not volume:
        raise ValueError("Reference windows need some completed trades")
    net = fsum(w.net for w in previous)
    base = net / len(previous)
    after_count = current.closes * net / count
    scale = current.turnover / volume
    return dict(baseline=base,
                count=after_count - base,
                size_and_price=scale * net - after_count,
                gross_move=current.gross - scale * fsum(w.gross for w in previous),
                spread=scale * fsum(w.spread for w in previous) - current.spread,
                execution=current.execution - scale * fsum(w.execution for w in previous))
