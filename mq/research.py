"""Offline discovery, validation and one recorded final check per run directory."""

import argparse
import hashlib
import json
import random
from dataclasses import asdict, replace
from datetime import datetime, timezone
from pathlib import Path
from statistics import median

from . import backtest, history, scoring, signals
from .backtest import FIELDS, Infeasible, Market, Timing, marks, run, timing_summary
from .history import fixture, read_history
from .signals import Rule, build, categories, correlation, family

CONTROL = Rule("streak3")
PAIR = Rule("streak3", other="sma20", weight=2)
SEED = 1731
DRAWS = 31
HORIZON = 170


def code_id():
    sha = hashlib.sha256()
    for name in (__file__, history.__file__, scoring.__file__, signals.__file__, backtest.__file__):
        sha.update(hashlib.sha256(Path(name).read_bytes()).digest())
    return sha.hexdigest()


def date_span(days):
    return [days[0].date.isoformat(), days[-1].date.isoformat()]


def summary_key(rows):
    """Predeclared ordering. Prefer higher worst-window points, then median
    points, worst Sharpe and lower turnover. No field probabilities implied.
    """
    scores = [sum(r["points"]) / len(FIELDS) for r in rows]
    return (min(scores), median(scores), min(r["sr"] if r["sr"] is not None else -11 for r in rows),
            -sum(r["orders"] for r in rows))


def timing_draws(timing, horizon, draws, seed):
    if draws <= 0 or draws % 2 != 1:
        raise ValueError("Use an odd positive draw count")
    rng = random.Random(seed)
    return [timing.draw(horizon, rng.getrandbits(64)) for _ in range(draws)]


def evaluate(rule, features, start, prices, samples):
    horizon = (len(prices) - 1) // history.HOURS
    plan = rule.plan(features, start, start + horizon)
    immediate = run(prices, plan)
    result = timing_summary([run(prices, plan, delay) for delay in samples])
    result["lag_sr"] = [immediate.sr] + [run(prices, plan, lag).sr for lag in (1, 2, 3)]
    result["double_cost_sr"] = run(prices, plan, market=replace(Market(), cost_bp=5)).sr
    result["target_days"] = sum(bool(s) for _, s in plan)
    return result


def discover(training, horizon, cats):
    """Study discovery only. Windows have independent initial capital and state."""
    features = build(training, cats)
    starts = list(reversed(range(len(training) - horizon, 19, -horizon)))
    blocks = [(i, marks(training[i:i + horizon])) for i in starts]
    rows, paths, failed = {}, {}, {}
    for name in features:
        for side in (1, -1):
            rule = Rule(name, side)
            try:
                runs = [run(p, rule.plan(features, i, i + horizon)) for i, p in blocks]
                rows[rule] = [dict(sr=r.sr, orders=r.orders, closes=r.closes,
                                   points=r.scenarios(), net_pct=r.net_pct,
                                   target_days=sum(bool(s) for _, s in rule.plan(features, i, i + horizon)))
                              for r, (i, _) in zip(runs, blocks)]
                paths[rule] = tuple(v for r in runs for v in r.returns)
            except Infeasible as err:
                failed[rule.label] = str(err)
    ordered = sorted(rows, key=lambda r: summary_key(rows[r]), reverse=True)
    viable = [r for r in ordered if any(x["closes"] for x in rows[r])]
    if not viable:
        raise ValueError("No feasible discovery candidates. Review data and lot size.")
    selected = []
    for kind in ("price", "news", "calendar", "boundary"):
        group = [r for r in viable if family(r) == kind]
        selected.extend(group[:2])
    # The two reference rules are comparisons, never live defaults.
    selected += [CONTROL, Rule("sma20"), PAIR]
    for r in [r for r in viable if not r.noon][:2] + [CONTROL]:
        selected.extend(replace(r, exit=x) for x in ("hold1", "hold2", "max2", "long", "short"))
    candidates = [r for r in viable if not r.noon and median(
        x["sr"] if x["sr"] is not None else -11 for x in rows[r]) > 0][:8]
    correlations = []
    if candidates:
        lead = candidates[0]
        mate = None
        for r in candidates[1:]:
            rho = correlation(paths[lead], paths[r])
            correlations.append(dict(first=lead.label, second=r.label, rho=rho))
            if mate is None and rho is not None and abs(rho) <= 0.6:
                mate = r
        if mate:
            selected.extend([lead, mate, replace(lead, other=mate.name, other_side=mate.side)])
    if CONTROL in paths and Rule("sma20") in paths:
        correlations.append(dict(first=CONTROL.label, second="+sma20",
                                 rho=correlation(paths[CONTROL], paths[Rule("sma20")])))
    record = dict(blocks=[date_span(training[i:i + horizon]) for i in starts],
                  results={r.label: rows[r] for r in ordered}, rejected=failed,
                  correlations=correlations)
    return list(dict.fromkeys(selected)), record


