"""Tiny single-instrument rehearsal, with explicit assumptions, no platform code."""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from decimal import Decimal

from .scoring import Number, number


@dataclass(frozen=True)
class Bar:
    hour: int  # synthetic index, starting at zero
    close: Number
    news: int  # invented direction observed at this close


@dataclass(frozen=True)
class Config:
    delay: int = 1        # whole hourly bars from decision to execution
    cost_bps: Number = 100   # per side, deliberately large for the hand example
    exposure: Number = .20
    lot_size: int = 1     # asset units per lot
    max_lots: int = 10
    start_equity: Number = 1000


@dataclass(frozen=True)
class Step:
    bar: Bar
    target: int          # decision made now, after any earlier fill
    source: int | None   # hour of the instruction due now
    pnl: Decimal         # previous position x price change
    fill_lots: int       # signed change, zero if no fill
    cost: Decimal
    lots: int            # signed position after fill
    equity: Decimal
    completed: int       # cumulative closed positions held at least one bar


def news_pulse(bar: Bar) -> int:
    """Follow this hour's sign. A neutral observation requests flat."""
    return bar.news


def replay(bars: Iterable[Bar], config: Config = Config(),
           decide: Callable[[Bar], int] = news_pulse) -> list[Step]:
    """Mark old lots, execute a delayed instruction, then observe and decide.

    No scaling in, partial fills, direct reversals, or automatic terminal close.
    Decisions beyond the end of the tape never execute. All rules here are local.
    """
    c = config
    if any(type(x) is not int or x < 1 for x in (c.delay, c.lot_size, c.max_lots)):
        raise ValueError("Delay, lot size and lot cap must be positive integers")
    equity, exposure, rate = number(c.start_equity), number(c.exposure), number(c.cost_bps)
    if equity <= 0 or not 0 <= exposure <= 1 or rate < 0:
        raise ValueError("Check equity, exposure and transaction costs")
    rows = []
    lots = completed = 0
    opened = None
    previous = None
    for h, bar in enumerate(bars):
        price = number(bar.close)
        if bar.hour != h or price <= 0:
            raise ValueError("Need consecutive hours from 0 and positive prices")
        pnl = Decimal(0) if not lots else lots * c.lot_size * (price - previous)
        equity += pnl
        if equity <= 0:
            raise ValueError("Stop. Insolvency rules are unknown.")
        source = h - c.delay if h >= c.delay else None
        fill = 0
        if source is not None:
            due = rows[source].target
            if lots and due == 0:
                fill = -lots
                if opened is not None and h - opened >= 1:
                    completed += 1
                opened = None
            elif lots and lots * due < 0:
                raise ValueError("Request flat before reversing. Counting flips is unverified.")
            elif not lots and due:
                affordable = int(equity * exposure // (price * c.lot_size))
                fill = due * min(affordable, c.max_lots)
                if fill:
                    opened = h
        cost = abs(fill) * c.lot_size * price * rate / 10000
        lots += fill
        equity -= cost
        if equity <= 0:
            raise ValueError("Stop. Insolvency rules are unknown.")
        target = decide(bar)  # never pass the future tape to the strategy
        if type(target) is not int or target not in (-1, 0, 1):
            raise ValueError("Expected short, flat or long")
        rows.append(Step(bar, target, source, pnl, fill, cost, lots, equity, completed))
        previous = price
    return rows


def fixture() -> list[Bar]:
    """Original five-mark tape. The first big jump precedes our entry."""
    return [Bar(0, 100, 1), Bar(1, 110, 0), Bar(2, 112, 0),
            Bar(3, 109, 0), Bar(4, 109, 0)]
