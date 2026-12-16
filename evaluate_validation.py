"""Compare identical mutation searches with and without a second test suite."""

import json
from pathlib import Path

from patchloop import repair
from report import markdown

BILLING = Path("examples/billing")
CHECKS = Path("validation/billing")


def compare():
    issue = (BILLING / "issue.txt").read_text(encoding="utf-8")
    first = repair(BILLING, issue, docker=False)
    checked = repair(BILLING, issue, docker=False, validation_dir=CHECKS)
    initial = next(t for t in checked["history"] if "validation" in t)
    if initial["diff"] != first["diff"]:
        raise RuntimeError("Candidate order changed. Recheck the comparison.")

    def row(result, validation):
        return {
            "attempts": len(result["history"]),
            "verdict": result["verdict"],
            "candidate": next(
                line[1:].strip()
                for line in result["diff"].splitlines()
                if line.startswith("+ ")
            ),
            "visible_passed": result["history"][-1]["passed"],
            "independent_passed": validation["passed"],
            "independent_total": validation["required"],
        }

    return {
        "visible_only": row(first, initial["validation"]),
        "with_validation": row(checked, checked["history"][-1]["validation"]),
    }, markdown(checked)


if __name__ == "__main__":
    summary, report = compare()
    print(json.dumps(summary, indent=2))
    Path("validation-results.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8"
    )
    Path("billing-review.md").write_text(report, encoding="utf-8")