def compare(days, rules, starts, cats, timing, horizon, draws):
    features = build(days, cats)
    windows = [(i, marks(days[i:i + horizon]), timing_draws(timing, horizon, draws, SEED + i))
               for i in starts]
    results, failed = {}, {}
    for rule in rules:
        try:
            results[rule.label] = [evaluate(rule, features, i, prices, samples)
                                   for i, prices, samples in windows]
        except Infeasible as err:
            failed[rule.label] = str(err)
    return dict(blocks=[date_span(days[i:i + horizon]) for i in starts],
                results=results, rejected=failed)


def screen(data, timing, horizon=HORIZON, draws=DRAWS):
    if horizon < 3 or len(data.days) < horizon * 5 + 20:
        raise ValueError("Need 20 warmup days, two discovery blocks, two validations and one holdout")
    # Discard held-out observations before building or choosing any feature.
    earlier = data.days[:-horizon]
    cut = len(earlier) - 2 * horizon
    training = earlier[:cut]
    cats = categories(training)
    rules, discovery = discover(training, horizon, cats)
    validation = compare(earlier, rules, [cut, cut + horizon], cats, timing, horizon, draws)
    valid = validation["results"]
    ordered = sorted((r for r in rules if r.label in valid),
                     key=lambda r: summary_key(valid[r.label]), reverse=True)
    active = [r for r in ordered if any(w["closes"] for w in valid[r.label])]
    if not active:
        raise ValueError("No feasible active candidates in later windows")
    # Compare actual changes of target over both validation blocks. Two
    # different explanations for the same orders are not independent evidence.
    features = build(earlier, cats)
    distinct, aliases = {}, {}
    for rule in active:
        changes = []
        for start in (cut, cut + horizon):
            prev = 0
            for slot, target in rule.plan(features, start, start + horizon):
                if target != prev:
                    changes.append((start, slot, target))
                    prev = target
        key = tuple(changes)
        if key in distinct:
            aliases[rule.label] = distinct[key].label
        else:
            distinct[key] = rule
    validation["same_plan"] = aliases
    shortlist = list(distinct.values())[:2]
    if CONTROL in active and CONTROL.label not in aliases and CONTROL not in shortlist:
        shortlist.append(CONTROL)
    tried = set(discovery["results"]) | set(discovery["rejected"]) | {r.label for r in rules}
    return dict(version=1, code=code_id(), history=data.digest, days=len(data.days),
                pending_news=data.pending, horizon=horizon, draws=draws, seed=SEED,
                timing=asdict(timing), market=asdict(Market()), fields=FIELDS,
                categories=cats, tested=len(tried), discovery=discovery, validation=validation,
                order=[r.label for r in ordered], shortlist=[asdict(r) for r in shortlist])


def reveal(data, frozen):
    if data.digest != frozen["history"] or code_id() != frozen["code"]:
        raise ValueError("History or research code changed after screening")
    h = frozen["horizon"]
    rules = [Rule(**x) for x in frozen["shortlist"]]
    check = compare(data.days, rules, [len(data.days) - h], frozen["categories"],
                    Timing(**frozen["timing"]), h, frozen["draws"])
    return dict(final=check, order=[r.label for r in rules])


def fmt(v):
    return "—" if v is None else f"{v:.2f}"


def risks(rows):
    issues = []
    if any(w["closes"] < 8 for w in rows):
        issues.append("under 8")
    if any(w["net_pct"] <= 0 for w in rows):
        issues.append("loss")
    elif any(w["ex_best_pct"] <= 0 for w in rows):
        issues.append("best trade essential")
    if any(w["lag_sr"][1] is not None and w["lag_sr"][1] <= 0 for w in rows):
        issues.append("1-bar loss")
    if any(w["double_cost_sr"] is not None and w["double_cost_sr"] <= 0 for w in rows):
        issues.append("cost sensitive")
    if any(w["long_count"] and w["long_net"] < 0 for w in rows):
        issues.append("long loss")
    if any(w["closes"] > w["long_count"] and w["short_net"] < 0 for w in rows):
        issues.append("short loss")
    return ", ".join(issues) or "check stability"


