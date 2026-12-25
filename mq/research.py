"""Offline discovery, validation and one recorded final check per run directory."""

import argparse
import hashlib
import json
import random
from dataclasses import asdict, replace
from datetime import datetime, timezone
from pathlib import Path
from statistics import median

from . import (attribution, backtest, fills, history, intraday, news_timing, opening,
               robustness, scoring, selection, signals, stability)
from .backtest import FIELDS, Infeasible, Market, Timing, hourly_sharpe, marks, run, timing_summary
from .history import fixture, read_history
from .signals import (SCHEDULES, Rule, boundary_support, build, categories,
                      correlation, family, frequent_agreement)

CONTROL = Rule("streak3")
PAIR = Rule("streak3", other="sma20", weight=2)
SEED = 1731
DRAWS = 31
HORIZON = 170


def code_id():
    sha = hashlib.sha256()
    for name in (__file__, history.__file__, scoring.__file__, signals.__file__, backtest.__file__,
                 intraday.__file__, news_timing.__file__, fills.__file__, selection.__file__,
                 stability.__file__, opening.__file__, attribution.__file__, robustness.__file__):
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


def target_days(plan):
    return len({slot // history.HOURS for slot, target in plan if target})


def evaluate(rule, features, start, prices, samples):
    horizon = (len(prices) - 1) // history.HOURS
    plan = rule.plan(features, start, start + horizon)
    immediate = run(prices, plan)
    runs = [run(prices, plan, delay) for delay in samples]
    result = timing_summary(runs)
    # Same realized timing path, including the same opening delay, in every column.
    idx = result["sample_index"]
    before = run(prices, plan, samples[idx], before_fill=True)
    result["before_sr"] = before.sr
    result["before_first_tick_sr"] = hourly_sharpe(before.returns[1:])
    result["after_first_tick_sr"] = hourly_sharpe(runs[idx].returns[1:])
    result["lag_sr"] = [immediate.sr] + [run(prices, plan, lag).sr for lag in (1, 2, 3)]
    result["double_cost_sr"] = run(prices, plan, market=replace(Market(), cost_bp=5)).sr
    result["target_days"] = target_days(plan)
    return result


def discover(training, horizon, cats):
    """Study discovery only. Windows have independent initial capital and state."""
    support = frequent_agreement(training, cats)
    agreement = next(iter(support), "")
    balanced = boundary_support(training, cats)
    batch_cat = next(iter(balanced), "")
    features = build(training, cats, agreement, batch_cat)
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
                                   target_days=target_days(rule.plan(features, i, i + horizon)))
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
    daily = [r for r in viable if not r.noon and not r.paired and not r.batch]
    # Keep the discovery direction fixed for both versions.
    candidate = next((r for r in viable if r.batch), None)
    if candidate:
        selected.extend((candidate, candidate.counterpart()))
    for r in daily[:2] + [CONTROL]:
        selected.extend(replace(r, exit=x) for x in ("hold1", "hold2", "max2", "long", "short"))
    # Fix one ordinary daily leader and one agreement direction using discovery
    # only. Keep the one-lot control with every time-of-day experiment.
    schedule_bases = daily[:1] + [r for r in viable if r.paired][:1]
    for base in schedule_bases:
        selected.append(base)
        selected.extend(replace(base, exit=style) for style in SCHEDULES)
    candidates = [r for r in daily if median(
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
                  correlations=correlations, agreement=agreement, agreement_dates=support,
                  batch_category=batch_cat, batch_support=balanced,
                  schedule_bases=[r.label for r in schedule_bases])
    return list(dict.fromkeys(selected)), record


def compare(days, rules, starts, cats, timing, horizon, draws, agreement="", batch_category=""):
    features = build(days, cats, agreement, batch_category)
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


def finalists(distinct, active):
    """Keep the two distinct leaders and their exact unscaled controls.

    A control that happened to send the same validation orders as a different
    rule still needs its own name and features on the final block.
    """
    shortlist = list(distinct[:2])
    for rule in shortlist.copy():
        if rule.batch:
            control = rule.counterpart()
            if control in active and control not in shortlist:
                shortlist.append(control)
        if rule.exit in SCHEDULES:
            base = replace(rule, exit="signal")
            if base in active and base not in shortlist:
                shortlist.append(base)
    if CONTROL in distinct and CONTROL not in shortlist:
        shortlist.append(CONTROL)
    return shortlist


def delayed_checks(days, starts, horizon, timing, draws, selection):
    """Compare a single training-only news pattern outside the main ranking."""
    if selection is None or horizon < 4:
        return {}
    results = {mode: [] for mode in news_timing.MODES}
    for start in starts:
        prices = marks(days[start:start+horizon])
        samples = timing_draws(timing, horizon, draws, SEED+start)
        for mode in results:
            rule = news_timing.DelayedRule(**selection, mode=mode)
            try:
                row = evaluate(rule, days, start, prices, samples)
            except Infeasible as err:
                row = dict(rejected=str(err))
            results[mode].append(row)
    return results


def screen(data, timing, horizon=HORIZON, draws=DRAWS, *, fresh=None, personal=None):
    if personal is not None and fresh is None:
        raise ValueError("A personal timing comparison requires --fresh-pairs")
    if horizon < 3 or len(data.days) < horizon * 5 + 20:
        raise ValueError("Need 20 warmup days, two discovery blocks, two validations and one holdout")
    # Discard held-out observations before building or choosing any feature.
    earlier = data.days[:-horizon]
    cut = len(earlier) - 2 * horizon
    training = earlier[:cut]
    cats = categories(training)
    rules, discovery = discover(training, horizon, cats)
    agreement = discovery["agreement"]
    batch_cat = discovery["batch_category"]
    validation = compare(earlier, rules, [cut, cut + horizon], cats, timing, horizon, draws, agreement, batch_cat)
    valid = validation["results"]
    ordered = sorted((r for r in rules if r.label in valid),
                     key=lambda r: summary_key(valid[r.label]), reverse=True)
    active = [r for r in ordered if any(w["closes"] for w in valid[r.label])]
    if not active:
        raise ValueError("No feasible active candidates in later windows")
    # Compare actual changes of target over both validation blocks. Two
    # different explanations for the same orders are not independent evidence.
    features = build(earlier, cats, agreement, batch_cat)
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
    shortlist = finalists(list(distinct.values()), active)
    tried = set(discovery["results"]) | set(discovery["rejected"]) | {r.label for r in rules}
    reaction = intraday.compare(earlier, [cut, cut + horizon], horizon)
    discovery["timing_check"] = news_timing.discover(training)
    delayed = delayed_checks(earlier, [cut, cut+horizon], horizon, timing, draws,
                             discovery["timing_check"]["selected"])
    validation["stability"] = selection.signal_checks(
        earlier, features, [cut, cut+horizon], horizon,
        [dict(kind="daily", label=r.label, rule=asdict(r)) for r in shortlist], validation["results"])
    record = dict(version=11, code=code_id(), history=data.digest, days=len(data.days), delayed=delayed,
                intraday=reaction, extra_tests=2*len(reaction),
                pending_news=data.pending, horizon=horizon, draws=draws, seed=SEED,
                timing=asdict(timing), market=asdict(Market()), fields=FIELDS,
                categories=cats, tested=len(tried), discovery=discovery, validation=validation,
                order=[r.label for r in ordered], shortlist=[asdict(r) for r in shortlist])
    if fresh is not None:
        settings = dict(cats=cats, agreement=agreement, batch_category=batch_cat)
        record["fresh"] = selection.screen(earlier, rules, settings,
            discovery["timing_check"]["selected"], shortlist[0].label,
            horizon, fresh, draws, SEED, personal=personal)
    return record


def review_custom(data, frozen, plans, *, pair=None, profile=None):
    """Expose only the pre-reserve prefix to additional validation callbacks."""
    if data.digest != frozen["history"] or code_id() != frozen["code"]:
        raise ValueError("History or research code changed after screening")
    if "fresh" not in frozen or len(data.days) != frozen["days"]:
        raise ValueError("Expected the same full history and a fresh-check screen")
    return selection.custom(data.days[:-frozen["horizon"]], frozen["fresh"],
                            plans, pair=pair, profile=profile)


def reveal(data, frozen):
    if data.digest != frozen["history"] or code_id() != frozen["code"]:
        raise ValueError("History or research code changed after screening")
    h = frozen["horizon"]
    rules = [Rule(**x) for x in frozen["shortlist"]]
    check = compare(data.days, rules, [len(data.days) - h], frozen["categories"],
                    Timing(**frozen["timing"]), h, frozen["draws"], frozen["discovery"]["agreement"],
                    frozen["discovery"]["batch_category"])
    features = build(data.days, frozen["categories"], frozen["discovery"]["agreement"],
                     frozen["discovery"]["batch_category"])
    check["stability"] = selection.signal_checks(
        data.days, features, [len(data.days)-h], h,
        [dict(kind="daily", label=r.label, rule=asdict(r)) for r in rules],
        check["results"], frozen["validation"]["stability"])
    reaction = intraday.compare(data.days, [len(data.days) - h], h)
    after_close = frozen["discovery"]["timing_check"]["selected"]
    delayed = delayed_checks(data.days, [len(data.days)-h], h, Timing(**frozen["timing"]),
                             frozen["draws"], after_close)
    result = dict(final=check, order=[r.label for r in rules], intraday=reaction, delayed=delayed)
    if "fresh" in frozen:
        result["fresh"] = selection.reveal(data.days, frozen["fresh"])
    return result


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
             "boundary": "month-boundary pre-open event", "agree": "opening sentiment agreement",
             "batch": "boundary long on negative, short on valid absence",
             "explicit": "boundary long on negative, short only on positive without negative"}

    def describe(name, side):
        meaning = ideas[name.split(".")[0]]
        if name.startswith("open.present."):
            meaning = "opening event present"
        return ("invert " if side < 0 else "") + meaning

    desc = describe(rule.name, rule.side)
    if rule.other:
        return f"{rule.weight}× {desc} plus {describe(rule.other, rule.other_side)}"
    exit_note = {"morning": "08–14 only", "afternoon": "14–20 only", "staged": "one then two at 14",
                 "hold1": "one day", "hold2": "two days", "max2": "at most two days",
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


def timing_lines(discovery, results):
    check = discovery["timing_check"]
    selected = check["selected"]
    lines = ["", "## After-close news and a one-day wait", "",
             f"Examined {len(check['candidates'])} category and sentiment pairs on discovery dates. "
             f"{len(results)} extra replays per block. These checks do not change the ranking."]
    if not results:
        return lines + ["No delayed comparison met the support and timing criteria."]
    sentiment = "positive" if selected["sentiment"] > 0 else "negative"
    action = "long" if selected["direction"] > 0 else "short"
    lines.extend(["", f"An event is a single {sentiment} `{selected['category']}` item with strength "
                  f"at least {check['cutoff']:.2f} after Monday through Wednesday closes. The event side is "
                  f"{action}. The opposite side requires a usable batch with no such event.",
                  "Compare first eligibility with the following day on the same batches. "
                  "The eligible and delayed modes use two lots on the event side and one otherwise. "
                  "The remaining modes use one lot and the delayed entry. An incomplete batch can obscure a signal.",
                  "", "| Mode | Block | SR | Net % | Closes / orders | Costs $ | Max DD % | Net % ex best | SR +1 | SR 2× cost |",
                  "|---|---:|---:|---:|---|---:|---:|---:|---:|---:|"])
    for name in news_timing.MODES:
        for i, row in enumerate(results[name], 1):
            if "rejected" in row:
                lines.append(f"| {name} | {i} | Rejected | {row['rejected']} | | | | | | |")
            else:
                lines.append(f"| {name} | {i} | {fmt(row['sr'])} | {row['net_pct']:+.3f} | "
                             f"{row['closes']} / {row['orders']} | {row['costs']:.0f} | "
                             f"{row['drawdown_pct']:.2f} | {row['ex_best_pct']:+.3f} | "
                             f"{fmt(row['lag_sr'][1])} | {fmt(row['double_cost_sr'])} |")
    return lines


def report(record, final=None):
    chosen = [Rule(**x).label for x in record["shortlist"]]
    part = final["final"] if final else record["validation"]
    title = "Final historical check in frozen order" if final else "Validation before final check"
    lines = [f"# {title}", "", "Private offline simulations. No platform points or live orders.", "",
             f"Daily screen · {record['tested']} named variants tried. "
             f"{len(record['validation']['results']) + len(record['validation']['rejected'])} "
             f"validated. {record['horizon']} days per block. {record['draws']} timing draws.",
             "Frozen daily comparison list · " + ", ".join(chosen), "",
             "A star marks a frozen comparison. Review weaknesses before selecting a rule.",
             "Points use hypothetical fields " + ", ".join(f"({a}, {b})" for a, b in FIELDS) + ".",
             "Ranking uses the lowest validation block average across these fields. See RESEARCH.md.", ""]
    if "fresh" in record:
        lines.extend(selection.table(record["fresh"], final["fresh"] if final else None))
    lines.extend(decision_lines(record, final))
    lines.extend(stability.evidence_table(part.get("stability", {}), chosen,
                                          title="Daily baseline signal deterioration"))
    info = record["discovery"]
    if info.get("batch_category"):
        cat = info["batch_category"]
        split = info["batch_support"][cat]
        lines.extend(["", f"Boundary comparison for `{cat}` · {split['negative']} eligible dates with a "
                      f"negative item and {split['other']} without one. Of the latter, {split['explicit']} had "
                      "a positive item. The two rules differ only on absence. Counts cannot prove "
                      "a batch is complete. Both skip the opening snapshot."])
    if info.get("agreement"):
        name = info["agreement"]
        dates = info["agreement_dates"][name]
        lines.extend(["", f"Most frequent agreement in discovery · `{name}` on {dates} dates. "
                      "One pair chosen by frequency. Day one flat for this family."])
    if info.get("schedule_bases") and not final:
        lines.extend(["", "## Same signal, different hours and size", "",
                      "Compare the two validation windows in order. The daily rule is held at one lot "
                      "while active. Morning and afternoon split at 14:00. Staged means one then two.",
                      "", "| Rule | SR | Closes | Total orders | Total cost $ | Worst DD % | Review |",
                      "|---|---:|---:|---:|---:|---:|---|"])
        for base in info["schedule_bases"]:
            for key in [base] + [base + "/" + x for x in SCHEDULES]:
                if key not in part["results"]:
                    continue
                rows = part["results"][key]
                sr = " / ".join(fmt(r["sr"]) for r in rows)
                count = " / ".join(str(r["closes"]) for r in rows)
                orders = sum(r["orders"] for r in rows)
                cost = sum(r["costs"] for r in rows)
                dd = max(r["drawdown_pct"] for r in rows)
                lines.append(f"| `{key}` | {sr} | {count} | {orders} | {cost:.0f} | {dd:.2f} | {risks(rows)} |")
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
        if info.get("schedule_bases") is not None:
            lines.extend(["", "Sharpe sensitivity on the same timing draw. The first column uses the default marks. "
                          "The other columns test when the balance is sampled. Starting at the first tick "
                          "removes the initial return from the calculation.", "",
                          "| Rule | After fill, full | Before fill, full | After fill, first tick | Before fill, first tick |",
                          "|---|---:|---:|---:|---:|"])
            for key in chosen:
                if key in part["results"]:
                    r = part["results"][key][i]
                    numbers = " | ".join("—" if r[x] is None else f"{r[x]:.4f}"
                                         for x in ("sr", "before_sr", "after_first_tick_sr", "before_first_tick_sr"))
                    lines.append(f"| `{key}` | {numbers} |")
    if not final:
        lines.extend(["", "## Discovery correlations of net hourly returns", ""])
        for pair in record["discovery"]["correlations"]:
            lines.append(f"- `{pair['first']}` and `{pair['second']}` · {fmt(pair['rho'])}")
        if part["same_plan"]:
            lines.extend(["", "## Identical validation orders", ""])
            for key, original in sorted(part["same_plan"].items()):
                lines.append(f"- `{key}` matched `{original}` in both blocks")
    source = final if final else record
    if "intraday" in source:
        lines.extend(intraday.table(source["intraday"]))
    if "delayed" in source:
        lines.extend(timing_lines(record["discovery"], source["delayed"]))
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
    if "fresh" in record:
        decision = record["fresh"]["decision"]
        fresh = record["fresh"]
        print("Fresh checks ·", decision["lead"] or "No supported lead",
              "· alternative", decision["fallback"] or "none",
              "·", fresh["discovery"]["new_trials"], "new event variants tried")
        tested = final["fresh"] if final else fresh["validation"]
        audit = tested.get("review", {})
        if audit.get("pair"):
            print("One-lot comparison ·", ", ".join(audit["pair"]["flags"]) or "clear in these blocks")
        opening_info = fresh["discovery"].get("opening")
        if opening_info:
            print("Weekday opening contrasts ·", opening_info["tested"], "checked ·",
                  opening_info["selected"] or "none advanced")
        if decision.get("challenger"):
            print("Higher average validation Sharpe ·", decision["challenger"],
                  "· comparison only")
        for name, cases in sorted(tested["timing_check"].get("comparisons", {}).items()):
            issues = sorted({flag for r in cases for flag in r["flags"]})
            if issues:
                print("Lead vs", name, "·", ", ".join(issues))
        for spec in decision["shortlist"]:
            name = spec["label"]
            rows = tested["rows"].get(name, [])
            print(name, " · ".join(f"SR {fmt(r['sr'])}, {r['closes']} closes" for r in rows)
                  or tested["rejected"].get(name, "unavailable"))
            personal = tested.get("personal_check", {})
            if name in personal.get("rejected", {}):
                print("  Personal timing excluded ·", personal["rejected"][name])
            for i, check in enumerate(personal.get("rows", {}).get(name, []), 1):
                if check["flags"]:
                    print("  Personal timing block", i, "·", ", ".join(check["flags"]))
            warning = stability.warnings(tested.get("stability", {}), name)
            issues = audit.get("rows", {}).get(name, {}).get("flags", [])
            warning = ", ".join(x for x in [warning, *issues] if x)
            if warning:
                print("  Review before use ·", warning)
        print("Separate daily comparison")
    print(f"{record['days']} days, post-history news count {record['pending_news']}, "
          f"{record['tested']} variants plus {record.get('extra_tests',0)} intraday checks. Historical simulation only.")
    if "timing_check" in record["discovery"]:
        timing = record["discovery"]["timing_check"]
        print(len(timing["candidates"]), "after-close pairs and", len(record["delayed"]),
              "timing controls per block.", timing["selected"] or "No pair selected.")
    for item in record["shortlist"]:
        key = Rule(**item).label
        if key in part["rejected"]:
            print(key, "excluded", part["rejected"][key])
            continue
        rows = part["results"][key]
        print(key, " · ".join(f"SR {fmt(r['sr'])}, {r['closes']} closes" for r in rows),
              risks(rows))
        warning = stability.warnings(part.get("stability", {}), key)
        if warning:
            print("  Review before use ·", warning)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    commands = p.add_subparsers(dest="action", required=True)
    demo = commands.add_parser("demo", help="Original fixture with invented timing, no files written")
    demo.add_argument("--fresh", action="store_true", help="Plant a delayed intraday response")
    for action in ("screen", "reveal"):
        sub = commands.add_parser(action)
        sub.add_argument("--history", required=True, type=Path)
        sub.add_argument("--out", required=True, type=Path)
        if action == "screen":
            sub.add_argument("--timing", required=True, type=Path)
            sub.add_argument("--fresh-pairs", type=Path,
                             help="Additional cross-strategy evaluation using paired idle samples")
            sub.add_argument("--personal-pairs", type=Path,
                             help="Sensitivity check on the frozen shortlist with personal timings")
            sub.add_argument("--horizon", type=int, default=HORIZON)
            sub.add_argument("--draws", type=int, default=DRAWS)
    args = p.parse_args()
    try:
        if args.action == "demo":
            data = history.response_fixture() if args.fresh else fixture()
            if args.fresh:
                profile = fills.Fresh(((0, 740), (1, 790), (1, 820), (1, 950)), ((2, 1300),))
                record = screen(data, Timing((2,), (0, 1, 1, 1)), draws=5, fresh=profile)
            else:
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
            fresh = fills.Fresh(**json.loads(args.fresh_pairs.read_text())) if args.fresh_pairs else None
            personal = (fills.Fresh(**json.loads(args.personal_pairs.read_text()))
                        if args.personal_pairs else None)
            record = screen(data, timing, args.horizon, args.draws, fresh=fresh, personal=personal)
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
