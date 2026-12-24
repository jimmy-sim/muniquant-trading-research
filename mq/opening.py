"""Offline discovery of a single weekday-specific opening-news contrast.

Discovery uses only its own dates, including the exit price. Trading plans use
only an opening batch eligible at the target open and a known weekday.
"""
from collections import Counter
from itertools import product
from math import fsum, isfinite, sqrt
from operator import mul
from random import Random

from .backtest import Market
from .history import HOURS, WEEK

WINDOWS = ("pre_open", "after_close")
MODES = ("both", "hit", "absent", "long", "short")
REPS = 999
SEED = 80231


def batch(day):
    """Require both windows. Ignore any item eligible after the open."""
    events = [e for e in day.events if e.slot == 0]
    if {e.window for e in events} != set(WINDOWS):
        return None
    if any(e.sentiment not in (-1, 1) or not isfinite(e.strength)
           or abs(e.strength) > 1 or not e.category for e in events):
        return None
    return Counter((e.window, e.category, e.sentiment) for e in events)


def plan(days, start, stop, *, weekday, window, category, sign, direction, mode):
    """One lot at most. Hold one trading date and reserve the last day."""
    if (not 0 <= start < stop <= len(days) or stop-start < 3 or weekday not in range(5)
            or window not in WINDOWS or sign not in (-1, 1) or direction not in (-1, 1)
            or not category or mode not in MODES):
        raise ValueError("Invalid opening contrast or dates")
    on_hit, on_absence = {
        "both": (direction, -direction), "hit": (direction, 0),
        "absent": (0, -direction), "long": (1, 1), "short": (-1, -1),
    }[mode]
    targets = []
    for i in range(start+1, stop-1):
        if days[i].date.weekday() != weekday:
            continue
        items = batch(days[i])
        if items is None:
            continue
        hits = items[window, category, sign]
        if hits > 1:
            continue
        lots = on_hit if hits else on_absence
        if lots:
            slot = (i-start)*HOURS
            targets.extend(((slot, lots), (slot+HOURS, 0)))
    return targets


def _contrast(observations, halfway, width):
    """A date contributes once. Every alternative uses the same calendar weeks."""
    n = len(observations)
    hits = sum(v[2] for v in observations)
    info = dict(hits=hits, absent=n-hits, stable=False, score=None)
    if min(hits, n-hits) < 12:
        return info, None
    halves = []
    for early in (True, False):
        left, right = [], []
        for i, _, hit, move, _ in observations:
            if (i < halfway) == early:
                (left if hit else right).append(move)
        if min(len(left), len(right)) < 4:
            return info, None
        halves.append(fsum(left)/len(left) - fsum(right)/len(right))
    mean = fsum(r[3] for r in observations)/n
    rate = hits/n
    contributions = [0.]*width
    for _, week, hit, move, _ in observations:
        contributions[week] += (hit-rate)*(move-mean)
    norm = sqrt(fsum(x*x for x in contributions))
    if not norm:
        return info, None
    weights = tuple(x/norm for x in contributions)
    raw = fsum(weights)
    direction = 1 if raw > 0 else -1
    hit_net = fsum(direction*r[3]-r[4] for r in observations if r[2])/hits
    absent_net = fsum(-direction*r[3]-r[4] for r in observations if not r[2])/(n-hits)
    info.update(halves=halves, direction=direction, score=abs(raw),
                hit_net_bp=hit_net, absent_net_bp=absent_net,
                stable=(hit_net > 0 and absent_net > 0 and all(x*direction > 0 for x in halves)))
    return info, weights


