"""Summarize the rounded platform figures in my challenge log, excluding practice."""

from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
import re
from statistics import median


@dataclass(frozen=True)
class Round:
    number: int
    title: str
    return_pct: Decimal
    sharpe: Decimal
    trades: int


def read_log(text):
    """Require one result per numbered section. Missing scores are never zero."""
    rows = []
    for section in ("\n" + text).split("\n## ")[1:]:
        title, _, body = section.partition("\n")
        if not title.startswith("Challenge "):
            continue
        prefix, sep, label = title.partition(" · ")
        number = len(rows) + 1
        if prefix != f"Challenge {number}" or not sep or not label.strip() or number > 14:
            raise ValueError(f"Expected challenge {number} in order, up to 14")
        results = [line for line in body.splitlines() if line.startswith("**Return ")]
        pattern = r"\*\*Return ([+-]?\d+\.\d+)% · Sharpe ([+-]?\d+\.\d+) · (\d+) trades\*\*"
        match = re.fullmatch(pattern, results[0]) if len(results) == 1 else None
        if not match or abs(Decimal(match[2])) > 10:
            raise ValueError(f"Check the displayed result for challenge {number}")
        rows.append(Round(number, label, Decimal(match[1]), Decimal(match[2]), int(match[3])))
    if not rows:
        raise ValueError("No scored rounds found")
    return rows


def report(rows):
    """Each round starts fresh. A median Sharpe is descriptive, never a team score."""
    return (
        f"Positive at display precision {sum(r.return_pct > 0 for r in rows)}/{len(rows)}\n"
        f"Completed trades {sum(r.trades for r in rows)}\n"
        f"Rounds with at least eight trades {sum(r.trades >= 8 for r in rows)}/{len(rows)}\n"
        f"Median round Sharpe {median(r.sharpe for r in rows):.3f}\n"
        "All played rounds included. Best-eleven points require the final field results."
    )


if __name__ == "__main__":
    path = Path(__file__).resolve().parents[1] / "CHALLENGELOG.md"
    print(report(read_log(path.read_text(encoding="utf-8"))))
