import json
from pathlib import Path

import pytest

import patchloop
import validation_gate as gate
from evaluate_validation import BILLING, CHECKS, compare


def test_first_green_can_be_wrong():
    results, summary = compare()
    assert results["visible_only"] == {
        "attempts": 2,
        "verdict": "solved",
        "candidate": "return setup * seats + unit_price",
        "visible_passed": 1,
        "independent_passed": 1,
        "independent_total": 5,
    }
    assert results["with_validation"] == {
        "attempts": 4,
        "verdict": "solved",
        "candidate": "return setup + seats * unit_price",
        "visible_passed": 1,
        "independent_passed": 5,
        "independent_total": 5,
    }
    assert "1/5" in summary and "5/5" in summary


def test_exhaustion_no_export_or_memory(tmp_path):
    db = tmp_path / "cache.db"
    result = patchloop.repair(
        BILLING, "invoice", docker=False, validation_dir=CHECKS, attempts=2, memory=db
    )
    assert result["verdict"] == "exhausted" and not result["diff"]
    assert result["history"][-1]["status"] == "validation_failed"
    assert "test_contract" not in json.dumps(result)
    import sqlite3

    with sqlite3.connect(db) as c:
        assert c.execute("SELECT count(*) FROM successes").fetchone() == (0,)
    c.close()


def test_external_local_validation_rejected(tmp_path):
    with pytest.raises(ValueError, match="billing pair"):
        patchloop.repair(BILLING, "invoice", docker=False, validation_dir=tmp_path)


def test_must_keep_suite_outside_source():
    with pytest.raises(ValueError, match="separate"):
        gate.check_paths(Path("examples"), BILLING, True)


def test_missing_or_skipped_is_not_success():
    before = {"passed_ids": ["old"], "failed": ["bad"], "passed": 1, "status": "fail"}
    for ids, skip in [(["old", "new"], False), (["old", "bad"], True)]:
        after = {
            "passed_ids": ids,
            "failed": [],
            "passed": 2,
            "status": "pass",
            "skipped": skip,
        }
        assert not gate.assess(before, after)["accepted"]


def test_validation_error_fails_closed(monkeypatch):
    monkeypatch.setattr(
        patchloop,
        "run_tests",
        lambda *a: {
            "passed_ids": [],
            "failed": ["public"],
            "passed": 0,
            "status": "fail",
        },
    )
    monkeypatch.setattr(
        gate,
        "run_suite",
        lambda *a: {"status": "error", "passed": 0, "failed": [], "log": "private"},
    )
    result = patchloop.repair(BILLING, "invoice", validation_dir=CHECKS)
    assert result["verdict"] == "validation_error" and not result["diff"]
    assert "private" not in str(result)


def test_no_validation_details_in_model_or_trace(monkeypatch):
    prompts = []

    def public(path, docker):
        return {
            "status": "pass",
            "passed_ids": ["public"],
            "passed": 1,
            "failed": [],
            "log": "visible",
        }

    def hidden(*args):
        return {
            "status": "fail",
            "failed": ["hidden_case"],
            "passed": 0,
            "passed_ids": [],
            "log": "private_assertion",
        }

    def model(prompt, data, budget):
        prompts.append(data)
        fn = data["functions"][0]
        return {"id": 0, "replacement": fn["code"].replace("+", "*", 1)}, {
            "completion_tokens": 5
        }

    monkeypatch.setattr(patchloop, "ask", model)
    monkeypatch.setattr(patchloop, "run_tests", public)
    monkeypatch.setattr(gate, "run_suite", hidden)
    r = patchloop.repair(
        BILLING, "invoice", llm=True, attempts=2, validation_dir=CHECKS
    )
    assert (
        len(prompts) == 2 and "independent validation failed" in prompts[1]["feedback"]
    )
    for word in ("private_assertion", "hidden_case", "test_fee", "test_contract"):
        assert word not in str([prompts, r])
    assert not r["diff"] and r["verdict"] == "exhausted"
