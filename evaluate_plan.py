"""Offline paired comparisons. No external model or uploaded source."""

import json
from pathlib import Path

from patchloop import repair
from report import markdown


def compare():
    results = []
    for name, issue in [
        ("duration", None),
        ("shop", "Fix shipping."),
        ("batches", None),
        ("cart", "Fix amount."),
        ("billing", "Fix invoice."),
    ]:
        root = Path("examples") / name
        task = issue or (root / "issue.txt").read_text(encoding="utf-8")
        row = {"example": name, "issue": task}
        for enabled in (False, True):
            trial = repair(
                root, task, team=True, plan=enabled, docker=False, attempts=3
            )
            row["planned" if enabled else "fixed"] = {
                "verdict": trial["verdict"],
                "rounds": len(trial["history"]),
                "steps": [
                    {
                        "status": h["status"],
                        "passed": h.get("passed"),
                        "regressions": len(h.get("regressions", [])),
                        "plan": h.get("plan"),
                    }
                    for h in trial["history"]
                ],
            }
            if enabled and name in ("duration", "shop"):
                Path(f"plan-{name}.md").write_text(
                    markdown(trial), encoding="utf-8", newline="\n"
                )
        results.append(row)
    return results


if __name__ == "__main__":
    results = compare()
    Path("plan-results.json").write_text(
        json.dumps(results, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    for row in results:
        print(
            row["example"],
            [(row[k]["verdict"], row[k]["rounds"]) for k in ("fixed", "planned")],
        )
