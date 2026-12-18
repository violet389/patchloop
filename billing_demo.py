"""Rebuild the portable billing walk-through with real pytest results on trusted fixtures."""

import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from clarify import artifacts, compatible, generate, solve
from runner import run_tests

HERE = Path(__file__).resolve().parent


def verify(root, source, tests, diff):
    root.mkdir()
    (root / "billing.py").write_text(source, encoding="utf-8", newline="\n")
    (root / "test_confirmed.py").write_text(tests, encoding="utf-8")
    shutil.copyfile(HERE / "examples/billing/test_invoice.py", root / "test_invoice.py")
    subprocess.run(["git", "apply", "-"], input=diff.encode(), cwd=root, check=True)
    public = run_tests(root, False, suite="test_invoice.py")
    answered = run_tests(root, False, suite="test_confirmed.py")
    shutil.copyfile(
        HERE / "validation/billing/test_contract.py", root / "test_acceptance.py"
    )
    acceptance = run_tests(root, False, suite="test_acceptance.py")
    if (
        public["status"] != "pass"
        or answered["status"] != "pass"
        or acceptance["skipped"]
        or acceptance["status"] not in ("pass", "fail")
        or acceptance["passed"] + len(acceptance["failed"]) != 5
    ):
        raise ValueError("Incomplete verification")
    return acceptance["passed"]


def build():
    source = (HERE / "examples/billing/billing.py").read_text("utf-8")
    seed = [((5, 2, 5), 15)]
    first = solve(source, seed)
    prompt = first["questions"][0]
    result = {"input": prompt["args"], "choices": []}
    options = [c for c in generate(source) if compatible(c, seed)]
    # Follow each possible answer, including wrong ones. Acceptance is a separate step.
    with tempfile.TemporaryDirectory() as d:
        for idx, (code, y) in enumerate(zip(options, prompt["values"], strict=True)):

            def reply(x, values, answer=y):
                if values:
                    return answer
                return x[0] + x[1] * x[2]

            r = solve(source, seed, reply)
            check = r["questions"][-1]
            if r["status"] == "review" and code != r["candidate"]:
                raise ValueError("Unexpected candidate")
            # Diagnostic trials of rejected hypotheses never become downloadable patches.
            trial = solve(source, seed, reply, confirm=False)
            if trial["candidate"] != code:
                raise ValueError("Not a unique answer")
            diff, tests = artifacts("billing.py", source, trial)
            passed = verify(Path(d) / str(idx), source, tests, diff)
            row = dict(
                value=y,
                expression=code.split("return ")[-1].strip(),
                passed=passed,
                confirm_input=check["args"],
                status=r["status"],
            )
            if r["status"] == "review" and passed == 5:
                diff, tests = artifacts("billing.py", source, r)
                if verify(Path(d) / "export", source, tests, diff) != 5:
                    raise ValueError("Final patch failed")
                row.update(diff=diff, tests=tests, expected=check["answer"])
            result["choices"].append(row)
    if sum("diff" in row for row in result["choices"]) != 1:
        raise ValueError("No unique verified solution")
    return result


if __name__ == "__main__":
    report = build()
    raw = json.dumps(report, ensure_ascii=False, indent=2)
    html = (HERE / "demo.template.html").read_text("utf-8")
    (HERE / "results/billing.json").write_text(
        raw + "\n", encoding="utf-8", newline="\n"
    )
    (HERE / "demo.html").write_text(
        html.replace("/*DATA*/null", raw.replace("<", r"\u003c")),
        encoding="utf-8",
        newline="\n",
    )
    print([(c["value"], c["passed"], c["status"]) for c in report["choices"]])
