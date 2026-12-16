"""One-shot vs iterative search on the included regression fixtures."""

import json
from pathlib import Path

from patchloop import repair


def evaluate():
    rows = []
    for case in ("shop", "cart"):
        project = Path("examples") / case
        issue = (project / "issue.txt").read_text()
        for limit in (1, 5):
            result = repair(project, issue, docker=False, attempts=limit)
            rows.append(
                dict(
                    case=case,
                    limit=limit,
                    verdict=result["verdict"],
                    calls=len(result["history"]),
                    seconds=result["seconds"],
                    tests_passed=result["history"][-1]["passed"],
                )
            )
    return rows


if __name__ == "__main__":
    print(json.dumps(evaluate(), indent=2))
