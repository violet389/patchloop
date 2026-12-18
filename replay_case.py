"""Replay a frozen generated test and its corresponding candidate, without inference."""

import json
import subprocess
import tempfile
from pathlib import Path

from lite_full import checkout
from portfolio import digest
from reproduce import run
from transfer import paths


def replay(case):
    if (case["repo"], case["base"]) != (
        "sympy/sympy",
        "bdb49c4abfb35554a3c8ce761696ffff3bb837fe",
    ):
        raise ValueError("unexpected revision")
    files = paths(case["patch"])
    if (
        files != {"sympy/utilities/iterables.py"}
        or case["patch"].count("--- a/") != 1
        or case["patch"].count("+++ b/") != 1
    ):
        raise ValueError("unexpected patch scope")
    if any(
        digest(case[k].encode()) != case[k + "_sha256"] for k in ("script", "patch")
    ):
        raise ValueError("mismatched fixture")
    cache = Path("runs/replay")
    cache.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        root.chmod(0o755)
        checkout(cache, case["repo"], case["base"], root, True)

        def check():
            return [run(root, "sympy", case["script"], {})["state"] for _ in range(2)]

        red = check()
        subprocess.run(
            ["git", "apply", "--include=sympy/utilities/iterables.py", "-"],
            input=case["patch"].encode(),
            cwd=root,
            timeout=10,
            check=True,
        )
        green = check()
        if red != ["assertion"] * 2 or green != ["pass"] * 2:
            raise ValueError(f"non-reproducible outcome {red}, {green}")
        return {"instance": case["id"], "base_checks": red, "patched_checks": green}


if __name__ == "__main__":
    print(json.dumps(replay(json.loads(Path("results/replay-case.json").read_bytes()))))
