"""Rehearse the frozen shortlist under separate fresh-check timing samples."""
import argparse
import hashlib
import json
import re
from dataclasses import asdict
from math import exp, isfinite
from pathlib import Path

from . import concentration, cutoff, explicit, fills, history, opening
from . import research, robustness, selection, signals
from .backtest import Infeasible, marks, timing_summary


def _review(runs, orders):
    row = timing_summary(runs)
    block, _ = robustness._block(runs)
    flags = list(block["flags"])
    if row["closes"] < 8:
        flags.append("under 8")
    if (row["sr_p10"] or 0) <= 0:
        flags.append("weak delayed Sharpe")
    if row["ex_best_pct"] <= 0:
        flags.append("nonpositive without best trade")
    stress = concentration.review(runs, orders)
    watch = []
    if stress["rolling_p10"] is None:
        watch.append("too short for five-day stress")
    else:
        if stress["rolling_p10"] <= 1e-6:
            watch.append("nonpositive outside best five days")
        if row["closes"] >= 8 and stress["outside_busiest"] < 8:
            watch.append("under eight outside busiest five days")
    return dict(sr=row["sr"], low=row["sr_p10"], net_pct=row["net_pct"],
                costs=row["costs"], closes=row["closes"], flags=flags,
                gains=cutoff.gains(runs), watch=watch, **stress,
                points=row["points"], ex_week=block.get("ex_week_p10"))


