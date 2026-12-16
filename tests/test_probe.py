import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from patchloop import repair
from probe import formula, predict, public_examples, witness
from report import markdown

BILLING = Path("examples/billing")
SUITE = Path("validation/billing")


def test_differentiating_input():
    left = formula("def f(a,b,c): return a*b+c")
    right = formula("def f(a,b,c): return a+b*c")
    assert predict(left, [5, 2, 5]) == predict(right, [5, 2, 5]) == 15
    point = witness([(1, left), (3, right)])
    assert len({d["value"] for d in point["outputs"]}) == 2
    assert witness([(0, left), (1, left)]) is None


@pytest.mark.parametrize(
    "expr", ["x()", "x.value", "x[0]", "x**2", "True", "x / 5", "1000000000 * 2"]
)
def test_unsupported_expressions_rejected(expr):
    with pytest.raises(ValueError):
        predict(formula("def f(x): return " + expr), [1])


def test_only_direct_literal_assertions(tmp_path):
    (tmp_path / "test_example.py").write_text(
        "from pricing import cost\ndef test_direct():\n    assert cost(2, 4) == 8\n    assert cost(x, 4) == 8\n    assert cost(2, 4) == helper()\n    assert cost(True, 3) == 3\n"
    )
    (tmp_path / "example.py").write_text(
        "from pricing import cost\ndef test_other(): assert cost(1, 1)==1"
    )
    assert public_examples(tmp_path) == {("pricing.py", "cost"): [([2, 4], 8)]}


def test_abstain_and_do_not_cache(tmp_path):
    db = tmp_path / "memory.db"
    result = repair(
        BILLING, "Fix invoice.", team=True, docker=False, probe=True, memory=db
    )
    assert result["verdict"] == "needs_clarification" and not result["diff"]
    assert result["history"][0]["passed"] == 1
    assert "setup=1" in markdown(result)
    with closing(sqlite3.connect(db)) as c:
        assert not c.execute("SELECT * FROM successes").fetchall()


def test_validation_kept_outside_probe(monkeypatch):
    import probe

    original = probe.public_examples

    def inspect(root):
        assert root.name == "base" and not list(root.rglob("test_contract.py"))
        return original(root)

    monkeypatch.setattr(probe, "public_examples", inspect)
    result = repair(
        BILLING,
        "Fix invoice.",
        team=True,
        docker=False,
        probe=True,
        validation_dir=SUITE,
    )
    assert (
        result["verdict"] == "solved" and "setup + seats * unit_price" in result["diff"]
    )
    assert len(result["history"]) == 2
    assert result["history"][0]["status"] == "validation_failed"
    assert result["history"][-1]["validation"]["passed"] == 5


def test_probe_requires_panel():
    with pytest.raises(ValueError, match="team"):
        repair(BILLING, "invoice", probe=True, docker=False)
