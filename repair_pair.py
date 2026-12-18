"""Run the paired repair loop on a disposable copy of a Python project."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from autonomous import chat
from explorer import Browser
from feedback import solve
from patchloop import snapshot
from runner import run_tests
from validation_gate import complete


def public_tests(root, changes):
    with TemporaryDirectory() as work:
        trial = Path(work) / "trial"
        snapshot(root, trial)
        for path, content in changes.items():
            (trial / path).write_bytes(content.encode())
        result = run_tests(trial, docker=True)
    if not complete(result):
        raise ValueError("incomplete public tests")
    passed, failed = result["passed_ids"], result["failed"]
    if len(set(passed + failed)) != len(passed) + len(failed):
        raise ValueError("ambiguous pytest node IDs")
    return {**dict.fromkeys(passed, "pass"), **dict.fromkeys(failed, "fail")}


def repair(project, issue, out, provider=None):
    if not project.is_dir() or project.is_symlink() or not issue.strip():
        raise ValueError("expected project and nonempty issue")
    out.mkdir(parents=True, exist_ok=False)
    with TemporaryDirectory() as work:
        root = Path(work) / "base"
        snapshot(project, root)
        diff, report = solve(
            root,
            Browser(root).texts,
            issue,
            lambda changes: public_tests(root, changes),
            provider,
        )
    (out / "evidence.json").write_bytes(json.dumps(report, indent=2).encode())
    if diff:
        (out / "candidate.patch").write_bytes(diff.encode())
    return report["selected"]


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("project", type=Path)
    p.add_argument("--issue", required=True, type=Path)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument(
        "--model",
        action="store_true",
        help="Use the loopback llama.cpp endpoint in addition to AST edits",
    )
    args = p.parse_args()
    result = repair(
        args.project,
        args.issue.read_text(encoding="utf8"),
        args.out,
        chat if args.model else None,
    )
    if not result:
        raise SystemExit("No coordinated fix passed. See evidence.json.")
    print(json.dumps(result))
