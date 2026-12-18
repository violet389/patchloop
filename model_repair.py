"""Local loopback model, Docker reproducers and an optional independent pytest gate."""

import argparse
import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import cooperative
import induction
from ablate_submission import split
from autonomous import chat
from changes import source
from feedback import assess
from patchloop import snapshot
from portfolio import digest
from repair_pair import public_tests
from transfer import paths


def check_scope(diff, changed, before, test):
    """Report public-test sufficiency without changing the frozen candidate."""
    results = {}
    if len(changed) == 2:
        for section in split(diff):
            (key,) = paths(section)
            try:
                result = assess(before, test({key: changed[key]}))
            except ValueError:
                results[key] = {"status": "inconclusive"}
                continue
            results[key] = {
                "sha256": digest(section.encode()),
                "status": "sufficient" if not result["failing"] else "insufficient",
                "failing": result["failing"],
            }
    return results


def repair(
    project, issue, package, out, *, paired=False, pytest_gate=False, provider=chat
):
    if not project.is_dir() or project.is_symlink() or not issue.strip():
        raise ValueError("missing project or issue")
    if not package.isidentifier() or package in sys.stdlib_module_names:
        raise ValueError("expected a non-stdlib Python import")
    if not (
        (project / (package + ".py")).is_file()
        or (project / package / "__init__.py").is_file()
    ):
        raise ValueError("select a module or package in the project root")
    out.mkdir(exist_ok=False, parents=True)
    engine = cooperative.solve if paired else induction.solve
    with TemporaryDirectory() as tmp:
        base = Path(tmp) / "base"
        snapshot(project, base)
        root = Path(tmp) / "source"
        root.mkdir()
        for module in base.rglob("*.py"):
            path = module.relative_to(base).as_posix()
            try:
                source(base, path)
            except ValueError:
                continue
            dest = root / path
            dest.parent.mkdir(exist_ok=True, parents=True)
            dest.write_bytes((base / path).read_bytes())
        diff, report = engine(root, issue, package, provider=provider, local=True)
        report["acceptance"] = "not_run"
        experiments = report.get("experiments", [report])
        for idx, exp in enumerate(experiments):
            if exp["probes"]:
                (out / f"probe-{idx}.py.txt").write_bytes(
                    exp["probes"][-1]["script"].encode()
                )
        if diff:
            (out / "candidate.patch").write_bytes(diff.encode())
            if pytest_gate:
                before = public_tests(base, {})
                subprocess.run(
                    ["git", "apply", "--whitespace=nowarn", "-"],
                    cwd=root,
                    input=diff.encode(),
                    check=True,
                    timeout=15,
                )
                changed = {p: source(root, p) for p in paths(diff)}
                result = assess(before, public_tests(base, changed))
                report["pytest"] = result
                accepted = bool(result["fixed"]) and not result["failing"]
                report["acceptance"] = "accepted" if accepted else "rejected"
                if accepted:
                    scope = check_scope(
                        diff, changed, before, lambda subset: public_tests(base, subset)
                    )
                    report["scope"] = scope
                    sufficient = [
                        key for key, r in scope.items() if r["status"] == "sufficient"
                    ]
                    chosen = diff
                    if len(sufficient) == 1:
                        chosen = next(
                            part for part in split(diff) if sufficient[0] in paths(part)
                        )
                    report["accepted_sha256"] = digest(chosen.encode())
                    (out / "accepted.patch").write_bytes(chosen.encode())
    (out / "report.json").write_bytes(json.dumps(report, indent=2).encode())
    return report


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("project", type=Path)
    p.add_argument("--issue", type=Path, required=True)
    p.add_argument("--package", required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--paired", action="store_true")
    p.add_argument("--pytest-gate", action="store_true")
    args = p.parse_args()
    trace = repair(
        args.project,
        args.issue.read_text(encoding="utf8"),
        args.package,
        args.out,
        paired=args.paired,
        pytest_gate=args.pytest_gate,
    )
    print(json.dumps({k: trace[k] for k in ("selected", "acceptance")}))
    if not trace["selected"] or trace["acceptance"] == "rejected":
        raise SystemExit(1)
