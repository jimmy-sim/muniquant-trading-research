"""Offline implementation of the qualifier guide, p. 3. No field data included."""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from statistics import mean, stdev

Number = int | float | Decimal
ANNUALIZER = Decimal(252 * 12).sqrt()


class Unspecified(ValueError):
    """The guide gives no result for this case."""


def number(x: Number) -> Decimal:
    value = Decimal(str(x))
    if not value.is_finite():
        raise ValueError("Expected a finite number")
    return value


def capped(sr: Number) -> Decimal:
    return min(Decimal(10), max(Decimal(-10), number(sr)))


def hourly_returns(equity: Iterable[Number]) -> list[Decimal]:
    """Initial equity followed by *every* hourly mark, net of costs."""
    marks = [number(x) for x in equity]
    if any(x <= 0 for x in marks[:-1]):
        raise Unspecified("Nonpositive equity base. Check the account rules.")
    return [end / start - 1 for start, end in zip(marks, marks[1:])]


def full_path_sharpe(equity: Iterable[Number]) -> Decimal:
    returns = hourly_returns(equity)
    if len(returns) < 2:
        raise Unspecified("Need at least two hourly returns for sample deviation")
    sigma = stdev(returns)  # n - 1, including hours spent flat
    if sigma == 0:
        raise Unspecified("No guide convention for zero variance in hourly returns")
    return capped(mean(returns) / sigma * ANNUALIZER)


def _check_count(trades: int) -> None:
    if type(trades) is not int or trades < 0:
        raise ValueError("Expected a nonnegative integer count of completed trades")


@dataclass(frozen=True)
class Team:
    sr: Number | None
    trades: int
    ranked: bool = True
    active: bool = True
    member: bool = False
    insider: bool = False


def benchmarks(field: Iterable[Team]) -> tuple[Decimal, Decimal]:
    """Supply teams for ONE challenge only. Eligibility is external metadata."""
    eligible = [t for t in field if t.ranked and t.active and not t.member and not t.insider]
    if not eligible:
        raise Unspecified("Empty eligible benchmark field")
    for team in eligible:
        _check_count(team.trades)
    pool = [t for t in eligible if t.trades >= 8] or eligible
    if any(t.sr is None for t in pool):
        raise Unspecified("Missing benchmark Sharpe in the selected field")
    values = [capped(t.sr) for t in pool]
    return min(values), max(values)


def raw_points(sr: Number, low: Number, high: Number) -> Fraction:
    """Use fractions so an exact half-cent stays exact until the last step."""
    s, lo, hi = (Fraction(capped(x)) for x in (sr, low, high))
    if number(low) > number(high):
        raise ValueError("Benchmarks reversed")
    if lo == hi:
        return Fraction(50)
    p = 1 + 99 * (s - lo) / (hi - lo)
    return min(Fraction(100), max(Fraction(1), p))


def points(sr: Number | None, trades: int, low: Number, high: Number) -> Decimal:
    """Scenario only. Round once, half up locally. The guide omits the tie rule."""
    _check_count(trades)
    if trades == 0:
        return Decimal("0.00")  # Explicit even if the path's SR is undefined
    if sr is None:
        raise Unspecified("Need a Sharpe when trades are positive")
    score = raw_points(sr, low, high) * Fraction(min(trades, 8), 8)
    cents, rest = divmod(100 * score.numerator, score.denominator)
    return Decimal(cents + int(2 * rest >= score.denominator)).scaleb(-2)


@dataclass(frozen=True)
class Result:
    points: Number
    net_return: Number  # decimal, e.g. 0.02 means +2%


@dataclass(frozen=True)
class Total:
    points: Decimal
    summed_return: Decimal | None
    uncertainty: str = ""


def best_eleven(results: Sequence[Result | None]) -> Total:
    """Exactly 14 settled slots. None means missed, never pending or practice."""
    if len(results) != 14:
        raise ValueError("Need all 14 slots. Keep pending challenges out of this total.")
    played = [(number(r.points), number(r.net_return)) for r in results if r is not None]
    if any(p < 0 or p > 100 or p != p.quantize(Decimal("0.01")) for p, _ in played):
        raise ValueError("Expected finalized challenge points in [0,100] to cents")
    played.sort(key=lambda r: r[0], reverse=True)
    top = played[:11]
    total = sum((p for p, _ in top), Decimal("0.00"))
    if len(top) < 11:
        return Total(total, None, "More than three misses. Missing returns unspecified.")
    if len(played) > 11 and played[11][0] == top[-1][0]:
        tied = {ret for p, ret in played if p == top[-1][0]}
        if len(tied) > 1:
            return Total(total, None, "Equal points across cutoff. Counted returns ambiguous.")
    return Total(total, sum((r for _, r in top), Decimal(0)))


def main():
    """Compare candidate SR and trade-count pairs in named hypothetical fields."""
    import argparse
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("sharpe", type=str)
    p.add_argument("completed", type=int)
    p.add_argument("--compare", nargs=2, metavar=("SHARPE", "COMPLETED"))
    p.add_argument("--field", nargs=2, action="append", metavar=("LOW", "HIGH"),
                   help="Repeat for additional hypothetical benchmark pairs")
    args = p.parse_args()
    try:
        a = float(args.sharpe), args.completed
        b = (float(args.compare[0]), int(args.compare[1])) if args.compare else None
        print("Illustrations only. Official points depend on the final field.")
        for label, pair in (("A", a), ("B", b)):
            if pair:
                _check_count(pair[1])
                print(f"{label}   capped SR {capped(pair[0])}   completed {pair[1]}   "
                      f"trade factor {min(1, pair[1] / 8):.3f}")
        for x, y in args.field or [(-2, 3), (-1, 3), (-4, 6)]:
            low, high = float(x), float(y)
            first = points(*a, low, high)
            line = f"Field [{low:g}, {high:g}]   A {first}"
            if b:
                second = points(*b, low, high)
                leader = "A" if first > second else "B" if second > first else "tie"
                line += f"   B {second}   higher {leader}"
            print(line)
    except ValueError as error:
        p.error(str(error))


if __name__ == "__main__":
    main()
