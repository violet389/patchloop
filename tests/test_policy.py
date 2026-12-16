from pathlib import Path

import httpx
import pytest

import patchloop
from engine import index, patch
from strategy import assemble, encode_size, feedback, task_id, verify_results

SHOP = Path("examples/shop")


def baseline():
    return {
        "status": "fail",
        "passed_ids": ["a"],
        "passed": 1,
        "failed": ["b"],
        "log": "shipping threshold failed",
    }


def simulate(monkeypatch, outputs, **kw):
    prompts = []
    executions = []

    def fake(prompt, payload, budget):
        prompts.append(payload)
        obj = outputs.pop(0)
        if isinstance(obj, Exception):
            raise obj
        return obj, {"completion_tokens": 10}

    def tests(src, docker):
        executions.append(src.name)
        if src.name == "base":
            return baseline()
        passed = ">= 100" in (src / "pricing.py").read_text()
        if passed:
            return {
                "status": "pass",
                "passed_ids": ["a", "b"],
                "passed": 2,
                "failed": [],
                "log": "2 passed",
            }
        return {
            "status": "fail",
            "passed_ids": [],
            "passed": 0,
            "failed": ["a", "b"],
            "log": "regression",
        }

    monkeypatch.setattr(patchloop, "ask", fake)
    monkeypatch.setattr(patchloop, "run_tests", tests)
    result = patchloop.repair(SHOP, "shipping", llm=True, attempts=len(outputs), **kw)
    return result, prompts, executions


def proposal(op):
    fn = index(SHOP, "shipping")[0]
    return {"action": "patch", "id": 0, "replacement": fn.code.replace("> ", op + " ")}


def test_replan_after_regression(monkeypatch):
    r, p, e = simulate(monkeypatch, [proposal("<"), proposal("<"), proposal(">=")])
    assert r["verdict"] == "solved"
    assert "regressions" in p[1]["feedback"]
    assert [h["status"] for h in r["history"]] == ["fail", "duplicate", "pass"]
    assert len(e) == 3 and r["completion_tokens"] == 30


def test_lookup_and_abstain(monkeypatch):
    r, p, e = simulate(
        monkeypatch,
        [
            {"action": "lookup", "symbol": "checkout"},
            {"action": "stop", "reason": "need more context"},
        ],
    )
    assert r["verdict"] == "abstained" and not r["diff"]
    assert p[1]["functions"][0]["name"] == "checkout"
    assert e == ["base"]


def test_invalid_action_rejected(monkeypatch):
    r, p, e = simulate(
        monkeypatch,
        [{"action": "lookup", "symbol": "not a symbol"}, {"action": "other"}],
    )
    assert all(h["status"] == "invalid" for h in r["history"])
    assert e == ["base"]


def test_budget_stops_generation(monkeypatch):
    r, p, e = simulate(monkeypatch, [proposal("<"), proposal(">=")], budget=10)
    assert r["verdict"] == "budget_exhausted" and len(p) == 1 and not r["diff"]


def test_provider_error_no_raw_error_in_trace(monkeypatch):
    r, p, e = simulate(monkeypatch, [httpx.ReadTimeout("private-provider-detail")])
    assert r["verdict"] == "model_error" and "private-provider-detail" not in str(r)


def test_input_budget():
    history = [{"status": "fail", "feedback": "retry", "diff": "d" * 900}] * 6
    state = {
        "locations": [{"code": "x" * 3000}, {"code": "short"}],
        "baseline": baseline(),
        "history": history,
    }
    data = assemble("上下文" * 300, state, 2400)
    assert encode_size(data) <= 2400 and list(data["functions"]) == [1]
    assert len(data["attempts"]) <= 3 and data["earlier_attempts"] >= 3
    state["locations"] = state["locations"][:1]
    assert assemble("issue", state, 1200) is None


def test_substitution_is_not_a_pass():
    row = {"passed": 2, "status": "pass", "failed": [], "passed_ids": ["a", "c"]}
    assert not verify_results(baseline(), row)
    assert row["missing_tests"] == ["b"] and "disappeared" in feedback(row)


@pytest.mark.parametrize(
    "code",
    [
        "def different(total): return 0",
        "def shipping(total): return 0\nx=1",
        "def shipping(value): return 0",
    ],
)
def test_patch_scope(tmp_path, code):
    dest = tmp_path / "base"
    patchloop.snapshot(SHOP, dest)
    spans = index(dest, "shipping")
    with pytest.raises(ValueError):
        patch(dest, spans, {"id": 0, "replacement": code})


def test_memory_rechecks_fingerprint(tmp_path):
    db = tmp_path / "memory.db"
    first = patchloop.repair(SHOP, "shipping", docker=False, memory=db)
    warm = patchloop.repair(SHOP, "shipping", docker=False, memory=db, attempts=1)
    assert (
        not first["memory_hit"]
        and first["verdict"] == "solved"
        and len(first["history"]) > 1
    )
    assert warm["memory_hit"] and warm["history"][0]["from_memory"]
    assert warm["verdict"] == "solved" and warm["history"][0]["passed"] == 3
    assert b"shipping" not in db.read_bytes()
    assert task_id(SHOP, "shipping") != task_id(SHOP, "different")
    dest = tmp_path / "copy"
    patchloop.snapshot(SHOP, dest)
    assert task_id(dest, "shipping") == task_id(SHOP, "shipping")
    (dest / "test_pricing.py").write_text("# changed")
    assert task_id(dest, "shipping") != task_id(SHOP, "shipping")
