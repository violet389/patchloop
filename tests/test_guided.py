"""Offline protocol checks. Never require a model, Docker or reference patches."""

import json

import pytest

from guided import locate, repair
from lite_report import guided_counts


def program(tmp_path):
    (tmp_path / "api.py").write_text(
        "from tax import fee as calc\ndef price(x):\n    return calc(x)+1\n"
    )
    (tmp_path / "tax.py").write_text("def fee(x):\n    return x*3\n")
    return tmp_path


def scripted(*items):
    def call(prompt, content, schema, cap):
        call.inputs.append(content)
        action = items[len(call.inputs) - 1]
        return json.dumps(action), {"completion_tokens": 20, "prompt_tokens": 50}

    call.inputs = []
    return call


def patch(*edits):
    return {
        "cause": "mismatched logic",
        "edits": [{"file": p, "before": b, "after": a} for p, b, a in edits],
    }


A = ("api.py", "return calc(x)+1", "return calc(x)")
B = ("tax.py", "return x*3", "if x < 0:\n    return 0\nreturn x*2")


def test_model_directed_two_module_repair(tmp_path):
    model = scripted({"inspect": "tax.py:1"}, patch(A, B))
    diff, r = repair(program(tmp_path), "api.py:3 price", provider=model)
    assert "callee calc" in model.inputs[0] and "return x*3" not in model.inputs[0]
    assert "return x*3" in model.inputs[1]
    assert r["events"][1]["source"] == "callee" and r["files"] == ["api.py", "tax.py"]
    assert diff.count("+++ b/") == 2 and "+        return 0" in diff
    assert "x*3" in (tmp_path / "tax.py").read_text()
    assert r["prompt_tokens"] == 100 and r["completion_tokens"] == 40


def test_search_and_retry_without_accepting_partial_fix(tmp_path):
    model = scripted({"search": "fee"}, patch(A), patch(A, B))

    def gate(changed):
        return {"passed": len(changed) == 2, "failure": "bad tax"}

    diff, r = repair(
        program(tmp_path), "api.py:3 price", provider=model, validator=gate
    )
    assert r["events"][1]["source"] == "search"
    assert "bad tax" in model.inputs[-1]
    assert r["status"] == "regression_passed" and "+++ b/tax.py" in diff


@pytest.mark.parametrize(
    "invalid",
    [
        B,
        ("../tax.py", "return x*3", "return x"),
        ("api.py", "not here", "return 0"),
        ("api.py", "calc(x)+1", "x"),
        ("api.py", "def price(x)", "def price()"),
    ],
)
def test_malformed_multi_edit_rolls_back(tmp_path, invalid):
    model = scripted({"inspect": "ready"}, patch(A, invalid))
    diff, r = repair(program(tmp_path), "api.py:3 price", provider=model, steps=2)
    assert (
        not diff and r["status"] == "abstained" and r["events"][-1]["tool"] == "reject"
    )
    assert "calc(x)+1" in (tmp_path / "api.py").read_text()


def test_read_evidence_must_account_for_every_modified_file():
    row = {
        "engine": "guided-7b",
        "status": "applicable",
        "paths": ["a.py", "b.py"],
        "files": ["a.py", "b.py"],
        "inspected": ["a.py", "b.py"],
        "actions": ["read", "read", "edit"],
        "reads": [
            {"source": "initial", "file": "a.py"},
            {"source": "callee", "file": "b.py"},
        ],
    }
    result = guided_counts([row])["guided"]
    assert result["model_read_other_file"] == 1 and result["multi_file_resolved"] == 0
    row["files"].append("c.py")
    with pytest.raises(ValueError, match="inconsistent navigation"):
        guided_counts([row])


def test_ambiguous_anchor_and_multiline_indentation():
    with pytest.raises(ValueError):
        locate({"view": "x=1\nx=1\n"}, "x=1", "x=2")
    w = {"view": "    if x:\n        return a\n"}
    a, b, v = locate(w, "if x:\n    return a", "if y:\n    return b")
    assert w["view"][:a] + v + w["view"][b:] == "    if y:\n        return b\n"


def test_retry_after_repeated_rejection_cannot_skip_validation(tmp_path):
    model = scripted({"inspect": "ready"}, patch(A), patch(A))
    diff, r = repair(
        program(tmp_path),
        "api.py:3 price",
        provider=model,
        validator=lambda _: False,
        steps=3,
    )
    assert not diff and "duplicate" in r["events"][-1]["reason"]
