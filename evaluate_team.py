"""Paired offline runs, fixed attempts and no cache. Do not infer LLM performance."""

import json
from pathlib import Path

from patchloop import repair
from report import markdown


def run():
    rows = []
    for case, brief in [
        ("shop", False),
        ("cart", False),
        ("inventory", False),
        ("billing", False),
        ("billing", True),
    ]:
        source = Path("examples") / case
        issue = (
            "Fix invoice."
            if brief
            else (source / "issue.txt").read_text(encoding="utf-8")
        )
        row = {"case": case, "brief": brief, "issue": issue}
        for team in [False, True]:
            result = repair(
                source,
                issue,
                docker=False,
                attempts=10,
                team=team,
                validation_dir=Path("validation/billing")
                if case == "billing"
                else None,
            )
            history = result["history"]
            stats = {
                "verdict": result["verdict"],
                "rounds": len(history),
                "visible_passed": history[-1]["passed"],
                "independent_passed": history[-1].get("validation", {}).get("passed"),
            }
            if team:
                stats["first_ballot"] = history[0]["panel"]
                if case == "billing" and brief:
                    Path("team-review.md").write_text(
                        markdown(result), encoding="utf-8"
                    )
            row["team" if team else "single"] = stats
        rows.append(row)
        print(
            case,
            brief,
            row["single"]["rounds"],
            row["team"]["rounds"],
            row["team"]["verdict"],
            flush=True,
        )
    return rows


if __name__ == "__main__":
    Path("team-results.json").write_text(
        json.dumps(run(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
