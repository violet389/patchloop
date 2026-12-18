import ast
import json
import os
from pathlib import Path
from unittest.mock import patch

import pytest

import cooperative
import induction
import model_repair
import native_replay
import reproduce
from blind_batch import select
from changes import Edit, Proposal, review
from merge_predictions import combine
from portfolio import digest, freeze
from probe_audit import checkouts, compare


@pytest.mark.skipif(
    os.getenv("PATCHLOOP_REPRO_CI") != "1", reason="two Docker images required"
)
def test_isolated_cli(tmp_path):
    example = Path("examples/paired")
    script = "from public import render\nassert render(42, None) == '<span>42</span>'\n"
    impl = """def render(number, tag=None):
    if tag is None:
        return '<span>{}</span>'.format(number)
    return '<span data-tag="{}">{}</span>'.format(tag, number)
"""
    other = "def render(number, tag=None):\n    return _render(number, tag)\n"

    def stub(prompt, context, *args):
        if "full corrected" in prompt:
            answer = (
                impl if "Rewrite only this function in markup.py" in context else other
            )
        elif "regression script" in prompt:
            answer = script
        else:
            answer = "Honor absent tags across the public entry and markup."
        return answer, {"prompt_tokens": 1, "completion_tokens": 1}

    dest = tmp_path / "evidence"
    report = model_repair.repair(
        example,
        (example / "issue.txt").read_text(),
        "public",
        dest,
        paired=True,
        pytest_gate=True,
        provider=stub,
    )
    assert report["acceptance"] == "accepted"
    assert report["experiments"][0]["probe_status"] == "repeatable_assertion"
    assert len(report["pytest"]["fixed"]) == 2
    assert (dest / "accepted.patch").read_bytes() == (
        dest / "candidate.patch"
    ).read_bytes()


def project(root):
    for name in ("alpha.py", "beta.py"):
        (root / name).write_bytes(b"def compute(x):\n    return x\n")


def test_named_extension_is_opt_in_and_cannot_change_other_arguments(tmp_path):
    old = "def encode(data):\n    return data\n"
    (tmp_path / "codec.py").write_bytes(old.encode())
    fn = ast.parse(old).body[0]
    allowed = native_replay.extension("Add a codec parameter to package.encode().", fn)
    assert allowed == ("encode", "codec")

    def edit(args):
        after = old.replace("encode(data)", f"encode({args})")
        return Proposal("native", (Edit("codec.py", old, after),))

    review(tmp_path, edit("data, codec=None"), appended_parameter=allowed)
    for args in [
        "item, codec=None",
        "data, other=None",
        "data, codec=True",
        "data, codec",
    ]:
        with pytest.raises(ValueError):
            review(tmp_path, edit(args), appended_parameter=allowed)
    with pytest.raises(ValueError):
        review(tmp_path, edit("data, codec=None"))


def test_native_replay_rejects_unstable_green(tmp_path):
    project(tmp_path)
    trace = {
        "plan": "fix compute",
        "read": [["alpha.py", 1, 2]],
        "probes": [{"script": SCRIPT, "sha256": digest(SCRIPT.encode())}],
    }
    replies = [
        '{"index":"0"}',
        "def compute(x):\n    return x+1\n",
        "def compute(x):\n    return x+2\n",
    ]
    verdicts = iter([RED, GREEN, RED, RED])
    assert not native_replay.attempt(
        tmp_path,
        "compute",
        trace,
        "sympy",
        provider(replies),
        lambda *args: next(verdicts),
    )[0]
    verdicts = iter([RED, GREEN, GREEN])
    assert native_replay.attempt(
        tmp_path,
        "compute",
        trace,
        "sympy",
        provider(replies),
        lambda *args: next(verdicts),
    )[0]


