from pathlib import Path

import pytest

from clarify import artifacts, parse, solve
from formula_suite import score


SOURCE = Path("examples/billing/billing.py").read_text(encoding="utf-8")
CASES = [((5, 2, 5), 15)]


def test_pause_and_answer():
    pending = solve(SOURCE, CASES)
    assert pending["status"] == "needs_clarification" and not pending["candidate"]
    assert pending["initial"] == 4
    with pytest.raises(ValueError):
        artifacts("billing.py", SOURCE, pending)

    def reply(x, values):
        return x[0] + x[1] * x[2]

    solved = solve(SOURCE, CASES, reply)
    assert solved["status"] == "review"
    diff, test = artifacts("billing.py", SOURCE, solved)
    assert "+    return setup + seats * unit_price" in diff
    assert "invoice(4, 5, 1) == 9" in test
    assert test.count("assert ") == 3
    assert CASES == [((5, 2, 5), 15)]


@pytest.mark.parametrize(
    "answers,expected",
    [([10, None], "needs_clarification"), ([99], "no_match"), ([10, 8], "rejected")],
)
def test_no_unconfirmed_patch(answers, expected):
    pending = solve(SOURCE, CASES, lambda *_: answers.pop(0))
    assert pending["status"] == expected and not pending["candidate"]


@pytest.mark.parametrize(
    "code",
    [
        "def f(a): return f(a)",
        "def f(a): return a**a",
        "def f(a): return a.real",
        "def f(a): return a[0]",
        "@log\ndef f(a): return a",
    ],
)
def test_reject_unsupported_code(code):
    with pytest.raises(ValueError):
        parse(code)


def test_unchanged():
    assert solve(SOURCE, [((5, 2, 5), 12)])["status"] == "unchanged"
    with pytest.raises(ValueError):
        solve(SOURCE, [((True, 2, 5), 15)])


def test_all_business_examples_accounted_for():
    import json

    actual = json.loads(json.dumps(score()))
    assert actual == json.loads(Path("results/formulas.json").read_bytes())
    assert (
        actual["tasks"]
        == actual["after_pass"] + actual["withheld"] + actual["wrong_export"]
    )
    assert actual["wrong_export"] == 0 and actual["after_pass"] > actual["first_pass"]


def test_demo_evidence():
    from billing_demo import build
    import json

    data = json.loads(json.dumps(build()))
    assert data == json.loads(Path("results/billing.json").read_bytes())
    assert [r["value"] for r in data["choices"] if r.get("diff")] == [10]
    assert data["choices"][0]["passed"] == 1
