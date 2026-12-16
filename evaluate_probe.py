"""Compare ambiguous short issues using the existing team, without model calls."""

import json
from pathlib import Path

from patchloop import repair
from report import markdown


def experiment():
    rows = []
    for case in ("billing", "cart"):
        issue = {"billing": "Fix invoice.", "cart": "Fix amount."}[case]
        suite = Path("validation/billing") if case == "billing" else None
        variants = [(False, suite), (True, suite)]
        if case == "billing":
            variants.extend([(False, None), (True, None)])
        for probe, validation in variants:
            result = repair(
                Path("examples") / case,
                issue,
                docker=False,
                team=True,
                probe=probe,
                validation_dir=validation,
                attempts=10,
            )
            last = result["history"][-1]
            rows.append(
                {
                    "case": case,
                    "issue": issue,
                    "probe": probe,
                    "validation": bool(validation),
                    "rounds": len(result["history"]),
                    "outcome": result["verdict"],
                    "independent_passed": last.get("validation", {}).get("passed"),
                    "exportable": bool(result["diff"]),
                    "candidate": next(
                        (
                            line[1:].strip()
                            for line in result["diff"].splitlines()
                            if line.startswith("+ ")
                        ),
                        None,
                    ),
                    "first_probe": result["history"][0].get("probe"),
                }
            )
            if case == "billing" and probe:
                name = "probe-verified.md" if validation else "probe-question.md"
                Path(name).write_text(markdown(result), encoding="utf-8")
    return rows


if __name__ == "__main__":
    rows = experiment()
    Path("probe-results.json").write_text(
        json.dumps(rows, indent=2) + "\n", encoding="utf-8"
    )
    for r in rows:
        print(
            r["case"],
            r["probe"],
            r["validation"],
            r["rounds"],
            r["outcome"],
            r["candidate"],
        )
