"""Move the start of a full replay through two adjacent validation blocks.

Only the endpoints are disjoint. The overlapping windows are a sensitivity
check, never extra observations for a forecast or a significance test.
"""
from pathlib import Path
from statistics import median

from . import cutoff, fills, research, shortlist
from .backtest import FIELDS, Infeasible, marks
from .history import HOURS


def _window(prices, plan, samples, profile):
    horizon = (len(prices) - 1) // HOURS
    if fills.changes(plan.items(), horizon) != plan:
        raise ValueError("Expected changes of target from tick one, including the exit")
    runs = [fills.observed(prices, fills.schedule(plan, profile, u)[0]) for u in samples]
    if any(r.closes != runs[0].closes for r in runs):
        raise Infeasible("Execution delays changed the completed trade count")
    return dict(closes=runs[0].closes, net_pct=median(r.net_pct for r in runs),
                gains=cutoff.gains(runs))


def _activity(rows):
    counts = [row["closes"] for row in rows]
    return dict(first=counts[0], last=counts[-1], low=min(counts), high=max(counts),
                under_eight=sum(n < 8 for n in counts),
                missed_shortfall=min(counts[0], counts[-1]) >= 8 > min(counts),
                nonpositive=sum(row["net_pct"] <= 0 for row in rows))


def _compare(left, right, draws):
    """Compare mean gains within a start. Keep ties at high cutoffs separate."""
    result = []
    for i, field in enumerate(FIELDS):
        for j, floor in enumerate(cutoff.CUTOFFS):
            # Recover total cents over all draws before comparing tiny differences.
            gaps = [round((a["gains"][i][j] - b["gains"][i][j]) * 100 * draws)
                    for a, b in zip(left, right, strict=True)]
            lo, hi = min(gaps), max(gaps)
            scale = draws * 100
            result.append(dict(
                field=field, cutoff=floor, first=gaps[0] / scale, last=gaps[-1] / scale,
                low=lo / scale, high=hi / scale, low_at=gaps.index(lo), high_at=gaps.index(hi),
                ahead=sum(g > 0 for g in gaps), tied=gaps.count(0), behind=sum(g < 0 for g in gaps),
                flip=(lo < 0 < min(gaps[0], gaps[-1]) or max(gaps[0], gaps[-1]) < 0 < hi)))
    return result


def sweep(data, frozen, plans, lead, *, profile=None, draws=31, seed=1731):
    """Rebuild each named candidate on each prefix, keeping the reserve sealed.

    Each callback takes (days_through_window, start) and returns a fresh map
    of changes in target lots relative to that start. It must apply its own
    causal timing and warmup rules. An infeasible replay stops the comparison.
    """
    shortlist._check(data, frozen)
    h = frozen["horizon"]
    if (type(h) is not int or h < 3 or h != frozen["fresh"]["horizon"]
            or len(data.days) < 3 * h or len(plans) < 2 or lead not in plans):
        raise ValueError("Need two validation blocks, a reserve, a lead and a control")
    if any(not isinstance(k, str) or not k.strip() or not callable(v) for k, v in plans.items()):
        raise ValueError("Supply a named callback for each finalist")
    if profile is None:
        profile = fills.Fresh(**frozen["fresh"]["profile"])
    days = data.days[:-h]
    first = len(days) - 2 * h
    # Align randomness by actual date and tick, even across overlapping starts.
    calendar = fills.draws(2 * h, draws, seed)
    windows = {name: [] for name in plans}
    for offset in range(h + 1):
        start = first + offset
        prefix = days[:start + h]
        prices = marks(prefix[start:])
        samples = [u[offset * HOURS:(offset + h) * HOURS + 1] for u in calendar]
        for name, build in plans.items():
            try:
                row = _window(prices, build(prefix, start), samples, profile)
            except Infeasible as exc:
                raise Infeasible(f"{name} at offset {offset}: {exc}") from exc
            windows[name].append(row)
    return dict(start=first, count=h + 1, lead=lead, draws=draws, seed=seed,
                activity={k: _activity(rows) for k, rows in windows.items()},
                versus={k: _compare(windows[lead], rows, draws)
                        for k, rows in windows.items() if k != lead},
                windows=windows)


def report(result):
    lines = [f"{result['count']} overlapping starts · {result['draws']} timing draws per start"]
    for name, r in sorted(result["activity"].items()):
        warning = " · endpoints missed a shortfall" if r["missed_shortfall"] else ""
        lines.append(f"{name} · {r['low']}–{r['high']} closes · {r['under_eight']} under eight"
                     f" · {r['nonpositive']} with nonpositive median profit{warning}")
    for name, cases in sorted(result["versus"].items()):
        agree = sum(c["first"] * c["last"] > 0 for c in cases)
        split = sum(c["first"] * c["last"] < 0 for c in cases)
        lines.append(f"{result['lead']} vs {name} · endpoints agree in {agree} scenarios, "
                     f"split in {split}, tie at least once in {len(cases) - agree - split}"
                     f" · {sum(c['flip'] for c in cases)} shared preferences reverse")
        for c in cases:
            if not c["flip"]:
                continue
            key = "low" if c["first"] > 0 else "high"
            lines.append(f"  {list(c['field'])} above {c['cutoff']} · gap at endpoints "
                         f"{c['first']:+.2f}, {c['last']:+.2f} · {c[key]:+.2f} "
                         f"at offset {c[key + '_at']}")
    return "\n".join(lines)


def record(folder, data, plans, lead):
    """Save the predeclared finalists once, before opening the reserve."""
    path = folder / "boundaries.json"
    if any((folder / f).exists() for f in ("final.json", "final.md", path.name, "boundaries.sha256")):
        raise FileExistsError("Run once before the final historical block")
    frozen, key = shortlist._read(folder, "screen")
    result = sweep(data, frozen, plans, lead)
    result.update(source=key, code=shortlist._hash(Path(__file__)))
    research.save(path, research.encode(result))
    research.save(folder / "boundaries.sha256", shortlist._hash(path))
    return report(result)
