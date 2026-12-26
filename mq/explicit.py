"""A single opening-news challenger, learned on the discovery period only."""
from collections import defaultdict
from itertools import product
from math import fsum, sqrt
from operator import mul
from random import Random

from . import fills, opening
from .backtest import Market
from .history import HOURS

CUTS = (0., .60)


def _items(day):
    """Consume only eligible opening items. Several matches count as one date."""
    if opening.batch(day) is None:
        return None
    return {(e.window, e.category, e.sentiment, cut)
            for e in day.events if e.slot == 0
            for cut in CUTS if abs(e.strength) >= cut}


def plan(days, *, window, category, sign, cut, direction):
    """One lot when the item appears. Stay flat on day one and on invalid batches."""
    if (len(days) < 3 or not category or sign not in (-1, 1) or direction not in (-1, 1)
            or cut not in CUTS or window not in opening.WINDOWS):
        raise ValueError("Invalid opening rule or horizon")
    key = (window, category, sign, cut)
    targets = [(i * HOURS, direction if key in (_items(d) or ()) else 0)
               for i, d in enumerate(days[1:-1], 1)]
    return fills.changes([*targets, ((len(days) - 1) * HOURS, 0)], len(days))


def _contrast(rows, key, width, minimum):
    """Residualize both the indicator and return within weekday.

    Only a weekday with both hit and non-hit observations identifies a contrast.
    The net hit check below also includes unmatched hit days the rule would trade.
    """
    weekdays = defaultdict(list)
    net = []
    for weekday, week, batch, move, fee in rows:
        hit = key in batch
        weekdays[weekday].append((week, hit, move))
        if hit:
            net.append((move, fee))
    values = [0.] * width
    hits = other = 0
    for day in weekdays.values():
        count = sum(b for _, b, _ in day)
        if not 0 < count < len(day):
            continue
        hits += count
        other += len(day) - count
        rate = count / len(day)
        mean = fsum(m for _, _, m in day) / len(day)
        for week, hit, move in day:
            values[week] += (hit - rate) * (move - mean)
    if min(hits, other) < minimum:
        return None
    return values, net, hits, other


def discover(days):
    """Select on dates entirely inside discovery, including the delayed exits.

    A one-bar delay enters at the first hourly close and exits at the next
    date's first hourly close. These returns never enter plan().
    """
    week_ids = {}
    halves = [[], []]
    cats = set()
    for i in range(1, len(days) - 1):
        d = days[i]
        items = _items(d)
        if items is None:
            continue
        cats.update(key[1] for key in items)
        wd = d.date.weekday()
        monday = d.date.toordinal() - wd
        week = week_ids.setdefault(monday, len(week_ids))
        ratio = days[i + 1].prices[1] / d.prices[1]
        halves[int(i >= len(days)//2)].append(
            (wd, week, items, 10000 * (ratio - 1), Market().cost_bp * (1 + ratio)))

    tested = 0
    vectors, stable = [], []
    rows = halves[0] + halves[1]
    for key in product(opening.WINDOWS, sorted(cats), (-1, 1), CUTS):
        tested += 1
        full = _contrast(rows, key, len(week_ids), 12)
        if full is None:
            continue
        values, _, hits, other = full
        norm = sqrt(fsum(v*v for v in values))
        if not norm:
            continue
        weights = tuple(v / norm for v in values)
        vectors.append(weights)  # Include failed stability checks in the search.
        signed = fsum(weights)
        direction = 1 if signed > 0 else -1
        nets = []
        for half in halves:
            result = _contrast(half, key, len(week_ids), 4)
            if result is None or fsum(result[0]) * direction <= 0:
                break
            net = result[1]
            nets.append(fsum(direction * m - fee for m, fee in net) / len(net))
        if len(nets) == 2 and min(nets) > 0:
            window, category, sign, cut = key
            rule = dict(window=window, category=category, sign=sign, cut=cut, direction=direction)
            stable.append(dict(rule=rule, hits=hits, other=other, net_bp=nets, score=abs(signed)))
    best = max(stable, key=lambda r: r["score"], default=None)
    stress = None
    if best:
        rng = Random(opening.SEED)
        count = 0
        for _ in range(opening.REPS):
            signs = tuple(rng.choice((-1., 1.)) for _ in week_ids)
            if any(abs(fsum(map(mul, signs, w))) >= best["score"] - 1e-12 for w in vectors):
                count += 1
        stress = (1 + count) / (1 + opening.REPS)
    return dict(tested=tested, eligible=len(vectors), stable=len(stable), best=best,
                stress=stress, selected=best["rule"] if best and stress <= .05 else None)