def test_public_gate_exposes_redundant_half(tmp_path):
    project(tmp_path)
    diff, _ = induction.solve(
        tmp_path,
        "fix compute",
        "sympy",
        provider([SCRIPT, PLAN, JOINT]),
        lambda s, d: GREEN if len(d) == 2 else RED,
    )

    def run_single(changes):
        return {"existing": "pass", "new": "pass" if "alpha.py" in changes else "fail"}

    scope = model_repair.check_scope(
        diff,
        {"alpha.py": "x", "beta.py": "y"},
        {"existing": "pass", "new": "fail"},
        run_single,
    )
    assert scope["alpha.py"]["status"] == "sufficient"
    assert scope["beta.py"]["status"] == "insufficient"


def provider(items):
    replies = iter(items)

    def reply(*args):
        return next(replies), {"prompt_tokens": 4, "completion_tokens": 2}

    return reply


SCRIPT = "from sympy import compute\nassert compute(2) == 3\n"
PLAN = '{"primary":"0","partner":"1","plan":"update both"}'
JOINT = json.dumps(
    {
        "edits": [
            {"site": "A2", "code": "return x+1"},
            {"site": "B2", "code": "return x+1"},
        ]
    }
)
RED = {
    "state": "assertion",
    "exception": "AssertionError",
    "line": 2,
    "calls": [["alpha.py", [1, "compute"]]],
}
GREEN = {"state": "pass"}


def test_model_only_coordinated_fix(tmp_path):
    project(tmp_path)

    def execute(script, changes):
        assert script == SCRIPT
        return GREEN if len(changes) == 2 else RED

    with patch("feedback.synthesize", side_effect=AssertionError):
        diff, trace = induction.solve(
            tmp_path, "fix compute", "sympy", provider([SCRIPT, PLAN, JOINT]), execute
        )
    assert diff.count("+++ b/") == 2
    assert trace["selected"] == digest(diff.encode())
    assert [t["red_green"] for t in trace["trials"]] == [True, False, False]
    assert (tmp_path / "alpha.py").read_text().endswith("return x\n")


def test_prefer_one_file_if_equivalent(tmp_path):
    project(tmp_path)
    diff, _ = induction.solve(
        tmp_path,
        "fix compute",
        "sympy",
        provider([SCRIPT, PLAN, JOINT]),
        lambda script, changes: GREEN if changes else RED,
    )
    assert diff.count("+++ b/") == 1


def test_regression_abstains_and_unstable_failure_is_not_reproduction(tmp_path):
    project(tmp_path)
    diff, trace = induction.solve(
        tmp_path,
        "fix compute",
        "sympy",
        provider([SCRIPT, PLAN, JOINT, JOINT]),
        lambda script, changes: RED if changes else GREEN,
    )
    assert not diff and trace["selected"] is None
    calls = iter([RED, GREEN, RED, GREEN])
    report = {"probes": []}
    reproduce.generate(
        "sympy", "x", "", lambda *args: SCRIPT, lambda *args: next(calls), report
    )
    assert report["probe_status"] != "repeatable_assertion"


def test_generated_test_guard_and_restoration(tmp_path):
    project(tmp_path)
    for attack in [
        "import os\n",
        "open('file')\n",
        "eval('1')\n",
        "from sympy.tests import t\n",
    ]:
        with pytest.raises(ValueError):
            reproduce.validate(attack + SCRIPT, "sympy")
    with pytest.raises(ValueError):
        reproduce.validate("from sympy import Symbol\nassert False", "sympy")

    def fail(cmd, **kwargs):
        assert (
            "--network=none" in cmd and "--read-only" in cmd and "--cap-drop=ALL" in cmd
        )
        assert "changed" in (tmp_path / "alpha.py").read_text()
        raise OSError("container unavailable")

    with patch("reproduce.subprocess.run", side_effect=fail), pytest.raises(OSError):
        reproduce.run(tmp_path, "sympy", SCRIPT, {"alpha.py": "changed"})
    assert "changed" not in (tmp_path / "alpha.py").read_text()


