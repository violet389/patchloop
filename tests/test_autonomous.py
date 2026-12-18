"""Exercise the agent protocol with scripted model decisions and isolated source trees."""

import json

import pytest

from autonomous import solve
from explorer import Browser
from lite_full import checkout


def scripted(*responses):
    def provider(prompt, payload, cap):
        provider.seen.append(payload)
        return responses[len(provider.seen) - 1], {
            "completion_tokens": 24,
            "prompt_tokens": 37,
        }

    provider.seen = []
    return provider


def patch(*edits):
    return {
        "action": "edit",
        "edits": [
            {"file": i, "start": a, "end": b, "code": code} for i, a, b, code in edits
        ],
    }


def test_autonomous_cross_file_after_test_failure(tmp_path):
    (tmp_path / "api.py").write_bytes(
        b"from core import tax as adjust\ndef total(x):\n    return adjust(x)+1\n"
    )
    (tmp_path / "core.py").write_bytes(b"def tax(x):\n    return x * 4\n")
    model = scripted(
        {"action": "follow", "file": 0, "symbol": "adjust"},
        patch((0, 3, 3, "return adjust(x)")),
        patch((0, 3, 3, "return adjust(x)"), (1, 2, 2, "return x * 2")),
    )

    def check(updated):
        assert b"* 4" in (tmp_path / "core.py").read_bytes()
        return {"passed": len(updated) == 2, "failure": "tax failed"}

    diff, r = solve(tmp_path, "api.py:3 total", provider=model, validator=check)
    assert r["files"] == ["api.py", "core.py"] and r["status"] == "regression_passed"
    assert "tax failed" in model.seen[2]["observation"]["failure"]
    assert diff.count("+++ b/") == 2 and r["completion_tokens"] == 72
    assert b"+1" in (tmp_path / "api.py").read_bytes()


def test_inspection_and_duplicate_rejection(tmp_path):
    (tmp_path / "mod.py").write_bytes(
        b"def reserve(n):\n    return n\n"
        + b"# comment\n" * 40
        + b"def fee(n):\n    return n+1\n"
    )
    model = scripted(
        patch((0, 44, 44, "return n")),
        {"action": "read", "file": 0, "line": 44},
        patch((0, 44, 44, "return n")),
        patch((0, 44, 44, "return n")),
        {"action": "stop"},
    )
    tested = []
    diff, r = solve(
        tmp_path,
        "mod.py:2",
        provider=model,
        validator=lambda p: tested.append(p) or False,
    )
    assert diff == "" and len(tested) == 1
    assert [e["reason"] for e in r["events"] if e["tool"] == "reject"] == [
        "read the requested lines first",
        "duplicate patch",
    ]


def test_search_cannot_choose_arbitrary_paths(tmp_path):
    (tmp_path / "module.py").write_bytes(b"def handler(): return 1\n")
    (tmp_path / "test_hidden.py").write_bytes(b"def answer(): pass\n")
    (tmp_path / ".env").write_bytes(b"unreadable")
    model = scripted(
        {"action": "search", "query": "handler"},
        {"action": "read", "file": -1, "line": 1},
        {"action": "shell", "cmd": "unreachable"},
    )
    diff, r = solve(tmp_path, "handler", provider=model, budget=72)
    assert not diff and r["completion_tokens"] == 72 and r["ranked"] == ["module.py"]
    assert "unreadable" not in json.dumps(model.seen)
    with pytest.raises(ValueError):
        Browser(tmp_path).read("../module.py", 1)


def test_public_trace_reopens_original_location(tmp_path):
    original = (
        "def total(x):\n    return x+3\n"
        + ("# detail\n" * 45)
        + "def fee(x):\n    return x-2\n"
    )
    (tmp_path / "calc.py").write_bytes(original.encode())
    model = scripted(
        patch((0, 2, 2, "v = x\nreturn v")), patch((0, 49, 49, "return x"))
    )

    def check(updated):
        if "return v" in updated["calc.py"]:
            return {
                "passed": False,
                "failure": {"tail": "test_private.py:1\n/work/calc.py:50: failure"},
            }
        return True

    check.public_log = "hidden_debug_info\n/work/calc.py:2: failure"
    diff, r = solve(tmp_path, "wrong result", provider=model, validator=check)
    assert "return x-2" in diff
    assert "hidden_debug_info" not in str(model.seen)
    assert any(e.get("line") == 49 for e in r["events"])


def test_planner_selects_project_symbol_before_edit(tmp_path):
    (tmp_path / "core.py").write_bytes(b"def compute(x): return x * 4\n")
    (tmp_path / "entry.py").write_bytes(
        b"from core import compute as scale\ndef run(x): return scale(x)\n"
    )
    model = scripted(
        {"inspect": "scale"}, patch((1, 1, 1, "def compute(x): return x * 2"))
    )
    diff, r = solve(tmp_path, "entry.py:2 run", provider=model, plan=True)
    assert r["events"][1] == {"tool": "plan", "selected": "scale"}
    assert model.seen[0]["dependencies"][0]["path"] == "core.py"
    assert "+++ b/core.py" in diff
    model = scripted({"inspect": "unknown"}, {"action": "stop"})
    assert solve(tmp_path, "entry.py:2 run", provider=model, plan=True)[0] == ""
    assert len(model.seen[1]["windows"]) == 1


def test_only_offer_untried_alternatives_after_rejection(tmp_path):
    (tmp_path / "calc.py").write_bytes(b"def price(x,y):\n    return x + y\n")
    model = scripted(patch((0, 2, 2, "return x + y")), {"choice": 0}, {"choice": 0})
    diff, r = solve(
        tmp_path,
        "price",
        provider=model,
        alternatives=True,
        validator=lambda c: "x * y" in c["calc.py"],
    )
    assert [len(m["alternatives"]) for m in model.seen[1:]] == [2, 1]
    assert "x * y" in diff and r["status"] == "regression_passed"


def test_keeps_only_strict_progress_across_different_files(tmp_path):
    (tmp_path / "one.py").write_bytes(b"def first(x): return x+1\n")
    (tmp_path / "two.py").write_bytes(b"def second(x): return x+2\n")
    model = scripted(
        patch((0, 1, 1, "def first(x): return x+3")),
        patch((1, 1, 1, "def second(x): return x+4")),
    )

    def gate(files):
        return {"passed": len(files) == 2, "fixed": ["first"], "failure": "second"}

    diff, r = solve(tmp_path, "one.py:1", provider=model, validator=gate, compose=True)
    assert diff.count("+++ b/") == 2 and r["edits"] == 2
    assert len([e for e in r["events"] if e["tool"] == "retain"]) == 1
    assert b"x+1" in (tmp_path / "one.py").read_bytes()


def test_cannot_shadow_existing_return_with_early_return(tmp_path):
    (tmp_path / "one.py").write_bytes(b"def f(x):\n    return x+1\n")
    model = scripted(
        patch((0, 1, 1, "def f(x):\n    return x+2")), patch((0, 2, 2, "return x+2"))
    )
    diff, r = solve(tmp_path, "one.py:2", provider=model)
    assert any("unreachable" in e.get("reason", "") for e in r["events"])
    assert "-    return x+1" in diff


def test_checkout_rejects_noncommit(tmp_path):
    with pytest.raises(ValueError):
        checkout(tmp_path, "owner/name", "../bad", tmp_path, False)
