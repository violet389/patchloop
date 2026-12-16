import ast
from pathlib import Path

import pytest

from engine import index, patch
from patchloop import repair
from quixbench import compare, evaluate, generate, structure
from structural import expanded


def test_expanded_repair():
    root = Path("examples/batches")
    issue = (root / "issue.txt").read_text(encoding="utf-8")
    old = repair(root, issue, docker=False, team=True)
    assert old["verdict"] == "exhausted" and not old["diff"]
    result = repair(root, issue, docker=False, team=True, expand=True, attempts=1)
    assert result["expanded"] and result["verdict"] == "solved"
    assert "units // capacity" in result["diff"]
    assert result["history"][0]["passed"] == 4
    assert "units % capacity" in (root / "packing.py").read_text()


def test_reject_inapplicable_option(tmp_path):
    with pytest.raises(ValueError, match="team"):
        repair(tmp_path, "issue", llm=True, expand=True)


def test_utf8_method_positions_and_signature(tmp_path):
    original = """class Ledger:
    def apply(self, 总额, 折扣=1):
        return 总额 - 总额  # 总额
"""
    path = tmp_path / "ledger.py"
    path.write_text(original, encoding="utf-8")
    spans = index(tmp_path, "apply")
    variants = list(expanded(spans))
    assert len({v["replacement"] for v in variants}) == len(variants)
    assert all("折扣=1" in v["replacement"] for v in variants)
    proposal = next(v for v in variants if "总额 - 折扣" in v["replacement"])
    patch(tmp_path, spans, proposal)
    assert "总额 - 折扣  # 总额" in path.read_text(encoding="utf-8")


def test_static_comparison_does_not_execute():
    code = 'raise RuntimeError("do not import")\ndef pay(cost,fee):\n    return bill(cost+1, fee)\n'
    ref = code.replace("cost+1, fee", "fee, cost+1")
    assert compare(generate(code, "pay", False), ref)["rank"] is None
    assert compare(generate(code, "pay", True), ref)["rank"] is not None
    assert structure(code + '"""problem statement"""') == structure(code)
    assert structure(code) != structure(ref)
    assert structure("def f():\n    return 'a'") != structure(
        "def f():\n    return 'b'"
    )
    with pytest.raises(ValueError, match="SHA-256"):
        evaluate(b"wrong archive")


def test_parameter_replacements_skip_inner_scope(tmp_path):
    src = """def apply(first,second):
    def inner(first):
        return first
    return first
"""
    (tmp_path / "demo.py").write_text(src)
    outer = index(tmp_path, "apply")[0]
    edits = list(expanded([outer]))
    assert len(edits) == 1
    assert ast.unparse(ast.parse(edits[0]["replacement"])).endswith(
        "return first\n    return second"
    )
