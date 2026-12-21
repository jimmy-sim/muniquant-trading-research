"""Local decision snapshots. Only the action and attempt label go on the command line."""

import argparse
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "private"
ATTEMPTS = ("practice", *(f"c{i:02}" for i in range(1, 15)))

REVIEW = """# Between attempts · Codex review
Complete this independently before recommending Start. Use sanitized evidence.
If a clock is already running, protect the timed attempt and record any omissions.

- Earlier results, forecasts and surprises | ___
- Same-signal control, strongest alternative and evidence against a change | ___
- Execution, fills, cost, scoring, risk and operator issues | ___
- Edits made, tests run and effects measured | ___
- Changes deferred or rejected and why | ___
- Remaining uncertainties and next decision for Jimmy | ___
"""

BEFORE = """# Decision before live
Use short phrases. No links, keys, raw headlines or client dumps.

- Source (History ID or digest, range, rows, clock, expected live UTC) | ___
- Jimmy's hypothesis and what would falsify it | ___
- Later check (split, variants tried, net result, delay stress) | ___
- Selected rule (version, exact nonsecret settings, entry, exit, size) | ___
- Prediction (net direction, eligible closes, main risk) | ___
- Best alternative, evidence for it and reason rejected | ___
- Fallback version/settings, trigger and intervention limits | ___
"""

AFTER = """# Debrief
Record missing evidence as unknown. Keep official points in the qualifier ledger.

- Live UTC, deployed version, deviations and reason | ___
- Platform return, full-path SR, completed trades and source | ___
- Local reconstruction, gaps, first action, lots, costs, rejects and close | ___
- Prediction vs outcome, likely explanation and what remains unknown | ___
- One change for next time, scope and minutes lost | ___
- Jimmy designed / coded / checked / operated, assistance received | ___
"""


def journal(action: str, attempt: str, root: Path = ROOT) -> Path:
    if attempt not in ATTEMPTS or action not in ("new", "review", "freeze", "finish"):
        raise ValueError("Use new, review, freeze or finish with practice or c01 through c14")
    folder = root / attempt
    if action == "new":
        root.mkdir(mode=0o700, exist_ok=True)
        folder.mkdir(mode=0o700)  # never reuse a one-shot slot
        (folder / "review.md").write_text(REVIEW, encoding="utf-8")
        (folder / "before.md").write_text(BEFORE, encoding="utf-8")
        (folder / "after.md").write_text(AFTER, encoding="utf-8")
        return folder / "before.md"

    if action == "finish" and not (folder / "frozen.md").exists():
        raise ValueError("No frozen decision. Record a missing forecast honestly in the ledger.")
    source, template, dest = {
        "review": ("review.md", REVIEW, "reviewed.md"),
        "freeze": ("before.md", BEFORE, "frozen.md"),
        "finish": ("after.md", AFTER, "result.md"),
    }[action]
    draft = folder / source
    body = draft.read_text(encoding="utf-8")
    for line in template.splitlines():
        if line.startswith("- "):
            prefix = line.split("___")[0]
            answers = [s[len(prefix):].strip() for s in body.splitlines() if s.startswith(prefix)]
            if len(answers) != 1 or not answers[0] or "___" in answers[0]:
                raise ValueError(f"Fill in the line starting {prefix}")
    if "://" in body or "-----BEGIN " in body:
        raise ValueError("Remove links and credentials before saving")
    target = folder / dest
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with target.open("x", encoding="utf-8") as file:
        file.write(f"{attempt} · {action} · {now}\n\n{body}")
    target.chmod(0o400)
    return target


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("new", "review", "freeze", "finish"))
    parser.add_argument("attempt", choices=ATTEMPTS)
    args = parser.parse_args()
    try:
        print(journal(args.action, args.attempt))
    except FileExistsError:
        parser.error("Already exists. Preserve the original and note any deviation separately.")
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
