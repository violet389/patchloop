from pathlib import Path

from patchloop import repair


def test_integration_across_modules():
    case = Path("examples/inventory")
    r = repair(case, (case / "issue.txt").read_text(), docker=False, attempts=10)
    assert r["verdict"] == "solved"
    assert r["history"][-1]["passed"] == 6
    assert "quantity <= available" in r["diff"]
    assert "ledger.py" not in r["diff"]
    assert any(row["regressions"] for row in r["history"])
