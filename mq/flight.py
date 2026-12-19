"""An offline, synthetic decision exercise. No platform, downloads or official slots."""

import csv
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from random import Random
from statistics import mean, stdev

from .scoring import Unspecified, full_path_sharpe, points

HOME = Path(__file__).resolve().parents[1] / "private" / "flight"
VERSION = "flight-1"
BP = Decimal("0.0001")
RULES = {
    "A": "All headlines, exit H2",
    "B": "All headlines, exit H3",
    "C": "All headlines, exit H4",
    "D": "Raised guidance only, exit H3",
    "F": "Stay flat",
}
EXITS = {"A": 2, "B": 3, "C": 4, "D": 3, "F": None}
FIELDS = [(-2, 3), (-5, 8)]


@dataclass(frozen=True)
class Event:
    raised: bool
    moves: tuple[int, ...]  # H1 through H5 in basis points


def events(holdout_seed=None):
    """Fixed synthetic sample. Calibrate only the 120 published training events."""
    history = holdout_seed is None
    rng = Random(271828 if history else holdout_seed)
    n = 120 if history else 10
    signs = [1, -1] * (n // 2)
    rng.shuffle(signs)
    columns = []
    for center, effect, noise in [(120, 8, 95), (35, 12, 76), (10, 17, 65),
                                  (-8, -5, 50), (0, 0, 45)]:
        column = [round(center + effect * s + rng.gauss(0, noise)) for s in signs]
        if history:
            offset, extra = divmod(n * center - sum(column), n)
            column = [x + offset + (i < extra) for i, x in enumerate(column)]
        columns.append(column)
    return [Event(s == 1, tuple(c[i] for c in columns)) for i, s in enumerate(signs)]


def save_csv(path, data):
    with path.open("x", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["day", "raised_guidance", *[f"h{i}_bp" for i in range(1, 6)]])
        for i, event in enumerate(data, 1):
            writer.writerow([i, int(event.raised), *event.moves])


@dataclass
class Run:
    marks: list[Decimal]
    trade_bp: list[Decimal]

    @property
    def sr(self):
        try:
            return full_path_sharpe(self.marks)
        except Unspecified:
            return None

    @property
    def net(self):
        return self.marks[-1] / self.marks[0] - 1


def simulate(data, rule, delay=0, cost_bp=20):
    """One possible round trip per 12-hour day. Full notional, cost at exit."""
    entry = 1 + delay
    if delay not in (0, 1):
        raise ValueError("Only base and one extra hour of latency are modeled")
    marks = [Decimal(1)]
    trades = []
    for item in data:
        start = marks[-1]
        exit_hour = EXITS[rule]
        if exit_hour is None or (rule == "D" and not item.raised):
            marks.extend([start] * 12)
            continue
        end = exit_hour + delay
        gross = Decimal(1)
        for h in range(1, 13):
            if entry < h <= end:
                gross *= 1 + BP * item.moves[h - 1]
            if h == end:
                gross -= cost_bp * BP
                trades.append((gross - 1) / BP)
            marks.append(start * gross)
    return Run(marks, trades)


def history_table():
    data = events()
    early, later = data[:80], data[80:]
    lines = [
        "HISTORY  |  120 invented days. First 80 for exploration, last 40 for comparison.",
        "Return columns are mean net bp per completed trade. Last 40 unless marked early.",
        "        early    later   trades   win %    SD   ex-best   +1 hr   30 bp    SR",
    ]
    for rule in "ABCD":
        base = simulate(later, rule)
        x = base.trade_bp
        other = sorted(x)[:-1]
        delayed = simulate(later, rule, delay=1)
        costly = simulate(later, rule, cost_bp=30)
        lines.append(f" {rule}   {mean(simulate(early, rule).trade_bp):+8.1f} {mean(x):+8.1f}"
                     f" {len(x):8} {100 * sum(t > 0 for t in x) / len(x):7.1f}"
                     f" {stdev(x):5.1f} {mean(other):+9.1f} {mean(delayed.trade_bp):+7.1f}"
                     f" {mean(costly.trade_bp):+7.1f} {base.sr:+6.2f}")
    lines.extend([
        " F    Flat throughout. Zero points, zero trades, undefined SR.",
        "SD = sample deviation in bp. Ex-best removes the single best completed trade.",
        "+1 hr moves BOTH fills one hour later. 30 bp raises the round-trip charge.",
        "SR uses hourly equity including all flat hours, capped at +/-10.",
        "The published 120-day averages already include days 81-120. Those days",
        "can inform selection. Only the separate ten days are held back for evaluation.",
    ])
    return "\n".join(lines)


BRIEF = """
FLIGHT  |  Synthetic news study. No internet, account, keys or real attempts.

Every day starts with one positive earnings headline. At publication you also
know whether management raised guidance. The 120 historical mean returns are
H1 +120, H2 +35, H3 +10 and H4 -8 bp. They are separate hourly returns.
100 bp = 1%. Earliest entry is the END of H1. Round trip costs 20 bp once.

First, on paper: approximate the net bp from exiting after H2, H3 or H4.
Which would you test? What would make you abandon it? Then check with [1].

Model: long the full starting equity for the day. Enter at the H1 close.
No leverage or lot constraints. A 12-hour day includes all flat hours.
The fee is deducted at exit against entry notional. H5 is for delay stress.
This drill uses invented assumptions. Do not apply them to the official client.
The new sample has ten days, exactly five with raised guidance. One position
per qualifying day. No overlapping signals. Aim to defend your choice.
"""

KEY = """
Approximate net per trade in bp, from an entry at the end of H1
 A    +35 - 20              = +15
 B    +35 + 10 - 20         = +25
 C    +35 + 10 - 8 - 20     = +17

The full H1 jump happened before entry. Compare the total earned during
the holding period to ONE round-trip cost. The extra hour from H2 to H3
adds 10 bp on average. We still need to examine dispersion and timing.

Exact method: for each event multiply the hourly growth factors you held,
subtract 1, convert to bp and subtract 20. Average those event results.
Multiplying the means misses the relationships between hours.

Scoring drill: with benchmarks -2 and 3, SR 2.5 and five closes yield
90.10 x 5/8 = 56.31 points. SR 1 and eight closes yield 60.40 points.
Moving only the lower benchmark to -1 reverses the preference, 54.77 versus
50.50. The field is unknown, so do not use these as forecasts.
"""


def choices():
    return "\n".join(f" {key}    {value}" for key, value in RULES.items())


def freeze(folder, answers, seed):
    """Write the decision and seed before producing any evaluation data."""
    record = {
        "version": VERSION, "utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "seed": seed, "entry": "end H1", "exit": EXITS[answers["pick"]],
        "rule": RULES[answers["pick"]], "round_trip_bp": 20, **answers,
    }
    path = folder / "decision.json"
    with path.open("x", encoding="utf-8") as out:
        json.dump(record, out, indent=2, ensure_ascii=False)
        out.write("\n")
    path.chmod(0o400)


def ask(label, allowed=None):
    while True:
        value = input(label + " > ").strip()
        if value.lower() == "/back":
            return None
        if allowed is not None:
            value = value.upper()
        if value and (allowed is None or value in allowed):
            return value
        print("Enter " + (" / ".join(allowed) if allowed else "a short answer") + " or /back.")


def decide(folder):
    if (folder / "decision.json").exists():
        print("Decision already frozen. Choose 4 to review the same ten days.")
        return
    print(choices())
    print("Short answers only. No credentials. Type /back to return before saving.")
    answers = {}
    for field, label in [
        ("pick", "Choose A, B, C, D or F"),
        ("hypothesis", "Why should it work? Give one historical number"),
        ("forecast", "Predict net direction and completed trades over ten days"),
        ("rejected", "Strongest alternative and why you rejected it"),
        ("falsifier", "Which observation would change your mind?"),
    ]:
        value = ask(label, RULES if field == "pick" else None)
        if value is None:
            return
        answers[field] = value
    print("\n".join(f"{k}  {v}" for k, v in answers.items()))
    if input("Type FREEZE to save this once, or Enter to cancel > ").strip().upper() == "FREEZE":
        freeze(folder, answers, Random().getrandbits(48))
        print("Saved decision.json. Choose 4 to reveal the ten new days.")


def review(folder):
    path = folder / "decision.json"
    if not path.exists():
        return "No decision saved. Choose 3 to commit your forecast before the reveal."
    record = json.loads(path.read_text(encoding="utf-8"))
    if record["version"] != VERSION:
        return "This decision needs its original drill version. Preserve the record."
    data = events(record["seed"])
    csv_path = folder / "ten_days.csv"
    if not csv_path.exists():
        save_csv(csv_path, data)
    lines = ["TEN NEW DAYS   |   synthetic, unscored   |   * marks your frozen choice",
             f"Your pick     {record['pick']}   {record['rule']}",
             f"Rationale     {record['hypothesis']}", f"Prediction    {record['forecast']}",
             f"Alternative   {record['rejected']}", f"Falsifier     {record['falsifier']}",
             "", "     Net return    SR    closes   pts [-2,3]   pts [-5,8]   net +1h"]
    for key in RULES:
        base = simulate(data, key)
        n, sr = len(base.trade_bp), base.sr
        p, q = [points(sr, n, *bounds) for bounds in FIELDS]
        sr_text = "n/a" if sr is None else f"{sr:+.2f}"
        late = simulate(data, key, delay=1)
        flag = "*" if key == record["pick"] else " "
        lines.append(f"{flag}{key}    {base.net:+9.2%} {sr_text:>6} {n:8} {p:12.2f} {q:12.2f}"
                     f" {late.net:+9.2%}")
    lines.extend([
        "", "Return compounds all ten days. SR uses 120 hourly returns. The final column",
        "shifts both fills one hour later. The two point columns use hypothetical",
        "benchmark ranges. Only the starred decision was made before the reveal.",
        "The remaining results are comparisons on the same path. One path is noisy.",
        "Read ten_days.csv to audit a trade. Use 5 to save your debrief.",
    ])
    text = "\n".join(lines)
    if not (folder / "review.txt").exists():
        (folder / "review.txt").write_text(text + "\n", encoding="utf-8")
    return text


def debrief(folder):
    path = folder / "lesson.txt"
    if path.exists():
        print(path.read_text(encoding="utf-8"))
        return
    if not (folder / "review.txt").exists():
        print("Review your outcome with 4 before writing the debrief.")
        return
    lines = [datetime.now(timezone.utc).isoformat(timespec="seconds") + "  |  synthetic drill"]
    for prompt in ["Which prediction held up or failed?", "What did you personally test or code?",
                   "One change for practice, and what ten days cannot establish?"]:
        answer = ask(prompt)
        if answer is None:
            return
        lines.extend((prompt, answer, ""))
    with path.open("x", encoding="utf-8") as output:
        output.write("\n".join(lines))
    print("Saved lesson.txt. You're done. Keep your original forecast intact.")


def prepare(folder):
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not (folder / "history.csv").exists():
        save_csv(folder / "history.csv", events())
    for name in ("my_trade.py", "solution.txt"):
        target = folder / name
        if not target.exists():
            template = Path(__file__).resolve().parents[1] / "training" / name
            with target.open("x", encoding="utf-8") as out:
                out.write(template.read_text(encoding="utf-8"))


def main(folder=HOME):
    prepare(folder)
    print(BRIEF)
    print(choices())
    print(f"\nLocal files   {folder}")
    while True:
        print("\n1  Check hand math    2  Compare history    3  Freeze decision")
        print("4  Reveal or review   5  Save debrief       Q  Quit and resume later")
        command = input("Choose > ").strip().lower()
        if command == "q":
            return
        if command == "1":
            print(KEY)
        elif command == "2":
            print(choices())
            print(history_table())
        elif command == "3":
            decide(folder)
        elif command == "4":
            print(review(folder))
        elif command == "5":
            debrief(folder)
        else:
            print("Enter 1 to 5 or Q.")


if __name__ == "__main__":
    try:
        main()
    except (EOFError, KeyboardInterrupt):
        print("\nStopped. Saved records stay on this Mac.")
