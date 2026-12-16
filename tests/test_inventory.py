from pathlib import Path

from patchloop import repair
from report import markdown


def test_integration_across_modules():
    case = Path("examples/inventory")
    r = repair(case, (case / "issue.txt").read_text(), docker=False, attempts=10)
    assert r["verdict"] == "solved"
    assert r["history"][-1]["passed"] == 6
    assert "quantity <= available" in r["diff"]
    assert "ledger.py" not in r["diff"]
    assert any(row["regressions"] for row in r["history"])
    summary = markdown(r)
    assert "| pass | 6 | 0 | 0 | 0 |" in summary and "can_reserve" not in summary
