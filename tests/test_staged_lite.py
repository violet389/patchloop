"""Offline model protocol tests on isolated sources, without benchmark answers."""

import json
from hashlib import sha256

import pytest

from explorer import Browser
from staged import repair, unresolved, window


def setup(tmp_path):
    (tmp_path / "entry.py").write_text(
        "from middle import total\ndef run(x):\n    return total(x)+1\n"
    )
    (tmp_path / "middle.py").write_text(
        "from tax import fee\ndef total(x):\n    return fee(x) + 4\n"
    )
    (tmp_path / "tax.py").write_text("def fee(x):\n    return x*2\n")


def scripted(second):
    def model(prompt, content, schema, cap):
        if schema and "inspect" in schema["properties"]:
            target = ("middle.py", "tax.py")[model.reads]
            model.reads += 1
            result = next(
                s
                for s in content.split("Destinations:\n")[1].splitlines()
                if target in s
            )
            raw = json.dumps({"inspect": result.split()[0]})
        elif schema and "primary" in schema["properties"]:
            raw = json.dumps({"primary": "0", "secondary": "2", "cause": "two bugs"})
        elif schema:
            raw = json.dumps({"before": "missing", "after": "x"})
        elif "First change already staged:" in content:
            assert "+    return total(x)" in content
            raw = second
        else:
            raw = "def run(x):\n    return total(x)"
        return raw, {"completion_tokens": 15, "prompt_tokens": 35}

    model.reads = 0
    return model


def test_multihop_native_composition(tmp_path):
    setup(tmp_path)
    diff, report = repair(
        tmp_path, "entry.py:3 run", provider=scripted("def fee(x): return x*4")
    )
    assert report["files"] == ["entry.py", "tax.py"] and diff.count("+++ b/") == 2
    assert report["events"][-1]["tool"] == "compose"
    assert report["events"][-1]["hash"] == sha256(diff.encode()).hexdigest()
    assert report["completion_tokens"] == 75
    assert "+1" in (tmp_path / "entry.py").read_text()


@pytest.mark.parametrize(
    "bad",
    [
        "def fee(x): return bogus(x)",
        "def fee(): return 9",
        "def fee(x): return x*",
        "def other(x): return x",
    ],
)
def test_invalid_second_stage_restores_exact_first(tmp_path, bad):
    setup(tmp_path)
    diff, r = repair(tmp_path, "entry.py:3 run", provider=scripted(bad))
    assert r["files"] == ["entry.py"] and "tax.py" not in diff
    assert r["events"][-1] == {
        "tool": "rollback",
        "to": sha256(diff.encode()).hexdigest(),
    }


def test_trace_audit_detects_missing_or_spliced_second_stage(tmp_path):
    from staged_stats import stats

    setup(tmp_path)
    diff, report = repair(
        tmp_path, "entry.py:3 run", provider=scripted("def fee(x): return x*4")
    )
    events = report["events"]
    reads = [e for e in events if e["tool"] == "read"]
    row = {
        "actions": [e["tool"] for e in events],
        "reads": reads,
        "rejects": [],
        "trace": events,
        "status": report["status"],
        "files": report["files"],
        "inspected": [e["file"] for e in reads],
        "output_tokens": report["completion_tokens"],
        "sha256": sha256(diff.encode()).hexdigest(),
    }
    assert stats([row])["composed"] == 1 and stats([row])["native_in_final"] == 1
    row["sha256"] = "0" * 64
    with pytest.raises(ValueError, match="staged commit"):
        stats([row])


def test_verified_symbol_routes_do_not_trust_docstrings(tmp_path):
    from symbol_route import rerank

    (tmp_path / "api.py").write_text('"""\nclass HttpHandler:\n"""\n')
    (tmp_path / "handler.py").write_text("class HttpHandler:\n    pass\n")
    b = Browser(tmp_path)
    old = [("api.py", 1), ("handler.py", 1)]
    assert rerank(b, "HttpHandler loses headers", old)[0] == ("handler.py", 1)
    assert rerank(b, "unrelated request", old) == old


def test_linked_multi_site_rechecks_complete_changes(tmp_path):
    setup(tmp_path)
    (tmp_path / "tax.py").write_text("def fee(x):\n    y = x * 2\n    return y + 3\n")
    plan = scripted("")

    def model(prompt, content, schema, cap):
        if "edits" not in schema["properties"]:
            return plan(prompt, content, schema, cap)
        edits = (
            [{"line": "3", "code": "return total(x)"}]
            if "Target: entry.py" in content
            else [{"line": "2", "code": "y = x * 4"}, {"line": "3", "code": "return y"}]
        )
        return json.dumps({"edits": edits}), {
            "completion_tokens": 20,
            "prompt_tokens": 80,
        }

    diff, r = repair(tmp_path, "entry.py:3 run", provider=model, sites=True)
    assert r["events"][-1]["tool"] == "compose"
    assert "+    y = x * 4" in diff and "+    return y" in diff.splitlines()
    assert (tmp_path / "tax.py").read_text().endswith("return y + 3\n")


def test_globals_and_visibility(tmp_path):
    setup(tmp_path)
    assert unresolved("from math import sqrt\ndef f(a): return sqrt(a)+max(0,b)") == {
        "b"
    }
    assert "from middle" not in window(Browser(tmp_path), "entry.py", 3)["view"]
