"""Keep independent acceptance tests out of localization, generation and logs."""

import shutil
from pathlib import Path

from runner import run_tests
from strategy import verify_results

SUITE = "independent_validation"


def check_paths(source, tests, docker):
    if tests is None:
        return
    repo = Path(__file__).resolve().parent
    source = source.resolve()
    tests = tests.resolve()
    if not docker and (
        source != repo / "examples" / "billing"
        or tests != repo / "validation" / "billing"
    ):
        raise ValueError("Local validation is limited to the bundled billing pair")
    if (
        not tests.is_dir()
        or source.is_relative_to(tests)
        or tests.is_relative_to(source)
    ):
        raise ValueError(
            "Use a separate validation directory outside the input project"
        )
    if (source / SUITE).exists():
        raise ValueError("Reserved validation directory already exists")


def run_suite(root, candidate, tests, docker):
    # The public snapshot never contains this directory. The validation tree
    # exists only for the duration of a separate pytest process.
    work = root / "verify"
    try:
        shutil.copytree(candidate, work)
        shutil.copytree(tests, work / SUITE)
        return run_tests(work, docker, suite=SUITE)
    finally:
        if work.exists():
            shutil.rmtree(work)


def complete(result):
    return (
        result["status"] in {"pass", "fail"}
        and result["passed"] == len(result["passed_ids"])
        and not result.get("skipped", False)
        and bool(result["passed_ids"] or result["failed"])
    )


def assess(before, after):
    accepted = complete(after) and verify_results(before, after)
    # Do not propagate individual test names, traces, or assertion contents.
    return {
        "accepted": accepted,
        "passed": after["passed"],
        "failed": len(after["failed"]),
        "required": len(before["failed"]) + len(before["passed_ids"]),
        "status": after["status"],
    }