def replay(prices, plans, profiles, lead, *, draws, seed):
    """Keep one timing sample per session. Each plan pays for its own changes."""
    n, tail = divmod(len(prices)-1, history.HOURS)
    if (tail or "pool" not in profiles or (lead is not None and lead not in plans)
            or any(not isfinite(x) or x <= 0 for x in prices)):
        raise ValueError("Expected complete dates, a pooled sample and a known lead")
    samples = fills.draws(n, draws, seed)
    for plan in plans.values():
        if fills.changes(plan.items(), n) != plan:
            raise ValueError("Use actual changes in target from tick one onward")
    rows = {name: {} for name in plans}
    for label, profile in profiles.items():
        runs = {}
        for name, plan in plans.items():
            try:
                orders = [fills.schedule(plan, profile, u)[0] for u in samples]
                results = [fills.observed(prices, o) for o in orders]
                rows[name][label] = _review(results, orders)
                runs[name] = results
            except Infeasible as exc:
                rows[name][label] = dict(sr=None, flags=[str(exc)])
        for name in runs:
            if name == lead or lead not in runs:
                continue
            pairs = list(zip(runs[name], runs[lead], strict=True))
            if all(a.sr is not None and b.sr is not None for a, b in pairs):
                gaps = sorted(a.sr - b.sr for a, b in pairs)
                rows[name][label].update(gap=gaps[draws//2], gap_low=gaps[(draws-1)//10],
                                         gap_high=gaps[9*(draws-1)//10])
    report = {}
    for name, cases in rows.items():
        values = [v["sr"] for v in cases.values()]
        gaps = [v.get("gap") for v in cases.values()]
        compared = [g for g in gaps if g is not None]
        report[name] = dict(cases=cases, worst=min(values) if None not in values else None,
                            flip=bool(compared and min(compared) < 0 < max(compared)),
                            clear=all(not r["flags"] for r in cases.values()))
    return report


def _alternate(info):
    """Compare one other category using only the frozen discovery results."""
    first = info["selected"]
    if not first:
        return None
    other = (r for r in info["rows"] if r["stable"] and r["category"] != first["category"])
    best = max(other, key=lambda r: r["score"], default=None)
    if best is None:
        return None
    # Each vector in opening._contrast has squared norm one. Under independent
    # weekly sign flips, bound both tails and take a union over all eligible rows.
    bound = 2 * info["eligible"] * exp(-best["score"] ** 2 / 2)
    if info["eligible"] <= 0 or not isfinite(bound) or bound > .05:
        return None
    return dict(selected={key: best[key] for key in first}, bound=bound)


def _weekday_checks(rows):
    """Require both legs to earn their costs and beat weekday exposure in combination."""
    both = rows["weekday/both"]
    if not both["clear"] or not both["cases"]:
        return False
    for name, result in both["cases"].items():
        cases = {m: rows["weekday/" + m]["cases"][name] for m in opening.MODES}
        sr = result["sr"]
        controls = (cases[m].get("sr") for m in ("long", "short"))
        if sr is None or not all(c is not None and sr > c for c in controls):
            return False
        if not all((cases[m].get("net_pct") or 0) > 0 for m in ("hit", "absent")):
            return False
    return True


def _block(days, frozen, profiles, rule, alternate=None):
    fresh = frozen["fresh"]
    decision = fresh["decision"]
    h = fresh["horizon"]
    start = len(days) - h
    features = signals.build(days, **fresh["settings"])
    plans = {}
    choices = {decision["lead"], decision["challenger"], decision["fallback"]}
    # Keep the alternate holding period already locked by the standard screen.
    exits = {s["label"].rsplit("/", 1)[0] for s in decision["shortlist"]
             if s["label"] in choices and s["kind"] in ("event", "reaction")}
    for spec in decision["shortlist"]:
        if spec["label"] in choices or spec["label"].rsplit("/", 1)[0] in exits:
            plans[spec["label"]] = selection.decisions(spec, days, features, start, h)
    if rule:
        plans["explicit"] = explicit.plan(days[start:], **rule)
    if alternate:
        for spec in opening.controls(alternate):
            label = "weekday/" + spec["rule"]["mode"]
            plans[label] = selection.decisions(spec, days, features, start, h)
    return replay(marks(days[start:]), plans, profiles, decision["lead"],
                  draws=fresh["n"], seed=fresh["seed"] + start)


def _check(data, frozen):
    if (data.digest != frozen["history"] or len(data.days) != frozen["days"]
            or frozen["code"] != research.code_id() or "fresh" not in frozen):
        raise ValueError("Use the unmodified fresh-check screen and matching history")


def screen(data, frozen, sessions):
    _check(data, frozen)
    if not sessions or "pool" in sessions:
        raise ValueError("Supply separate, named timing samples")
    h = frozen["horizon"]
    earlier = data.days[:-h]
    discovery = explicit.discover(earlier[:-2*h])
    alternate = _alternate(frozen["fresh"]["discovery"]["opening"])
    profiles = dict(pool=fills.Fresh(**frozen["fresh"]["profile"]), **sessions)
    tests = [_block(days, frozen, profiles, discovery["selected"], alternate)
             for days in (earlier[:-h], earlier)]
    return dict(profiles={k: asdict(v) for k, v in profiles.items()},
                discovery=discovery, validation=tests, lead=frozen["fresh"]["decision"]["lead"],
                alternate=alternate, weekday_supported=bool(alternate) and all(map(_weekday_checks, tests)),
                supported=all("explicit" in t and t["explicit"]["clear"] for t in tests))


def reveal(data, frozen, review):
    _check(data, frozen)
    profiles = {k: fills.Fresh(**v) for k, v in review["profiles"].items()}
    return _block(data.days, frozen, profiles, review["discovery"]["selected"], review["alternate"])


def report(review, final=None):
    discovery = review["discovery"]
    rule = discovery["selected"]
    description = "none"
    if rule:
        action = "long" if rule["direction"] > 0 else "short"
        sentiment = "positive" if rule["sign"] > 0 else "negative"
        description = (f"{action} on {sentiment} {rule['window']} {rule['category']} "
                       f"at strength ≥ {rule['cut']:.2f}")
    names = ["pool", *sorted(set(review["profiles"]) - {"pool"})]
    lines = [f"Existing lead · {review['lead'] or 'no supported lead'}",
             f"Opening comparisons · {discovery['tested']} tested, {discovery['eligible']} eligible",
             f"Explicit rule · {description}",
             f"Explicit rule passed both blocks under every timing sample · {review['supported']}",
             "Median Sharpe in " + " / ".join(names) + ". A flip means a change in the sign "
             "of the paired Sharpe gap against the lead. No automatic change to the shortlist."]
    alternate = review.get("alternate")
    if alternate:
        rule = alternate["selected"]
        action = "long" if rule["direction"] > 0 else "short"
        sign = "positive" if rule["sign"] > 0 else "negative"
        lines.append(f"Other category · {history.WEEK[rule['weekday']]} · {action} on {sign} "
                     f"{rule['window']} {rule['category']}, opposite on valid absence · "
                     f"weekly sign bound {alternate['bound']:.3g}")
        lines.append(f"Passed timing, both legs and weekday controls in both blocks · {review['weekday_supported']}")
    lines.extend(cutoff.table(review["validation"]))
    lines.append("Five-day stress · pooled p10 cash outside the best stretch and minimum "
                 "closes outside the busiest. Warnings from any timing sample are advisory.")
    for period, rows in enumerate([*review["validation"], *([final] if final is not None else [])], 1):
        lines.append(f"\n{'Reserve' if period == 3 else 'Validation ' + str(period)}")
        if not rows:
            lines.append("No supported lead or explicit candidate")
        if alternate:
            lines.append(f"Other category passed the weekday checks in this block · {_weekday_checks(rows)}")
        for name, row in rows.items():
            cases = row["cases"]
            sr = [f"{cases[k]['sr']:.2f}" if cases[k]["sr"] is not None else "—" for k in names]
            flags = sorted({s for c in cases.values() for s in c["flags"]})
            if row["flip"]:
                flags.append("ranking flips")
            closes = cases["pool"].get("closes", "—")
            cash = cases["pool"].get("rolling_p10")
            stress = f"${cash:+,.0f} / {cases['pool']['outside_busiest']}" if cash is not None else "—"
            flags.extend(sorted({s for c in cases.values() for s in c.get("watch", [])}))
            lines.append(f"{name} · {' / '.join(sr)} · {closes} closes · {stress} · {', '.join(flags) or 'clear'}")
    return "\n".join(lines) + "\n"


def _hash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _read(folder, key):
    path = folder / (key + ".json")
    digest = _hash(path)
    if digest != (folder / (key + ".sha256")).read_text().strip():
        raise ValueError("Saved comparison changed")
    return json.loads(path.read_text()), digest


def record(folder, data, sessions=None):
    """Attach to an existing study. Once the standard reserve is open, no new screen."""
    frozen, key = _read(folder, "screen")
    version = [_hash(Path(p)) for p in (__file__, explicit.__file__,
                                       concentration.__file__, cutoff.__file__)]
    if sessions is not None:
        if any((folder / f).exists() for f in ("final.md", "final.json", "shortlist.json")):
            raise FileExistsError("Freeze alternatives once, before the reserve")
        result = screen(data, frozen, sessions)
        result.update(code=version, source=key)
        research.save(folder / "shortlist.json", research.encode(result))
        research.save(folder / "shortlist.sha256", _hash(folder / "shortlist.json"))
        return report(result)
    previous, _ = _read(folder, "shortlist")
    if previous["code"] != version or previous["source"] != key:
        raise ValueError("Source or comparison code changed")
    output = folder / "shortlist-final.json"
    if output.exists():
        raise FileExistsError("Comparison already recorded")
    original = json.loads((folder / "final.json").read_text())
    if original["screen_sha256"] != key:
        raise ValueError("First reveal the matching standard reserve")
    final = reveal(data, frozen, previous)
    research.save(output, research.encode(final))
    return report(previous, final)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("screen", "reveal"))
    parser.add_argument("--history", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--session", action="append", default=[], metavar="LABEL=PATH")
    args = parser.parse_args()
    if bool(args.session) != (args.action == "screen"):
        parser.error("Supply timing samples only when screening")
    sessions = {}
    for value in args.session:
        label, _, path = value.partition("=")
        if not re.fullmatch("[a-zA-Z0-9_-]+", label) or label in sessions or not path:
            parser.error("Use unique LABEL=PATH entries")
        sessions[label] = fills.Fresh(**json.loads(Path(path).read_text()))
    print(record(args.out, history.read_history(args.history), sessions or None), end="")


if __name__ == "__main__":
    main()
