"""Compound hourly returns after entry at the end of H1.

An H3 exit includes H2 and H3. Deduct 20 bp on entry value once at exit.
"""

import csv
import math
from pathlib import Path
from statistics import mean


def net_bp(moves, exit_hour):
    """Return one net event outcome in bp, as a number. Valid exits are 2, 3, 4."""
    # Replace this line with a loop or math.prod.
    return None


def check():
    cases = [
        ((800, 40, 0, 0, 0), 2, 20.0, "The H1 jump was over before entry."),
        ((-900, 40, 0, 0, 0), 2, 20.0, "Changing H1 must leave the return unchanged."),
        ((10, 0, 0, 0, 0), 4, -20.0, "A flat hold pays only one round-trip cost."),
        ((0, 100, -100, 700, 0), 3, -21.0, "Compound growth factors. Stop at H3."),
        ((0, 0, 0, 45, -800), 4, 25.0, "Include H4, exclude H5."),
    ]
    for moves, hour, expected, feedback in cases:
        got = net_bp(moves, hour)
        if got is None:
            print("Open my_trade.py in a code editor and implement net_bp first.")
            print("For a worked solution, run this file with --solution.")
            return False
        if not math.isclose(float(got), expected, abs_tol=1e-7):
            print(f"Check {moves}, exit H{hour}. Expected {expected} bp, got {got}.")
            print(feedback)
            return False
    print("All five checks passed.")
    return True


def compare():
    with Path(__file__).with_name("history.csv").open(encoding="utf-8") as rows:
        data = list(csv.DictReader(rows))
    for h in (2, 3, 4):
        trades = [net_bp([int(row[f"h{i}_bp"]) for i in range(1, 6)], h) for row in data]
        print(f"Exit H{h}    all {mean(trades):+.2f} bp    last 40 {mean(trades[-40:]):+.2f} bp")
    print("Compare the last 40 means with menu option 2, rows A, B and C.")


if __name__ == "__main__":
    import sys

    if "--solution" in sys.argv:
        print(Path(__file__).with_name("solution.txt").read_text(encoding="utf-8"))
    elif check():
        compare()
