"""Compare different strategy clocks on ONE simulated account, offline only.

Discovery proposes event rules and at most one two-rule combination. No
observations from either validation window can create a new combination.
Validation sets the order once. Only those frozen comparisons reach reveal.
"""
import random
import statistics as stats
from dataclasses import asdict
from itertools import product
from math import sqrt

from . import fills, intraday, news_timing, opening, robustness, signals, stability
from .backtest import FIELDS, Infeasible, marks
from .history import HOURS

BANDS = ((9, 10), (11, 14), (15, 19), (9, 19))
HOLDS = (2, 3)


def pulse_slots(days, start, horizon, category, sign, lo, hi):
    """First matching eligible batch each date, after the opening snapshot.

    A late event can carry across the close. Reserve day and event support
    are identical for both expiries. Do not read later news to veto an entry.
    """
    if (not 0 <= start < start + horizon <= len(days) or (lo, hi) not in BANDS
            or sign not in (-1, 1)):
        raise ValueError("Check event study parameters")
    slots = []
    for i in range(1, horizon - 1):
        slot = min((e.slot for e in days[start+i].events if e.window == "intraday"
                    and e.category == category and e.sentiment == sign
                    and lo <= e.slot + 8 <= hi), default=None)
        if slot is not None:
            t = i * HOURS + slot
            if t + max(HOLDS) <= (horizon-1) * HOURS:
                slots.append(t)
    return tuple(slots)


def pulse_specs(days):
    topics = sorted({e.category for d in days for e in d.events
                     if e.window == "intraday" and e.slot > 0})
    for cat, sign, (lo, hi), side, length in product(topics, (-1, 1), BANDS, (-1, 1), HOLDS):
        root = f"event/{cat}/{sign:+d}/{lo}-{hi}/{side:+d}"
        yield dict(label=f"{root}/{length}h", kind="event", family="event",
                   category=cat, sign=sign, lo=lo, hi=hi, side=side, hold=length)


def prior_specs(rules, delayed):
    for rule in rules:
        yield dict(label=rule.label, kind="daily", family=signals.family(rule), rule=asdict(rule))
    if delayed:
        for mode in news_timing.MODES:
            yield dict(label=f"after/{mode}", kind="after", family="after", rule=dict(delayed, mode=mode))
    for side, length, hold in product((-1, 1), intraday.FILTERS, HOLDS):
        yield dict(label=f"reaction/{side:+d}/{length}/{hold}h", kind="reaction", family="reaction",
                   side=side, lookback=length, hold=hold)


def decisions(spec, days, features, start, h):
    """All strategies express changes in signed lots at executable quote indices."""
    kind = spec["kind"]
    if kind in ("pair", "cap"):
        legs = [decisions(x, days, features, start, h) for x in spec["legs"]]
        if kind == "cap" and any(abs(q) > 1 for leg in legs for q in leg.values()):
            raise Infeasible("One-lot comparison requires unit legs")
        net = fills.combine(*legs)
        return fills.split_size(net)[0] if kind == "cap" else net
    if kind == "custom":
        # Freeze each callback's changes once per block, including for its net control.
        key = (start, h)
        if key in spec.get("blocks", {}):
            return spec["blocks"][key]
        plan = dict(spec["plan"](days[:start+h], start))
        fills.split_size(plan)
        if plan and max(plan) > (h-1)*HOURS:
            raise ValueError("Custom rule must reserve the last day")
        if "blocks" in spec:
            spec["blocks"][key] = plan
        return plan
    if kind == "daily":
        plan = signals.Rule(**spec["rule"]).plan(features, start, start+h)
    elif kind == "opening":
        plan = opening.plan(days, start, start+h, **spec["rule"])
    elif kind == "after":
        plan = news_timing.DelayedRule(**spec["rule"]).plan(days, start, start+h)
    elif kind in ("event", "reaction"):
        if kind == "event":
            slots = pulse_slots(days, start, h, spec["category"], spec["sign"], spec["lo"], spec["hi"])
        else:
            slots = intraday.eligible_slots(days, start, h, spec["side"], spec["lookback"])
        plan = intraday.schedule(slots, spec["side"], spec["hold"]).items()
    else:
        raise ValueError("Unknown study type")
    return fills.changes(plan, h)


def capped(first, second):
    if first["label"] == second["label"]:
        raise ValueError("Expected distinct component names")
    return dict(label=f"cap({first['label']}, {second['label']})",
                kind="cap", family="cap", legs=[first, second])


def discovery_row(runs):
    scores = [r.sr if r.sr is not None else -11 for r in runs]
    profitable = sum(r.net_pct > 0 for r in runs)
    points = [stats.mean(r.scenarios()) for r in runs]
    # Avoid rejecting an infrequent strategy solely for missing eight closes.
    # Trade-count scaling is applied independently to every historical block.
    return dict(sr=[r.sr for r in runs], closes=[r.closes for r in runs],
                points=points, positive=profitable, blocks=len(runs),
                median_sr=stats.median(scores), peak=max(r.peak_lots for r in runs),
                supported=profitable * 3 >= 2 * len(runs) and sum(r.net_pct for r in runs) > 0
                and stats.median(r.closes for r in runs) >= 4)