def discover(days):
    """Use signed, within-weekday contrasts. Stress the full count-eligible search.

    One bar late means today's first close to the next trading day's first
    close. These are discovery outcomes only. No future mark enters plan().
    """
    cats = sorted({e.category for d in days for e in d.events if e.slot == 0})
    weeks = sorted({d.date.toordinal() - d.date.weekday() for d in days})
    index = {w: j for j, w in enumerate(weeks)}
    groups = [[] for _ in WEEK]
    for i in range(1, len(days)-1):
        d = days[i]
        items = batch(d)
        if items is None:
            continue
        weekday = d.date.weekday()
        week = index[d.date.toordinal()-weekday]
        ratio = days[i+1].prices[1]/d.prices[1]
        groups[weekday].append((i, week, items, 10000*(ratio-1), Market().cost_bp*(1+ratio)))

    rows, vectors = [], []
    for weekday, window, cat, sign in product(range(5), WINDOWS, cats, (-1, 1)):
        key = window, cat, sign
        values = [(i, week, b[key], move, spread) for i, week, b, move, spread in groups[weekday]
                  if b[key] <= 1]
        data, vector = _contrast(values, len(days)//2, len(weeks))
        rows.append(dict(weekday=weekday, window=window, category=cat, sign=sign, **data))
        if vector is not None:
            vectors.append(vector)

    # All count-eligible contrasts enter the maximum, even those that
    # fail the subsequent directional checks. Ties count against selection.
    best = max((r for r in rows if r["stable"]), key=lambda r: r["score"], default=None)
    stress = chosen = None
    if best:
        rng = Random(SEED)
        count = 0
        for _ in range(REPS):
            signs = tuple(rng.choice((-1., 1.)) for _ in weeks)
            if any(abs(fsum(map(mul, signs, v))) >= best["score"]-1e-12 for v in vectors):
                count += 1
        stress = (1+count)/(1+REPS)
        if stress <= .05:
            chosen = {k: best[k] for k in ("weekday", "window", "category", "sign", "direction")}
    return dict(rows=rows, tested=len(rows), eligible=len(vectors), selected=chosen,
                stress=stress, reps=REPS if best else 0, seed=SEED)


def controls(info):
    """No parameter sweep on later history. Keep each control at one lot."""
    rule = info["selected"]
    if not rule:
        return []
    window = "pre" if rule["window"] == "pre_open" else "post"
    name = f"{WEEK[rule['weekday']]}/{window}/{rule['category']}/{rule['sign']:+d}"
    return [dict(kind="opening", family="opening", label=f"{name}/{mode}",
                 rule=dict(rule, mode=mode)) for mode in MODES]


def comparison(info, validation, final=None):
    """Show the value of conditioning on news with both weekday controls fixed."""
    if not info or not info["selected"]:
        return []
    names = {s["rule"]["mode"]: s["label"] for s in controls(info)}
    lines = ["| Block | Both sides SR | Always long SR | Always short SR | Review |",
             "|---|---:|---:|---:|---|"]
    for label, part, count in [("V", validation, 2), ("F", final, 1)]:
        if part is None:
            continue
        for i in range(count):
            block = f"{label}{i+1}"
            if any(len(part["rows"].get(k, [])) <= i for k in names.values()):
                lines.append(f"| {block} | — | — | — | Incomplete comparison |")
                continue
            rows = {m: part["rows"][k][i] for m, k in names.items()}
            both = rows["both"]
            sr, long_sr, short_sr = (rows[m]["sr"] for m in ("both", "long", "short"))
            flags = []
            if None in (sr, long_sr, short_sr):
                flags.append("undefined Sharpe")
            elif sr <= max(long_sr, short_sr):
                flags.append("weekday alone matches or beats news")
            if both["net_pct"] <= 0:
                flags.append("no net gain")
            elif both["ex_best_pct"] <= 0:
                flags.append("best trade essential")
            for mode in ("hit", "absent"):
                if rows[mode]["net_pct"] <= 0:
                    flags.append(f"no net gain on {mode} dates")
            values = " | ".join("—" if v is None else f"{v:.2f}" for v in (sr, long_sr, short_sr))
            lines.append(f"| {block} | {values} | {', '.join(flags) or '—'} |")
    return lines


def explain(info):
    if not info:
        return []
    chosen = info["selected"]
    stress = "no stable candidate" if info["stress"] is None else f"{info['stress']:.1%} at the search maximum"
    lines = ["", "### Does news add anything to the weekday?", "",
             f"{info['tested']} opening contrasts, {info['eligible']} with enough variation. "
             f"Discovery stress under synchronized weekly sign flips · {stress}. "
             "This tests sensitivity to searching multiple contrasts under a symmetry assumption."]
    if not chosen:
        return lines + ["No additional weekday rule advanced.", ""]
    hit = "long" if chosen["direction"] > 0 else "short"
    absent = "short" if chosen["direction"] > 0 else "long"
    return lines + ["", f"Diagnostic only. On {WEEK[chosen['weekday']]} use one lot {hit} on exactly "
                    f"one {chosen['window']} {chosen['category']} item of sign {chosen['sign']:+d} "
                    f"and {absent} if none. Require both windows and skip duplicate matches. "
                    "Compare both legs separately and constant weekday directions on the same "
                    "valid dates. Missing individual items can still invert a signal. "
                    "The original lead stays fixed.", ""]
