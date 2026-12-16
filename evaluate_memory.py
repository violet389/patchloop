"""Measure cold and warm attempts without reusing a developer's memory file."""

import json
import tempfile
from pathlib import Path

from patchloop import repair


def run():
    entries = []
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "edits.sqlite"
        for case in ("shop", "cart", "inventory"):
            src = Path("examples") / case
            issue = (src / "issue.txt").read_text(encoding="utf-8")
            for phase in ("cold", "warm"):
                result = repair(src, issue, memory=db, docker=False, attempts=10)
                entries.append(
                    {
                        "case": case,
                        "phase": phase,
                        "memory_hit": result["memory_hit"],
                        "rounds": len(result["history"]),
                        "outcome": result["verdict"],
                        "passed_ids": result["history"][-1]["passed_ids"],
                    }
                )
    return entries


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