def discovery_key(row):
    return (stats.median(row["points"]), stats.mean(row["points"]), row["positive"])


def discover(days, features, h, specs):
    """Use one bar of delay in discovery. At most two new event hypotheses."""
    blocks = [(i, marks(days[i:i+h])) for i in reversed(range(len(days)-h, 19, -h))]
    records, failures = {}, {}
    by_label = {s["label"]: s for s in [*specs, *pulse_specs(days)]}
    candidates = []

    def replay(spec):
        return [fills.fixed(p, decisions(spec, days, features, start, h), 1) for start, p in blocks]

    for name, spec in by_label.items():
        try:
            records[name] = discovery_row(replay(spec))
        except Infeasible as err:
            failures[name] = str(err)
            continue
        if spec["kind"] != "event":
            candidates.append(spec)

    ranked = sorted((name for name in records if records[name]["supported"]),
                    key=lambda name: discovery_key(records[name]), reverse=True)
    chosen = set()
    for name in ranked:
        spec = by_label[name]
        if spec["kind"] != "event" or spec["category"] in chosen:
            continue
        chosen.add(spec["category"])
        # Freeze direction and band. Compare both holds on exactly the same triggers.
        for k in HOLDS:
            other = name.rsplit("/", 1)[0] + f"/{k}h"
            if other in records:
                candidates.append(by_label[other])
        if len(chosen) == 2:
            break

    # One equal-lot challenger. Exclude already combined and variable-size
    # rules. No searching for a pair which happened to work on validation.
    allowed = {s["label"] for s in candidates}
    first = path = None
    links = []
    for name in ranked:
        item = by_label[name]
        if (name not in allowed or records[name]["peak"] != 1 or item["family"] == "blend"
                or (item["kind"] == "daily" and item["rule"]["exit"] == "staged")
                or (item["kind"] == "after" and item["rule"]["mode"] in ("eligible", "delayed"))):
            continue
        if first and first["family"] == item["family"]:
            continue
        returns = tuple(x for r in replay(item) for x in r.returns)
        if not first:
            first, path = item, returns
            continue
        rho = signals.correlation(path, returns)
        links.append(dict(a=first["label"], b=name, rho=rho))
        if rho is None or abs(rho) > .4:
            continue
        label = f"net({first['label']}, {name})"
        pair = dict(label=label, kind="pair", family="pair", legs=[first, item])
        try:
            records[label] = discovery_row(replay(pair))
            candidates.append(pair)
        except Infeasible as err:
            failures[label] = str(err)
        # Same two rules, with one lot total. No search for another mate.
        cap = capped(first, item)
        try:
            records[cap["label"]] = discovery_row(replay(cap))
            candidates.append(cap)
        except Infeasible as err:
            failures[cap["label"]] = str(err)
        break
    # The new weekday comparison never participates in choosing a pair.
    contrast = opening.discover(days)
    for spec in opening.controls(contrast):
        try:
            records[spec["label"]] = discovery_row(replay(spec))
            candidates.append(spec)
        except Infeasible as err:
            failures[spec["label"]] = str(err)
    return dict(rows=records, rejected=failures, correlations=links, opening=contrast,
                new_trials=sum(x["kind"] == "event" for x in by_label.values())), candidates


def assess(days, features, starts, h, specs, profile, n, seed, *, check_size=True):
    """Keep common draws per date. Reject the whole rule on an infeasible path."""
    rows, rejected, traces = {}, {}, {}
    windows = [(i, marks(days[i:i+h]), fills.draws(h, n, seed+i)) for i in starts]
    for spec in specs:
        key = spec["label"]
        scores, paths = [], []
        try:
            for start, prices, samples in windows:
                plan = decisions(spec, days, features, start, h)
                row, runs = fills.evaluate(prices, plan, profile, samples)
                if check_size and any(abs(v) > 1 for v in plan.values()):
                    try:
                        row["sizing"] = fills.sizing_check(prices, plan, profile, samples, runs)
                    except Infeasible as err:
                        row["sizing"] = dict(supported=False, reason=str(err))
                scores.append(row)
                paths.append(runs)
        except Infeasible as err:
            rejected[key] = str(err)
            continue
        rows[key], traces[key] = scores, paths
    return dict(rows=rows, rejected=rejected), traces