def rationale(rule):
    ideas = {"streak3": "fade 3+ up or down days", "sma20": "fade distance from 20-day mean",
             "move3": "follow three-day change", "month_end": "last weekday", "month_start": "first weekday",
             "weekday": "weekday drift", "noon": "early news to close",
             "pre": "weekday pre-open event", "open": "news at open",
             "boundary": "month-boundary pre-open event"}

    def describe(name, side):
        meaning = ideas[name.split(".")[0]]
        if name.startswith("open.present."):
            meaning = "opening event present"
        return ("invert " if side < 0 else "") + meaning

    desc = describe(rule.name, rule.side)
    if rule.other:
        return f"{rule.weight}× {desc} plus {describe(rule.other, rule.other_side)}"
    exit_note = {"hold1": "one day", "hold2": "two days", "max2": "at most two days",
                 "long": "long only", "short": "short only"}
    return desc if rule.exit == "signal" else desc + ", " + exit_note[rule.exit]


def decision_lines(record, final):
    lines = ["## Decision sheet", "",
             "Two validation blocks appear first. The last column stays hidden until reveal.",
             "Closes, cost and drawdown refer to validation. Flags include the final check when available.",
             "", "| Rule | Idea | Net SR | Closes | Cost $ | Worst DD % | Review | Final SR / closes |",
             "|---|---|---:|---:|---:|---:|---|---:|"]
    for item in record["shortlist"]:
        rule = Rule(**item)
        rows = record["validation"]["results"][rule.label]
        later = []
        end = "hidden"
        if final:
            later = final["final"]["results"].get(rule.label, [])
            end = f"{fmt(later[0]['sr'])} / {later[0]['closes']}" if later else "infeasible"
        sr = " / ".join(fmt(x["sr"]) for x in rows)
        closes = " / ".join(str(x["closes"]) for x in rows)
        fees = " / ".join(f"{x['costs']:.0f}" for x in rows)
        dd = max(x["drawdown_pct"] for x in rows)
        lines.append(f"| `{rule.label}` | {rationale(rule)} | {sr} | {closes} | {fees} | "
                     f"{dd:.2f} | {risks(rows + later)} | {end} |")
    lines.extend(["", "Record the choice, strongest objection and fallback in the private decision draft."])
    return lines


def report(record, final=None):
    chosen = [Rule(**x).label for x in record["shortlist"]]
    part = final["final"] if final else record["validation"]
    title = "Final historical check in frozen order" if final else "Validation before final check"
    lines = [f"# {title}", "", "Private offline simulations. No platform points or live orders.", "",
             f"{record['tested']} named variants tried. "
             f"{len(record['validation']['results']) + len(record['validation']['rejected'])} "
             f"validated. {record['horizon']} days per block. {record['draws']} timing draws.",
             "Frozen comparison list · " + ", ".join(chosen), "",
             "A star marks a frozen comparison. Review weaknesses before selecting a rule.",
             "Points use hypothetical fields " + ", ".join(f"({a}, {b})" for a, b in FIELDS) + ".",
             "Ranking uses the lowest validation block average across these fields. See RESEARCH.md.", ""]
    lines.extend(decision_lines(record, final))
    order = final["order"] if final else record["order"]
    for name, reason in sorted(part["rejected"].items()):
        lines.append(f"- Excluded {name} because {reason}")
    for i, dates in enumerate(part["blocks"]):
        lines.extend(["", f"## {dates[0]} through {dates[1]}", "",
                      "| Rule | Net % | SR [p10, p90] | Closes | Costs $ | DD % | Net % ex best | "
                      "Points by field | SR +0/+1/+2/+3 | SR 2× cost | Review |",
                      "|---|---:|---|---:|---:|---:|---:|---|---|---:|---|"])
        for key in order:
            if key not in part["results"]:
                continue
            r = part["results"][key][i]
            pts = " / ".join(map(fmt, r["points"]))
            stress = " / ".join(map(fmt, r["lag_sr"]))
            star = "★ " if key in chosen else ""
            lines.append(f"| {star}`{key}` | {r['net_pct']:.2f} | {fmt(r['sr'])} "
                         f"[{fmt(r['sr_p10'])}, {fmt(r['sr_p90'])}] | {r['closes']} | {r['costs']:.0f} "
                         f"| {r['drawdown_pct']:.2f} | {r['ex_best_pct']:.2f} | {pts} | {stress} | "
                         f"{fmt(r['double_cost_sr'])} | {risks([r])} |")
        lines.extend(["", "| Frozen rule | Orders | Long closes / net $ | Short closes / net $ | "
                      "Peak lots | Peak exposure % | Target dates |", "|---|---:|---:|---:|---:|---:|---:|"])
        for key in chosen:
            if key in part["results"]:
                r = part["results"][key][i]
                lines.append(f"| `{key}` | {r['orders']} | {r['long_count']} / {r['long_net']:.0f} | "
                             f"{r['closes'] - r['long_count']} / {r['short_net']:.0f} | {r['peak_lots']} "
                             f"| {r['exposure_pct']:.2f} | {r['target_days']} |")
    if not final:
        lines.extend(["", "## Discovery correlations of net hourly returns", ""])
        for pair in record["discovery"]["correlations"]:
            lines.append(f"- `{pair['first']}` and `{pair['second']}` · {fmt(pair['rho'])}")
        if part["same_plan"]:
            lines.extend(["", "## Identical validation orders", ""])
            for key, original in sorted(part["same_plan"].items()):
                lines.append(f"- `{key}` matched `{original}` in both blocks")
    lines.extend(["", "Loss of one trade can change the trade factor. Timing draws keep the same price path.",
                  "A dash marks undefined Sharpe. Doubled costs assume immediate fills. "
                  "Delay scenarios are separate from the timing distribution.", ""])
    return "\n".join(lines)


