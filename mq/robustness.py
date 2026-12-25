"""Offline evidence for frozen comparisons. A timing draw is never a new market."""
from math import fsum
from statistics import median

from .attribution import grouped_cash
from .backtest import Market
from .signals import correlation


def _block(runs):
    """Delete each draw's most profitable five-day group at its actual size."""
    groups = [grouped_cash(run, Market().initial) for run in runs]
    if not groups or any(g is None for g in groups):
        return dict(flags=["incomplete five-day groups"]), None
    average = [fsum(xs) / len(xs) for xs in zip(*groups, strict=True)]
    net = sorted(fsum(g) for g in groups)
    rest = sorted(fsum(g) - max(0., max(g)) for g in groups)
    rank = (len(rest) - 1) // 10
    flags = []
    if not any(r.closes for r in runs):
        flags.append("no trades")
    elif net[rank] <= 1e-6:
        flags.append("timing loss")
    elif rest[rank] <= 1e-6:
        flags.append("best week essential")
    return dict(net=median(net), net_p10=net[rank], ex_week=median(rest),
                ex_week_p10=rest[rank], flags=flags), average


def audit(traces, names, stress=None, *, pair=None, supported=None, seed, compare):
    """Condition the search stress on every supplied plan. Summarize only named plans.

    Pair is (capped portfolio, first leg, second leg). All three must come
    from independent order simulations on the same prices and random draws.
    """
    focus = list(dict.fromkeys([*names, *(pair or ())]))
    results, weeks = {}, {}
    for name in focus:
        flags = []
        blocks = []
        weeks[name] = []
        if name not in traces:
            flags.append("unavailable")
        for runs in traces.get(name, ()):
            block, cash = _block(runs)
            weeks[name].append(cash)
            blocks.append(block)
            flags.extend(block["flags"])
        test = stress["rows"].get(name) if stress else None
        if stress and not test:
            flags.append("no search evidence")
        elif test and test["any_rule"] >= .5:
            flags.append("common across search")
        results[name] = dict(blocks=blocks, search=test, flags=list(dict.fromkeys(flags)))
    out = dict(rows=results, order=focus, pair=None)
    if stress:
        out.update(active=stress["active"], distinct=stress["distinct"], reps=stress["reps"])
    if not pair:
        return out

    cap, a, b = pair
    issues = []
    checks = []
    if supported is not None and not {a, b}.issubset(supported):
        issues.append("one or both legs lack prior support")
    for name in pair:
        if results[name]["flags"]:
            issues.append(f"review {name}")
    if all(k in traces for k in pair):
        for j, (mix, left, right) in enumerate(zip(*(traces[k] for k in pair), strict=True)):
            if any(r.peak_lots > 1 for runs in (mix, left, right) for r in runs):
                raise ValueError("Expected one-lot portfolio and components")
            x, y = weeks[a][j], weeks[b][j]
            entry = dict(rho=correlation(x, y) if x and y else None, comparisons={})
            if entry["rho"] is None:
                issues.append("undefined weekly correlation")
            for label, leg in ((a, left), (b, right)):
                comparison = compare(mix, leg, seed + j)
                entry["comparisons"][label] = comparison
                path = comparison["path"]
                if (path["valid"] < .95 * path["reps"] or path.get("p10", 0) <= 0
                        or (comparison["median_sr"] or 0) <= 0 or min(comparison["points"]) < 0):
                    issues.append(f"no clear gain over {label}")
            checks.append(entry)
    out["pair"] = dict(names=list(pair), blocks=checks, flags=list(dict.fromkeys(issues)))
    return out


def table(report, *, reserved=False):
    if not report:
        return []

    def fmt(x):
        return "—" if x is None else f"{x:+.2f}"

    def column(row, key):
        return " / ".join(fmt(b.get(key)) for b in row["blocks"]) or "—"

    lines = ["### Reserved block sensitivity" if reserved else "### What survives a weaker sample?", ""]
    if not reserved:
        lines += [f"Across {report['reps']} synchronized five-day sign flips, I check how often "
                  f"the plan alone or any of {report['active']} active validation plans "
                  f"({report['distinct']} distinct standardized paths) matches its result. "
                  "This assumes sign symmetry and covers the tested set only. "
                  "A match in at least half the searches gets a warning.", ""]
    lines += ["I remove the best week separately in each timing draw, including flat weeks. "
              "Dollar columns give the 10th percentile across draws in each block. "
              "These are sensitivity checks on the same dates.", "",
              "| Plan | Alone / any | Net $ | Net $ without best week | Review |",
              "|---|---:|---:|---:|---|"]
    for name in report["order"]:
        row = report["rows"][name]
        test = row["search"]
        score = f"{test['alone']:.1%} / {test['any_rule']:.1%}" if test else "—"
        lines.append(f"| {name} | {score} | {column(row, 'net_p10')} | {column(row, 'ex_week_p10')} "
                     f"| {', '.join(row['flags']) or '—'} |")
    pair = report["pair"]
    if pair:
        cap, a, b = pair["names"]
        lines += ["", f"**One-lot comparison** · {cap}. The net target has its own fills and costs. "
                  "I compare it with each standalone. A positive gap favors the combination.", "",
                  "| Block | Weekly correlation | Standalone | Paired Sharpe gap p10 to p90 | Point gaps |",
                  "|---|---:|---|---:|---:|"]
        for j, entry in enumerate(pair["blocks"], 1):
            for k in (a, b):
                c = entry["comparisons"][k]
                p = c["path"]
                gap = f"{fmt(p.get('p10'))} to {fmt(p.get('p90'))}"
                points = " / ".join(fmt(x) for x in c["points"])
                lines.append(f"| {j} | {fmt(entry['rho'])} | {k} | {gap} | {points} |")
        lines += ["", "One-lot result · " + (", ".join(pair["flags"]) or "clear gain in these blocks")
                  + ". The original order stays fixed."]
    return lines + [""]
