from pathlib import Path
from threading import Barrier

import httpx
import pytest

import patchloop
import team
from report import markdown

SHOP = Path("examples/shop")
BILLING = Path("examples/billing")


def test_conflict_and_test_gate():
    result = patchloop.repair(
        BILLING,
        (BILLING / "issue.txt").read_text(),
        docker=False,
        team=True,
        validation_dir=Path("validation/billing"),
        attempts=1,
    )
    assert result["verdict"] == "solved"
    trial = result["history"][0]
    assert trial["panel"]["localizer"]["pick"] != trial["panel"]["contract"]["pick"]
    assert trial["panel"]["review"]["pick"] == trial["panel"]["contract"]["pick"]
    assert trial["validation"]["passed"] == 5 and "多 Agent" in markdown(result)


def test_wrong_vote_never_bypasses_pytest(monkeypatch):
    # Candidate order can change when pytest renders a different traceback.
    # Nominate the specific wrong comparison rather than assuming a menu index.
    def reverse_threshold(state):
        return next(
            row["pick"]
            for row in state["menu"]
            if row["function"] == "shipping" and row["operation"] == "> → <"
        )

    monkeypatch.setattr(team, "contract_vote", reverse_threshold)
    result = patchloop.repair(
        SHOP, "shipping equals 100", docker=False, team=True, attempts=1
    )
    assert not result["diff"] and result["verdict"] == "exhausted"
    trial = result["history"][0]
    assert "if total < 100:" in trial["diff"]
    assert set(trial["regressions"]) == {
        "test_pricing.py::test_below",
        "test_pricing.py::test_above",
    }


def simulate(monkeypatch, model, **kwargs):
    calls = []

    def run(path, docker):
        assert docker
        calls.append(path.name)
        passed = ">= 100" in (path / "pricing.py").read_text()
        return {
            "passed_ids": ["threshold"] if passed else [],
            "passed": int(passed),
            "failed": [] if passed else ["threshold"],
            "status": "pass" if passed else "fail",
            "log": "public failing test",
        }

    monkeypatch.setattr(patchloop, "run_tests", run)
    monkeypatch.setattr(team, "ask", model)
    return patchloop.repair(
        SHOP, "shipping equals 100", llm=True, team=True, **kwargs
    ), calls


def test_parallel_proposals_review_and_budget(monkeypatch):
    barrier = Barrier(2, timeout=8)
    observed = []

    def model(prompt, payload, budget):
        observed.append((prompt, payload, budget))
        if prompt.startswith("Review"):
            assert {e["pick"] for e in payload["edits"]} == {0, 1}
            pick = 1
        else:
            barrier.wait()
            pick = 0 if "public_observation" in payload else 1
        return {"pick": pick}, {"completion_tokens": 5}

    result, calls = simulate(monkeypatch, model, budget=30)
    assert result["verdict"] == "solved" and calls == ["base", "0"]
    assert result["completion_tokens"] == 15 and sum(x[2] for x in observed) == 30
    assert len({x[0] for x in observed}) == 3


@pytest.mark.parametrize(
    "pick,status", [(2, "invalid"), (False, "invalid"), (-1, "abstained")]
)
def test_reviewer_must_choose_nomination(monkeypatch, pick, status):
    def model(prompt, payload, budget):
        return {"pick": pick if prompt.startswith("Review") else 0}, {
            "completion_tokens": 3
        }

    result, calls = simulate(monkeypatch, model)
    assert result["verdict"] == status and calls == ["base"] and not result["diff"]


def test_no_model_request_without_budget(monkeypatch):
    result, calls = simulate(monkeypatch, lambda *a: pytest.fail(), budget=2)
    assert result["verdict"] == "budget_exhausted" and calls == ["base"]


def test_invalid_usage_stops_before_review(monkeypatch):
    def model(prompt, payload, budget):
        assert not prompt.startswith("Review")
        return {"pick": 1}, {}

    result, calls = simulate(monkeypatch, model)
    assert result["verdict"] == "usage_unavailable" and calls == ["base"]


def test_provider_failure_does_not_expose_raw_error(monkeypatch):
    def model(*args):
        raise httpx.ReadTimeout("private detail")

    result, calls = simulate(monkeypatch, model)
    assert result["verdict"] == "model_error" and "private detail" not in str(result)
    assert calls == ["base"]


def test_skip_used_candidates():
    spans = patchloop.locate_functions(SHOP, "shipping")["locations"]
    spans = [patchloop.Span(**s) for s in spans]
    actions, menu = team.shortlist(spans, patchloop.ordered(spans, None), set())
    key = patchloop.edit_key(spans, actions[0])
    reduced, _ = team.shortlist(spans, patchloop.ordered(spans, None), {key})
    assert len(menu) == len(reduced) + 1 and reduced[0] == actions[1]