def save(path, text):
    with path.open("x", encoding="utf-8") as f:
        f.write(text)
    path.chmod(0o400)


def encode(obj):
    return json.dumps(obj, indent=2, allow_nan=False, sort_keys=True) + "\n"


def record_screen(folder, record):
    text = encode(record)
    sheet = report(record)
    folder.mkdir(mode=0o700, exist_ok=False, parents=True)
    save(folder / "screen.json", text)
    save(folder / "screen.sha256", hashlib.sha256(text.encode()).hexdigest())
    save(folder / "screen.md", sheet)


def record_final(folder, data):
    if (folder / "final.json").exists() or (folder / "final.md").exists():
        raise FileExistsError("Final already recorded. Preserve this result.")
    text = (folder / "screen.json").read_bytes()
    key = hashlib.sha256(text).hexdigest()
    if key != (folder / "screen.sha256").read_text().strip():
        raise ValueError("Screen changed. Preserve the original shortlist.")
    frozen = json.loads(text)
    result = reveal(data, frozen)
    result.update(screen_sha256=key, utc=datetime.now(timezone.utc).isoformat())
    sheet = report(frozen, result)
    save(folder / "final.json", encode(result))
    save(folder / "final.md", sheet)
    return frozen, result


def brief(record, final=None):
    part = final["final"] if final else record["validation"]
    print(f"{record['days']} days, post-history news count {record['pending_news']}, "
          f"{record['tested']} variants. Historical simulation only.")
    for item in record["shortlist"]:
        key = Rule(**item).label
        if key in part["rejected"]:
            print(key, "excluded", part["rejected"][key])
            continue
        rows = part["results"][key]
        print(key, " · ".join(f"SR {fmt(r['sr'])}, {r['closes']} closes" for r in rows),
              risks(rows))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    commands = p.add_subparsers(dest="action", required=True)
    commands.add_parser("demo", help="Original fixture with invented timing, no files written")
    for action in ("screen", "reveal"):
        sub = commands.add_parser(action)
        sub.add_argument("--history", required=True, type=Path)
        sub.add_argument("--out", required=True, type=Path)
        if action == "screen":
            sub.add_argument("--timing", required=True, type=Path)
            sub.add_argument("--horizon", type=int, default=HORIZON)
            sub.add_argument("--draws", type=int, default=DRAWS)
    args = p.parse_args()
    try:
        if args.action == "demo":
            data = fixture()
            record = screen(data, Timing((1,), (0, 0, 0, 1)), draws=5)
            print("Original synthetic demonstration, invented delays. Validation")
            brief(record)
            print("Final comparison in frozen order")
            brief(record, reveal(data, record))
            return
        data = read_history(args.history)
        if args.action == "screen":
            if args.out.exists():
                raise FileExistsError("Run directory exists. Use its existing report.")
            timing = Timing(**json.loads(args.timing.read_text()))
            record = screen(data, timing, args.horizon, args.draws)
            record["utc"] = datetime.now(timezone.utc).isoformat()
            record_screen(args.out, record)
            brief(record)
            print("Shortlist saved. Final block withheld.", args.out / "screen.md")
        else:
            record, result = record_final(args.out, data)
            brief(record, result)
            print("Recorded once. No reranking.", args.out / "final.md")
    except (OSError, ValueError, TypeError, KeyError) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    main()