def resample(a, b, seed, reps=501):
    """Paired five-session bootstrap of fixed net hourly return paths.

    Match both the timing draw and the week in every comparison, keeping
    each validation window equally represented. No trades are stitched.
    """
    def moments(run):
        r = (0., *run.returns)  # restore the omitted opening interval solely for alignment
        return [(sum(r[i:i+60]), sum(x*x for x in r[i:i+60]), min(60, len(r)-i)-int(i == 0))
                for i in range(0, len(r), 60)]

    def sharpe(rows):
        total, ss, count = map(sum, zip(*rows))
        v = ss - total**2 / count
        if v <= 0 or count < 2:
            return None
        return max(-10, min(10, total/count * sqrt(252*HOURS*(count-1)/v)))

    groups = [[(moments(x), moments(y)) for x, y in zip(aa, bb, strict=True)]
              for aa, bb in zip(a, b, strict=True)]
    rng = random.Random(seed)
    deltas = []
    for _ in range(reps):
        left, right = [], []
        for g in groups:
            ma, mb = rng.choice(g)
            for _ in ma:
                j = rng.randrange(len(ma))
                left.append(ma[j])
                right.append(mb[j])
        x, y = sharpe(left), sharpe(right)
        if x is not None and y is not None:
            deltas.append(x-y)
    deltas.sort()
    out = dict(reps=reps, valid=len(deltas))
    if deltas:
        out.update(win=sum(x > 0 for x in deltas)/len(deltas),
                   p10=deltas[(len(deltas)-1)//10], median=stats.median(deltas),
                   p90=deltas[9*(len(deltas)-1)//10])
    return out


def search_stress(traces, seed, reps=999):
    """How often can the strongest candidate clear this score by chance?

    Flip whole five-day sums together across every validation candidate.
    Average over common timing draws first. This conditions on the shortlist
    and the paths. The symmetry assumption is a stress, not a p-value.
    """
    if type(reps) is not int or reps < 1:
        raise ValueError("Positive number of sign flips required")
    vectors = {}
    layout = None
    for name, blocks in traces.items():
        if not blocks or any(not runs for runs in blocks):
            raise ValueError("Missing validation draws")
        shape = tuple(len(runs[0].returns) for runs in blocks)
        if (layout is not None and layout != shape or
                any(len(r.returns) != size for runs, size in zip(blocks, shape) for r in runs)):
            raise ValueError("Expected aligned validation windows")
        layout = shape
        weeks = []
        for runs in blocks:
            # Each path omits the opening return. Align weeks on tick zero.
            span = 5 * HOURS
            for i in range(0, len(runs[0].returns)+1, span):
                weeks.append(stats.mean(sum(r.returns[max(0, i-1):i+span-1]) for r in runs))
        norm = sqrt(sum(v*v for v in weeks))
        if norm:
            vectors[name] = [v/norm for v in weeks]
    if not vectors:
        return dict(reps=reps, active=0, distinct=0, rows={})
    width = len(next(iter(vectors.values())))
    if any(len(v) != width for v in vectors.values()):
        raise ValueError("Expected aligned validation windows")
    actual = {k: sum(v) for k, v in vectors.items()}
    individual = dict.fromkeys(vectors, 0)
    peaks = []
    rng = random.Random(seed)
    for _ in range(reps):
        signs = [rng.choice((-1, 1)) for _ in range(width)]
        top = -float("inf")
        for k, v in vectors.items():
            score = sum(x*y for x, y in zip(signs, v))
            individual[k] += int(score >= actual[k])
            top = max(top, score)
        peaks.append(top)
    distinct = len({tuple(v) for v in vectors.values()})
    return dict(reps=reps, active=len(vectors), distinct=distinct, rows={
        k: dict(score=score, alone=(1+individual[k])/(reps+1),
                any_rule=(1+sum(x >= score for x in peaks))/(reps+1))
        for k, score in actual.items()})


def paired_review(left, right, seed):
    """One block. Same timing draws and benchmark assumptions for each pair.

    Points use intact runs, including the actual number of closes. Only the
    Sharpe sensitivity calculation resamples aligned groups of hourly returns.
    Positive gaps favor the existing lead. Neither statistic selects a rule.
    """
    if not left or len(left) != len(right):
        raise ValueError("Need equal nonempty timing samples")
    deltas, sr = [], []
    for a, b in zip(left, right, strict=True):
        if len(a.returns) != len(b.returns):
            raise ValueError("Unequal market horizons")
        deltas.append([round(x-y, 2) for x, y in zip(a.scenarios(), b.scenarios(), strict=True)])
        if a.sr is not None and b.sr is not None:
            sr.append(a.sr-b.sr)
    points = [round(stats.median(column), 2) for column in zip(*deltas)]
    median = stats.median(sr) if len(sr) == len(left) else None
    # Preserve signs before display formatting. A tie is not a reversal.
    flags = []
    if min(points) < 0 < max(points):
        flags.append("field changes winner")
    if median is not None and any(v * median < 0 for v in points):
        flags.append("points differ from Sharpe")
    if min(a.closes for a in [*left, *right]) < 8:
        flags.append("under 8")
    if median is None:
        flags.append("undefined Sharpe")
    path = resample([left], [right], seed)
    if path["valid"] < .95 * path["reps"]:
        flags.append("few defined resamples")
    elif path["p10"] <= 0 <= path["p90"]:
        flags.append("path can erase gap")
    return dict(points=points, median_sr=median, path=path, flags=flags,
                ties=[col.count(0) for col in zip(*deltas)], draws=len(left))


def timing_check(days, features, starts, specs, record, original):
    """Independent seed on locked candidates only. Never changes selection."""
    h = record["horizon"]
    test, traces = assess(days, features, starts, h, specs, fills.Fresh(**record["profile"]),
                          101, record["seed"] + 53981, check_size=False)
    lead = record["decision"]["lead"]
    gaps, comparisons = {}, {}
    rivals = {record["decision"].get(role) for role in ("challenger", "fallback")}
    if lead and lead in traces and lead in original["rows"]:
        for k in traces:
            if k == lead or k not in original["rows"]:
                continue
            windows = []
            for j, (a, b) in enumerate(zip(traces[lead], traces[k], strict=True)):
                if k in rivals:
                    comparisons.setdefault(k, []).append(
                        paired_review(a, b, record["seed"] + 90403 + starts[j]))
                delta = sorted(x.sr - y.sr for x, y in zip(a, b, strict=True)
                               if x.sr is not None and y.sr is not None)
                if (len(delta) != 101 or original["rows"][lead][j]["sr"] is None
                        or original["rows"][k][j]["sr"] is None):
                    windows.append(dict(undefined=True))
                    continue

                def difference(data):
                    return data["rows"][lead][j]["sr"] - data["rows"][k][j]["sr"]
                windows.append(dict(p10=delta[10], p90=delta[90], median=delta[50],
                                    win=sum(x > 0 for x in delta)/101,
                                    reversed=difference(original)*difference(test) < 0))
            gaps[k] = windows
    return dict(reps=101, seed=record["seed"] + 53981, gaps=gaps, comparisons=comparisons,
                rejected=test["rejected"], rows={k: [row["sr"] for row in rows]
                                                 for k, rows in test["rows"].items()})


def checks(row):
    """Report weaknesses explicitly. No unknown benchmark assumed official."""
    flags = []
    if not row.get("sizing", {}).get("supported", True):
        flags.append("review one-lot cap")
    if row["net_pct"] <= 0:
        flags.append("loss")
    elif row["ex_best_pct"] <= 0:
        flags.append("best trade essential")
    if row["closes"] < 8:
        flags.append("under 8")
    if (row["sr_p10"] or 0) <= 0:
        flags.append("timing risk")
    if (row["lag_sr"][2] or 0) <= 0:
        flags.append("2-bar loss")
    if (row["double_cost_sr"] or 0) <= 0:
        flags.append("cost risk")
    return flags


def key(rows):
    points = [stats.mean(r["points"]) for r in rows]
    return (min(points), stats.mean(points), min(r["sr_p10"] or 0 for r in rows),
            -sum(r["orders"] for r in rows))


def highest_average(lead, singles, rows):
    """Compare one already supported standalone with the same two windows."""
    if lead is None:
        return None

    def mean_sr(name):
        return stats.mean(r["sr"] for r in rows[name])

    def eligible(r):
        return (r["closes"] >= 8 and r["sr"] is not None
                and (r.get("peak_lots", 1) <= 1 or r.get("sizing", {}).get("supported", False)))

    candidates = (k for k in singles if k != lead and len(rows[k]) == 2
                  and all(eligible(r) for r in rows[k]))
    best = max(candidates, key=mean_sr, default=None)
    return best if best and mean_sr(best) > mean_sr(lead) else None


def _supported(early, validation):
    return early.get("supported", False) and all(
        r["net_pct"] > 0 and r["ex_best_pct"] > 0 and (r["sr_p10"] or 0) > 0
        for r in validation)


def select(discovery, validation, traces, specs, control, seed):
    """Separate a supported choice from a reference when evidence is weak."""
    rows = validation["rows"]
    by_name = {s["label"]: s for s in specs}
    order = sorted((k for k, v in rows.items() if by_name[k]["kind"] not in ("opening", "cap")
                    and any(r["closes"] for r in v)),
                   key=lambda k: key(rows[k]), reverse=True)
    supported = [k for k in order if _supported(discovery["rows"][k], rows[k])]
    # Older multi-rule composites remain diagnostics. Otherwise a composite
    # could be promoted as a standalone without the incremental benefit test.
    singles = [k for k in supported if by_name[k]["family"] not in ("pair", "blend")]
    pair = next((s for s in specs if s["kind"] == "pair"), None)
    lead = singles[0] if singles else None
    pair_test = {}
    if pair:
        name = pair["label"]
        legs = [s["label"] for s in pair["legs"]]
        pair_test = dict(label=name, legs=legs, accepted=False)
        if lead and name in supported and all(k in singles for k in legs):
            tests = {}
            for other in dict.fromkeys([lead, *legs]):
                delta = resample(traces[name], traces[other], seed)
                tests[other] = dict(delta=delta,
                    higher_floor=key(rows[name])[0] > key(rows[other])[0],
                    both_blocks=all(r["sr"] > s["sr"] for r, s in zip(rows[name], rows[other])))
            pair_test.update(tests=tests, accepted=all(
                t["higher_floor"] and t["both_blocks"] and t["delta"].get("win", 0) >= .75
                and t["delta"]["valid"] >= .95*t["delta"]["reps"] for t in tests.values()))
            if pair_test["accepted"]:
                lead = name
        else:
            pair_test["reason"] = "Insufficient standalone or combined support"

    # Control, fallback and exit comparisons are locked now. Never re-select
    # based on the reserve. A reference remains visible if all rules fail.
    fallback = next((k for k in singles if k != lead
                     and by_name[k]["family"] != by_name[lead]["family"]), None) if lead else None
    reference = next((k for k in order if by_name[k]["kind"] != "pair"), None)
    chosen = list(dict.fromkeys(k for k in [lead or reference, fallback, control]
                                if k and k in by_name))
    if pair_test.get("accepted"):
        chosen.extend(k for k in pair_test["legs"] if k not in chosen)
    challenger = highest_average(lead, singles, rows)
    if challenger and challenger not in chosen:
        chosen.append(challenger)
    for name in chosen[:]:
        spec = by_name[name]
        if spec["kind"] in ("event", "reaction"):
            other = name.rsplit("/", 1)[0] + ("/2h" if name.endswith("/3h") else "/3h")
            if other in by_name and other not in chosen:
                chosen.append(other)
        elif spec["kind"] == "daily" and spec["rule"]["exit"] != "signal":
            other = signals.Rule(**dict(spec["rule"], exit="signal")).label
            if other in by_name and other not in chosen:
                chosen.append(other)
        elif spec["kind"] == "after" and spec["rule"]["mode"] == "delayed":
            for other in ("after/equal", "after/eligible", "after/hit_only"):
                if other in by_name and other not in chosen:
                    chosen.append(other)
    # Add all eligible diagnostic controls after the original order is locked.
    chosen.extend(s["label"] for s in specs if s["kind"] == "opening")
    for spec in specs:
        if spec["kind"] == "cap":
            for item in [*spec["legs"], spec]:
                if item["label"] not in chosen:
                    chosen.append(item["label"])
    return dict(order=order, supported=supported, lead=lead, fallback=fallback, control=control,
                challenger=challenger,
                pair=pair_test, shortlist=[by_name[k] for k in chosen])


def signal_checks(days, features, starts, h, specs, rows, previous=None):
    """Evaluate only the frozen list and its explicit legs. Do not select on these results."""
    cases, components = {}, {}
    for spec in specs:
        name = spec["label"]
        if name not in rows:
            continue
        cases[name] = spec
        if spec["kind"] in ("pair", "cap"):
            components[name] = [leg["label"] for leg in spec["legs"]]
            for leg in spec["legs"]:
                cases.setdefault(leg["label"], leg)
        elif spec["kind"] == "opening" and spec["rule"]["mode"] == "both":
            components[name] = [x["label"] for x in specs if x["kind"] == "opening"
                                and x["rule"]["mode"] in ("hit", "absent")]
        elif spec["kind"] == "daily" and spec["rule"].get("other"):
            rule = signals.Rule(**spec["rule"])
            components[name] = []
            for key, side in [(rule.name, rule.side), (rule.other, rule.other_side)]:
                leg = signals.Rule(key, side)
                components[name].append(leg.label)
                cases.setdefault(leg.label, dict(label=leg.label, kind="daily", rule=asdict(leg)))
    result = {}
    prices = [marks(days[i:i+h]) for i in starts]
    for name, spec in cases.items():
        if previous is not None and name not in previous:
            continue
        blocks = list(previous[name]["windows"]) if previous is not None else []
        for j, (i, p) in enumerate(zip(starts, prices)):
            plan = decisions(spec, days, features, i, h)
            value = rows[name][j]["net_pct"] if name in rows else None
            blocks.append(stability.window(p, plan, i, simulated_pct=value))
        result[name] = dict(windows=blocks, review=stability.review(blocks),
                            components=components.get(name, []))
    return result


def personal_check(days, features, starts, record, primary):
    """Replay exactly the frozen shortlist. Only the delay distribution changes."""
    specs = record["decision"]["shortlist"]
    lead = record["decision"]["lead"]
    profile = fills.Fresh(**record["personal_profile"])
    alt, _ = assess(days, features, starts, record["horizon"], specs,
                    profile, record["n"], record["seed"], check_size=False)
    current, other = primary["rows"], alt["rows"]
    comparisons = {}
    for spec in specs:
        name = spec["label"]
        if name not in current or name not in other:
            continue
        results = []
        for i, (a,b) in enumerate(zip(current[name], other[name], strict=True)):
            flags = []
            if a["sr"] is None or b["sr"] is None:
                flags.append("undefined Sharpe")
            if (a["net_pct"] > 0) != (b["net_pct"] > 0):
                flags.append("profit sign changed")
            if name != lead and lead in current and lead in other:
                x, y = current[lead][i], other[lead][i]
                if None not in (x["sr"], y["sr"], a["sr"], b["sr"]):
                    if (x["sr"]-a["sr"])*(y["sr"]-b["sr"]) < 0:
                        flags.append("order vs lead reversed")
            results.append(dict(pooled=a["sr"], personal=b["sr"], flags=flags))
        comparisons[name] = results
    return dict(rows=comparisons, rejected=alt["rejected"])


def personal_table(record, final=None):
    if "personal_profile" not in record:
        return []
    sample = record["personal_profile"]
    lines = ["", "### How sensitive is the comparison to personal API timing?", "",
             f"Same rules and draws, with {len(sample['reusable'])} short-idle and "
             f"{len(sample['long_idle'])} long-idle personal observations. The pooled "
             "sample includes those observations. This is a sensitivity check. "
             "The rankings stay fixed.", "",
             "| Rule | Pooled → personal Sharpe by block | Review |", "|---|---|---|"]
    blocks = [("V", record["validation"])]
    if final is not None:
        blocks.append(("F", final))
    def fmt(x):
        return "—" if x is None else f"{x:.2f}"
    for spec in record["decision"]["shortlist"]:
        name = spec["label"]
        entries, warnings = [], []
        for label, part in blocks:
            sample = part["personal_check"]
            if name not in sample["rows"]:
                reason = sample["rejected"].get(name) or part["rejected"].get(name, "unavailable")
                warnings.append(f"{label} excluded ({reason})")
                continue
            for j, row in enumerate(sample["rows"][name], 1):
                entries.append(f"{label}{j} {fmt(row['pooled'])} → {fmt(row['personal'])}")
                warnings.extend(f"{label}{j} {flag}" for flag in row["flags"])
        lines.append(f"| {name} | {' / '.join(entries) or '—'} | {', '.join(warnings) or '—'} |")
    return lines


def _review(traces, decision, seed, stress=None):
    shortlist = decision["shortlist"]
    cap = next((s for s in shortlist if s["kind"] == "cap"), None)
    pair = (cap["label"], *(k["label"] for k in cap["legs"])) if cap else None
    return robustness.audit(traces, [s["label"] for s in shortlist], stress, pair=pair,
                            supported=decision["supported"], seed=seed, compare=paired_review)


def custom(earlier, record, plans, *, pair=None, profile=None):
    """Validate added rules alongside the complete original validation set.

    Each named callback receives (days_through_window, start) and returns
    {decision_index: target_lots}. Include losing variants. A supplied pair
    names two unit rules to compare against their capped net position.
    """
    h, seed = record["horizon"], record["seed"]
    original = record["specs"]
    existing = {s["label"] for s in original}
    if not plans or any(not isinstance(k, str) or not k.strip() or k in existing
                        or not callable(v) for k, v in plans.items()):
        raise ValueError("Need unique named candidate functions")
    added = {k: dict(label=k, kind="custom", plan=v, blocks={}) for k, v in plans.items()}
    if pair is not None:
        if len(pair) != 2 or not set(pair) <= added.keys():
            raise ValueError("Select two custom one-lot rules")
        cap = capped(*(added[k] for k in pair))
        if cap["label"] in existing | added.keys():
            raise ValueError("Duplicate combination name")
        added[cap["label"]] = cap
    starts = [len(earlier) - 2*h, len(earlier) - h]
    early = {}
    blocks = [(i, marks(earlier[i:i+h])) for i in reversed(range(starts[0]-h, 19, -h))]
    for k, spec in added.items():
        try:
            early[k] = discovery_row([fills.fixed(p, decisions(spec, earlier, {}, i, h), 1)
                                      for i, p in blocks])
        except Infeasible as err:
            early[k] = dict(rejected=str(err))
    profile = profile or fills.Fresh(**record["profile"])
    features = signals.build(earlier, **record["settings"])
    trial, traces = assess(earlier, features, starts, h, [*original, *added.values()],
                           profile, record["n"], seed)
    stress = search_stress(traces, seed+1)
    rows = {k: trial["rows"][k] for k in added if k in traces}
    supported = [k for k in rows if _supported(early[k], rows[k])]
    specs = list(added.values())
    report = _review(traces, dict(shortlist=specs, supported=supported), seed, stress)
    return dict(review=report, tested=[s["label"] for s in original]+list(added),
                rows=rows, discovery=early, supported=supported,
                stability=signal_checks(earlier, features, starts, h, specs, rows),
                rejected=trial["rejected"], profile=asdict(profile), starts=starts)


def screen(earlier, rules, settings, delayed, control, h, profile, n, seed, *, personal=None):
    cut = len(earlier) - 2*h
    training = earlier[:cut]
    discovery, specs = discover(training, signals.build(training, **settings), h,
                                list(prior_specs(rules, delayed)))
    features = signals.build(earlier, **settings)
    validation, traces = assess(earlier, features, [cut, cut+h], h,
                                specs, profile, n, seed)
    decision = select(discovery, validation, traces, specs, control, seed)
    stress = search_stress(traces, seed + 1)
    validation["review"] = _review(traces, decision, seed, stress)
    del traces
    record = dict(discovery=discovery, validation=validation, decision=decision,
                  specs=specs, profile=asdict(profile), settings=settings,
                  n=n, seed=seed, horizon=h, stress=stress)
    if personal is not None:
        record["personal_profile"] = asdict(personal)
        validation["personal_check"] = personal_check(earlier, features, [cut, cut+h], record, validation)
    validation["timing_check"] = timing_check(earlier, features, [cut, cut+h],
                                              decision["shortlist"], record, validation)
    validation["stability"] = signal_checks(earlier, features, [cut, cut+h], h,
                                            decision["shortlist"], validation["rows"])
    return record


def reveal(days, record):
    h = record["horizon"]
    features = signals.build(days, **record["settings"])
    specs = record["decision"]["shortlist"]
    scores, traces = assess(days, features, [len(days)-h], h, specs, fills.Fresh(**record["profile"]),
                            record["n"], record["seed"])
    scores["review"] = _review(traces, record["decision"], record["seed"] + len(days)-h)
    if "personal_profile" in record:
        scores["personal_check"] = personal_check(days, features, [len(days)-h], record, scores)
    scores["timing_check"] = timing_check(days, features, [len(days)-h], specs, record, scores)
    scores["stability"] = signal_checks(days, features, [len(days)-h], h, specs,
                                         scores["rows"], record["validation"]["stability"])
    return scores


def comparison_table(record, final=None):
    """Append separate evidence for the existing fallback and one challenger."""
    d = record["decision"]
    lead, alt = d["lead"], d.get("challenger")
    names = list(dict.fromkeys(k for k in (alt, d["fallback"]) if k))
    if not lead or not names:
        return []
    rows = record["validation"]["rows"]
    lines = ["", "### What could beat the lead?", ""]
    if alt:
        def stats_text(name):
            sr = [r["sr"] for r in rows[name]]
            return f"mean {stats.mean(sr):.2f}, lower block {min(sr):.2f}"
        lines.append(f"Across both validation blocks, **{alt}** had higher average Sharpe "
                     f"({stats_text(alt)}) than {lead} ({stats_text(lead)}). "
                     "This comparison was chosen before the reserved block. The ranking stays fixed.")
    else:
        lines.append("No eligible standalone beat the lead on average validation Sharpe. "
                     "The different-family fallback remains a comparison.")
    fields = " / ".join(f"[{lo}, {hi}]" for lo, hi in FIELDS)
    lines.extend(["", f"Lead minus alternative. Positive gaps favor {lead}. "
                  f"Point gaps use the median paired difference across 101 timing draws under {fields}. "
                  "These are illustrative field limits. Resampling five-day groups tests sensitivity "
                  "to the observed path. It cannot estimate a future win probability.", "",
                  "| Alternative | Block | Point gaps by field | Sharpe gap p10 to p90 | Defined | Review |",
                  "|---|---|---:|---:|---:|---|"])
    for label, block in (("V", record["validation"]), ("F", final)):
        if block is None:
            continue
        checks = block["timing_check"].get("comparisons", {})
        for name in names:
            if name not in checks:
                lines.append(f"| {name} | {label} | — | — | — | Comparison unavailable |")
            for i, row in enumerate(checks.get(name, []), 1):
                p = row["path"]
                span = f"{p['p10']:+.2f} to {p['p90']:+.2f}" if p["valid"] else "—"
                pts = " / ".join(f"{v:+.2f}" for v in row["points"])
                lines.append(f"| {name} | {label}{i} | {pts} | {span} | {p['valid']}/{p['reps']} | "
                             f"{', '.join(row['flags']) or '—'} |")
    return lines


def table(record, final=None):
    """Put the decision and its strongest objection ahead of the long tables."""
    def fmt(x):
        return "—" if x is None else f"{x:.2f}"

    d = record["decision"]
    pr = record["profile"]
    info = record["discovery"]
    title = ("Review " + d["lead"]) if d["lead"] else "No rule cleared the evidence checks"
    latest = final if final is not None else record["validation"]
    evidence = latest.get("stability", {})
    warnings = stability.warnings(evidence, d["lead"])
    data_review = record["validation"].get("review", {})
    flags = list(data_review.get("rows", {}).get(d["lead"], {}).get("flags", []))
    if final:
        flags += final.get("review", {}).get("rows", {}).get(d["lead"], {}).get("flags", [])
    warnings = ", ".join(dict.fromkeys(x for x in [warnings, *flags] if x))
    if final is not None and d["lead"] in latest["rejected"]:
        title = "Lead infeasible in the reserved check"
    elif warnings:
        other = d["fallback"] or "the simpler control"
        title = f"Check {d['lead']} against {other} before use ({warnings})"
    lines = ["## Fresh account checks across strategy types", "", f"**{title}.** "
             "The daily comparison below is a separate baseline.",
             "", f"{info['new_trials']} additional event variants in discovery. "
             f"{len(record['specs'])} plans tested in validation, including prior rules. "
             f"{record['n']} draws per block with {len(pr['reusable'])} short and "
             f"{len(pr['long_idle'])} long idle samples. "
             "Simulated pre-fill Sharpe starting at tick one. Final order fixed before reveal.", "",
             "| Rule | Positive early blocks | Validation SR | Timing p10 SR | Closes | Spread $ | Max DD % "
             "| Flags | Final SR / closes |",
             "|---|---:|---:|---:|---:|---:|---:|---|---:|"]
    data = record["validation"]
    for spec in d["shortlist"]:
        k = spec["label"]
        train = info["rows"][k]
        rows = data["rows"].get(k)
        if not rows:
            lines.append(f"| {k} | Excluded | {data['rejected'][k]} | | | | | | |")
            continue
        flags = set(f for r in rows for f in checks(r))
        if spec["kind"] in ("opening", "cap"):
            flags.add("diagnostic only")
        if not train["supported"]:
            flags.add("weak discovery")
        end = "hidden"
        if final:
            check = final["rows"].get(k)
            if check:
                row = check[0]
                end = f"{fmt(row['sr'])} / {row['closes']}"
                flags.update("final " + f for f in checks(row))
            else:
                end = "excluded"
        if k in evidence:
            flags.update(evidence[k]["review"]["flags"])
        sr = " / ".join(fmt(r["sr"]) for r in rows)
        floor = " / ".join(fmt(r["sr_p10"]) for r in rows)
        trades = " / ".join(str(r["closes"]) for r in rows)
        cost = " / ".join(str(round(r["costs"])) for r in rows)
        dd = max(r["worst_drawdown"] for r in rows)
        lines.append(f"| {k} | {train['positive']}/{train['blocks']} | {sr} | {floor} | {trades} | "
                     f"{cost} | {dd:.2f} | {', '.join(sorted(flags)) or '—'} | {end} |")
    lines.extend(["", f"Daily baseline · {d['control']}. "
                  f"Different-family alternative · {d['fallback'] or 'none supported'}."])
    if data_review:
        lines += ["", *robustness.table(data_review)]
    if final and "review" in final:
        lines += robustness.table(final["review"], reserved=True)
    lines.extend(opening.explain(info.get("opening")))
    lines.extend(opening.comparison(info.get("opening"), data, final))
    lines.extend(personal_table(record, final))
    lines.extend(stability.evidence_table(evidence, [s["label"] for s in d["shortlist"]]))
    lines.extend(comparison_table(record, final))
    sizes = []
    for label, block in [("V", data), ("F", final)]:
        if not block:
            continue
        for name, rows in sorted(block["rows"].items()):
            for i, row in enumerate(rows, 1):
                v = row.get("sizing")
                if not v:
                    continue
                if "reason" in v:
                    sizes.append(f"| {name} | {label}{i} | — | — | — | — | — | {v['reason']} |")
                    continue
                flag = "supported" if v["supported"] else "review cap"
                sizes.append(f"| {name} | {label}{i} | {v['episodes']} | {fmt(v['cap_sr'])} | "
                             f"{fmt(v['delta_sr'])} / {fmt(v['delta_p10'])} | "
                             f"{fmt(v['extra_net'])} | {fmt(v['ex_best'])} | {flag} |")
    if sizes:
        lines += ["", "### What extra lots contributed", "",
                  "Each continuous position above one lot counts once until reduced or reversed. "
                  "Median dollar gains use identical fill times and subtract the additional spread. "
                  "The paired Sharpe difference allows the cap to change order timing. Review one lot "
                  "if the median difference or incremental profit without its best episode is nonpositive. "
                  "V denotes validation and F the reserved check. This comparison leaves the order unchanged.", "",
                  "| Rule | Block | Extra episodes | Cap SR | Added SR median / p10 | Extra $ | Ex best $ | Size |",
                  "|---|---|---:|---:|---:|---:|---:|---|", *sizes]
    timing = (final if final is not None else data)["timing_check"]
    if timing["gaps"]:
        lines += ["", "### Independent timing check", "",
                  "101 additional paired draws per block. Lead minus comparison in Sharpe. "
                  "A range crossing zero means timing alone can change the order. "
                  "The last column flags a change in the order of median Sharpes between samples.", "",
                  "| Comparison | Block | Median gap | p10 to p90 | Lead ahead | Order flipped |",
                  "|---|---:|---:|---:|---:|---|"]
        for spec in d["shortlist"]:
            k = spec["label"]
            for i, row in enumerate(timing["gaps"].get(k, []), 1):
                if row.get("undefined"):
                    lines.append(f"| {k} | {i} | Undefined | — | — | — |")
                    continue
                lines.append(f"| {k} | {i} | {row['median']:+.2f} | "
                             f"{row['p10']:+.2f} to {row['p90']:+.2f} | {row['win']:.1%} | "
                             f"{'yes' if row['reversed'] else 'no'} |")
    for k, reason in sorted(timing["rejected"].items()):
        lines.append(f"- Extra timing test excluded {k} because {reason}.")
    p = d["pair"]
    if p:
        verdict = "Advanced" if p["accepted"] else "Rejected"
        lines.extend(["", f"{verdict} in validation · {p['label']}. {p.get('reason', '')}".rstrip()])
        for k, test in sorted(p.get("tests", {}).items()):
            delta = test["delta"]
            lines.append(f"- Versus {k}, fraction of paired five-day resamples with higher Sharpe "
                         f"{fmt(delta.get('win'))}. Higher in both blocks {test['both_blocks']}. "
                         f"Higher minimum scenario points {test['higher_floor']}.")
    else:
        lines.extend(["", "No eligible low-correlation pair in discovery."])
    lines += ["", "### Timing and cost stress", "",
              "The two validation rows per rule precede reveal. After reveal this table covers only "
              "the reserved block. Timing quantiles condition on one historical price path. "
              "Points are scenarios. Double costs use the same draws.", "",
              "| Rule | Net % | Net % ex best | SR +0 / +1 / +2 / +3 | 2× spread SR | "
              "Points by field | Long idle / waited / orders |",
              "|---|---:|---:|---:|---:|---:|---:|"]
    part = final if final is not None else data
    for spec in d["shortlist"]:
        k = spec["label"]
        for r in part["rows"].get(k, []):
            lags = " / ".join(map(fmt, r["lag_sr"]))
            pts = " / ".join(map(fmt, r["points"]))
            lines.append(f"| {k} | {r['net_pct']:+.3f} | {r['ex_best_pct']:+.3f} | {lags} | "
                         f"{fmt(r['double_cost_sr'])} | {pts} | "
                         f"{r['long_idle']} / {r['waited']} / {r['orders']} |")
    return lines + [""]