def test_invalid_line_edits():
    w = {"start": 3, "end": 4, "path": "source.py", "view": "def f():\n    return 3\n"}
    for invalid in (
        "@@ B:3 @@\npass",
        "@@ A:2 @@\npass",
        "@@ A:3-4 @@\nx\n@@ A:4 @@\npass",
    ):
        with pytest.raises(ValueError):
            induction.parse(invalid, [w])
    (edit,) = induction.parse(
        "@@ A:4 @@\nif value:\n    return 5\nreturn 4\n@@ END @@", [w]
    )
    assert edit.after == "def f():\n    if value:\n        return 5\n    return 4\n"


def test_cooperative_native_functions_without_repair_templates(tmp_path):
    project(tmp_path)
    for name in ("alpha.py", "beta.py"):
        (tmp_path / name).write_bytes(b"def compute(x, extra):\n    return x\n")
    code = "def compute(x, extra=None):\n    return x + 1\n"
    answers = provider(["align optional args", SCRIPT, SCRIPT, code, code])
    with patch("contracts.synthesize", side_effect=AssertionError):
        diff, trace = cooperative.solve(
            tmp_path,
            "Make the extra argument of compute optional",
            "sympy",
            answers,
            lambda s, d: GREEN if len(d) == 2 else RED,
        )
    assert diff.count("+++ b/") == 2
    assert all(values[0]["state"] == "assertion" for values in trace["omit"].values())
    node = ast.parse(code).body[0]
    with pytest.raises(ValueError):
        cooperative.function_edit({}, node, code + "\nprint('extra')")


def test_split_without_previously_evaluated_rows():
    rows = [
        (f"{project}-{i}", project, "rev", "")
        for project in ["django/django", "sympy/sympy", "psf/requests"]
        for i in range(55)
    ]
    prior = {rows[0][0]}
    new = select(rows, prior)
    assert len(new) == 60 and not prior.intersection(t[0] for t in new)
    assert select(rows[::-1], prior) == new


def test_reference_comparison_is_independent(tmp_path):
    (tmp_path / "sympy").mkdir()
    (tmp_path / "sympy/one.py").write_bytes(b"x = 1\n")
    diff = "diff --git a/sympy/one.py b/sympy/one.py\n--- a/sympy/one.py\n+++ b/sympy/one.py\n@@ -1 +1 @@\n-x = 1\n+x = 2\n"
    assert not checkouts(tmp_path, diff.replace("one.py", "missing.py"), "sympy")
    observations = iter([RED, RED, GREEN, GREEN])
    assert (
        compare(
            SCRIPT,
            "sympy",
            lambda: next(observations),
            lambda: checkouts(tmp_path, diff, "sympy"),
        )
        == "assertion_to_pass"
    )
    assert (tmp_path / "sympy/one.py").read_text() == "x = 2\n"
    observations = iter([RED, GREEN])
    assert (
        compare(SCRIPT, "sympy", lambda: next(observations), lambda: False)
        == "unstable"
    )


def test_no_grade_aware_replacement(tmp_path):
    tasks = [("a", "r", "one", ""), ("b", "r", "two", "")]
    pred = {
        "model_name_or_path": "patchloop-repo",
        "instance_id": "a",
        "model_patch": "+++ b/main.py\n+x",
    }
    for folder, count in (("old", 15), ("new", 16)):
        for i in range(count):
            rows, items = [], []
            if folder == "old" and i == 0:
                rows = [
                    {
                        "id": "a",
                        "base": "one",
                        "status": "applicable",
                        "files": ["main.py"],
                        "sha256": digest(pred["model_patch"].encode()),
                    }
                ]
                items = [pred]
            if (folder == "new" and i == 0) or (folder == "old" and i == 1):
                rows = [{"id": "b", "base": "two", "status": "abstained"}]
            freeze(tmp_path / folder / f"frozen-predictions-{i}", rows, items)
    assert (
        combine(tasks, tmp_path / "old", tmp_path / "new", ["b"], tmp_path / "out") == 1
    )
    with pytest.raises(ValueError, match="open tasks"):
        combine(tasks, tmp_path / "old", tmp_path / "new", ["a"], tmp_path / "out2")
    assert (
        json.loads((tmp_path / "out/frozen-predictions-0/repo.jsonl").read_bytes())
        == pred
    )
