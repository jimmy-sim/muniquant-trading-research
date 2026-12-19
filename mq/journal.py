"""Local decision snapshots. Only the action and attempt label go on the command line."""

import argparse
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "private"
ATTEMPTS = ("practice", *(f"c{i:02}" for i in range(1, 15)))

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
    if attempt not in ATTEMPTS or action not in ("new", "freeze", "finish"):
        raise ValueError("Use new, freeze or finish with practice or c01 through c14")
    folder = root / attempt
    if action == "new":
        root.mkdir(mode=0o700, exist_ok=True)
        folder.mkdir(mode=0o700)  # never reuse a one-shot slot
        (folder / "before.md").write_text(BEFORE, encoding="utf-8")
        (folder / "after.md").write_text(AFTER, encoding="utf-8")
        return folder / "before.md"

    before = action == "freeze"
    if not before and not (folder / "frozen.md").exists():
        raise ValueError("No frozen decision. Record a missing forecast honestly in the ledger.")
    draft = folder / ("before.md" if before else "after.md")
    template = BEFORE if before else AFTER
    body = draft.read_text(encoding="utf-8")
    for line in template.splitlines():
        if line.startswith("- "):
            prefix = line.split("___")[0]
            answers = [s[len(prefix):].strip() for s in body.splitlines() if s.startswith(prefix)]
            if len(answers) != 1 or not answers[0] or "___" in answers[0]:
                raise ValueError(f"Fill in the line starting {prefix}")
    if "://" in body or "-----BEGIN " in body:
        raise ValueError("Remove links and credentials before saving")
    target = folder / ("frozen.md" if before else "result.md")
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with target.open("x", encoding="utf-8") as file:
        file.write(f"{attempt} · {action} · {now}\n\n{body}")
    target.chmod(0o400)
    return target


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("new", "freeze", "finish"))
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
