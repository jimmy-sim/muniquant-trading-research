"""One more round when eleven scores already count. All benchmarks are scenarios."""
from statistics import mean

from .backtest import FIELDS

CUTOFFS = (0, 40, 60, 80)


def gains(runs):
    """Mean extra points by field and cutoff. Score each draw before averaging."""
    if not runs:
        raise ValueError("Need at least one replay")
    # Run.scenarios applies the activity factor and rounds to cents exactly once.
    scores = [run.scenarios() for run in runs]
    return [[mean(max(0, round(p * 100) - 100 * c) for p in field) / 100
             for c in CUTOFFS] for field in zip(*scores, strict=True)]


def comparison(blocks, profile="pool"):
    """Give both validation blocks equal weight. Never fill in an infeasible case."""
    if len(blocks) != 2 or blocks[0].keys() != blocks[1].keys():
        raise ValueError("Supply the same candidates in both validation blocks")
    result = {}
    for name in blocks[0]:
        grids = [b[name]["cases"][profile].get("gains") for b in blocks]
        if None in grids:
            result[name] = None
        else:
            result[name] = [[mean(pair) for pair in zip(*rows, strict=True)]
                            for rows in zip(*grids, strict=True)]
    return result


def table(blocks, profile="pool"):
    """Show point sensitivity without picking a winner or assuming a field distribution."""
    rows = comparison(blocks, profile)
    if not rows:
        return []
    lines = [f"\nValidation only · {profile} · mean extra points for one attempt",
             "Hypothetical 11th scores " + " / ".join(map(str, CUTOFFS)) +
             " · 0 shows all points. Reassess after each attempt."]
    for name, grid in rows.items():
        if grid is None:
            lines.append(f"{name} · unavailable")
            continue
        cells = [f"[{lo},{hi}] " + " / ".join(f"{x:.2f}" for x in row)
                 for (lo, hi), row in zip(FIELDS, grid, strict=True)]
        lines.append(" · ".join([name, *cells]))
    return lines
