"""Local decision snapshots. Only the action and attempt label go on the command line."""

import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "private"
ATTEMPTS = ("practice", *(f"c{i:02}" for i in range(1, 15)))
# C01–C08 already have debriefs and reviews filed under the next slot.
FOLLOW_UP = ATTEMPTS[9:]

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

IMPROVEMENTS = """# Post-challenge review
Codex completes this offline. Keep platform readings separate from estimates.

- Forecast, outcome, evidence gaps and largest avoidable loss | ___
- Matched control, strongest alternative and evidence against a change | ___
- Execution, risk, data quality and scoring checks | ___
- Change tested, measured effect, regression tests and decision | ___
- Remaining uncertainty and recommendation for the next decision | ___
"""

BEFORE = """# Decision before live
Use short phrases. No links, keys, raw headlines or client dumps.
In the later check, include signal warnings for the rule and its legs, the one-lot comparison and the effect on your choice. Mark missing evidence as unknown.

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


def _state(folder: Path) -> str:
    """Read only the local end marker. It does not certify a flat position."""
    if (folder / "improved.md").is_file():
        return "reviewed"
    if (folder / "result.md").is_file():
        return "pending"
    # The runner uses UTC timestamps in filenames. An interrupted or partial
    # newer log must never inherit an earlier completion.
    latest = max(folder.glob("live-*.jsonl"), default=None)
    if latest is not None:
        try:
            with latest.open("rb") as stream:
                size = stream.seek(0, 2)
                stream.seek(max(0, size - 4096))
                tail = stream.read()
            if tail.endswith(b"\n"):
                event = json.loads(tail.splitlines()[-1])
                if isinstance(event, dict) and event.get("kind") == "finished":
                    return "pending"
        except (OSError, ValueError):
            pass
        return "defer"
    if any((folder / path).exists() for path in
           ("muniquant_qualifier_history", "study", "frozen.md")):
        return "defer"
    return "idle"


def _push_confirmed(folder: Path) -> bool:
    """A local receipt follows verification of the commit on private main."""
    receipt = folder / "pushed.sha"
    if not receipt.is_file():
        return False
    return re.fullmatch(rb"[0-9a-f]{40}\n?", receipt.read_bytes()) is not None


def review_queue(root: Path = ROOT) -> tuple[str, list[str]]:
    """Return only slot names and status, never log data. No side effects."""
    states = {slot: _state(root / slot) for slot in FOLLOW_UP}
    if "defer" in states.values():
        return "DEFER", []
    due = [slot for slot, state in states.items() if state == "pending"]
    if due:
        return "PENDING", due
    unsent = [slot for slot, state in states.items()
              if state == "reviewed" and not _push_confirmed(root / slot)]
    if unsent:
        return "SYNC", unsent
    return ("DONE" if all(s == "reviewed" for s in states.values()) else "IDLE"), []


def journal(action: str, attempt: str, root: Path = ROOT) -> Path:
    if attempt not in ATTEMPTS or action not in ("new", "review", "freeze", "finish", "improve"):
        raise ValueError("Use new, review, freeze, finish or improve with a valid slot")
    folder = root / attempt
    if action == "new":
        root.mkdir(mode=0o700, exist_ok=True)
        folder.mkdir(mode=0o700)  # never reuse a one-shot slot
        (folder / "review.md").write_text(REVIEW, encoding="utf-8")
        (folder / "before.md").write_text(BEFORE, encoding="utf-8")
        (folder / "after.md").write_text(AFTER, encoding="utf-8")
        if attempt in FOLLOW_UP:
            (folder / "improvements.md").write_text(IMPROVEMENTS, encoding="utf-8")
        return folder / "before.md"

    if action == "improve":
        if attempt not in FOLLOW_UP:
            raise ValueError("Earlier rounds are already recorded")
        if (folder / "improved.md").exists():
            raise FileExistsError("Review already saved")
        status, due = review_queue(root)
        if status != "PENDING" or attempt not in due:
            raise ValueError("No completed round ready for offline review")
    if action == "finish" and not (folder / "frozen.md").exists():
        raise ValueError("No frozen decision. Record a missing forecast honestly in the ledger.")
    source, template, dest = {
        "review": ("review.md", REVIEW, "reviewed.md"),
        "improve": ("improvements.md", IMPROVEMENTS, "improved.md"),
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
    parser.add_argument("action", choices=("new", "review", "freeze", "finish", "pending", "improve"))
    parser.add_argument("attempt", nargs="?", choices=ATTEMPTS)
    args = parser.parse_args()
    if args.action == "pending":
        if args.attempt is not None:
            parser.error("pending checks all remaining slots")
        status, due = review_queue()
        print(status, *due)
        return
    if args.attempt is None:
        parser.error("Supply an attempt")
    try:
        print(journal(args.action, args.attempt))
    except FileExistsError:
        parser.error("Already exists. Preserve the original and note any deviation separately.")
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
