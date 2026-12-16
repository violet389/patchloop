import json
from pathlib import Path

import httpx
import pytest

import patchloop
import planner
from probe import formula, predict
from report import markdown

SHOP = Path("examples/shop")


def test_incompatible_probe_widens_before_execution():
    root = Path("examples/duration")
    trial = patchloop.repair(
        root,
        (root / "issue.txt").read_text(),
        team=True,
        plan=True,
        docker=False,
        attempts=1,
    )
    assert trial["verdict"] == "solved" and "seconds // interval" in trial["diff"]
    step = trial["history"][0]
    assert step["plan"]["ruled_out"] == 1 and step["plan"]["recovery"] == "expand"
    assert all(row["operation"] != "* → +" for row in step["nominations"])
    assert step["passed"] == 3 and "probe → expand" in markdown(trial)


def test_actual_regression_changes_plan(monkeypatch):
    # Force the first bad proposal independently of pytest's traceback ordering.
    # The retry runs the real local policy against the remaining edits.
    votes = []
    original = patchloop.panel.contract_vote

    def first_bad(state):
        if votes:
            return original(state)
        votes.append(1)
        return next(
            row["pick"]
            for row in state["menu"]
            if row["function"] == "shipping" and row["operation"] == "> → <"
        )

    monkeypatch.setattr(patchloop.panel, "contract_vote", first_bad)
    result = patchloop.repair(
        SHOP, "Fix shipping.", team=True, plan=True, docker=False, attempts=2
    )
    first, second = result["history"]
    assert len(first["regressions"]) == 2 and second["plan"]["signal"] == "regression"
    assert second["plan"]["action"].startswith("focus:")
    assert first["edit"] != second["edit"] and result["verdict"] == "solved"


def test_ambiguity_guard_cannot_be_disabled_by_strategy():
    result = patchloop.repair(
        Path("examples/billing"), "Fix invoice.", team=True, plan=True, docker=False
    )
    assert result["verdict"] == "needs_clarification" and not result["diff"]


@pytest.mark.parametrize("op", ["//", "%"])
def test_zero_divisor_abstains(op):
    parsed = formula("def f(a,b): return a" + op + "b")
    with pytest.raises(ValueError):
        predict(parsed, [1, 0])


def test_incompatible_flags():
    with pytest.raises(ValueError, match="--plan"):
        patchloop.repair(SHOP, "fix", plan=True, team=True, probe=True)


def fake_runner(monkeypatch):
    calls = []

    def run(path, docker):
        assert docker
        calls.append(path.name)
        ok = ">= 100" in (path / "pricing.py").read_text()
        return {
            "status": "pass" if ok else "fail",
            "passed": int(ok),
            "passed_ids": ["threshold"] if ok else [],
            "failed": [] if ok else ["threshold"],
            "log": "public observation",
        }

    monkeypatch.setattr(patchloop, "run_tests", run)
    return calls


def test_deepseek_round_trip_replans_with_shared_budget(monkeypatch):
    tests = fake_runner(monkeypatch)
    monkeypatch.setenv("AGENT_PROVIDER", "deepseek")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "dummy")
    monkeypatch.setenv("AGENT_BASE_URL", "https://example.invalid")
    requests = []
    decisions = []

    def respond(url, **kw):
        req = kw["json"]
        assert url == "https://api.deepseek.com/chat/completions"
        assert (
            req["model"] == "deepseek-flash" and req["thinking"]["type"] == "disabled"
        )
        assert kw["headers"]["Authorization"] == "Bearer dummy"
        assert req["response_format"] == {"type": "json_object"}
        requests.append(req["max_tokens"])
        data = json.loads(req["messages"][1]["content"])
        if "actions" in data:
            decisions.append(data)
            response = {"action": "operators" if len(decisions) == 1 else "expand"}
        else:
            option = next(
                (
                    r
                    for r in data["edits"]
                    if r["operation"] == ("> → <" if len(decisions) == 1 else "> → >=")
                ),
                None,
            )
            assert option
            response = {"pick": option["pick"]}
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={
                "choices": [{"message": {"content": json.dumps(response)}}],
                "usage": {"completion_tokens": 5},
            },
        )

    monkeypatch.setattr(httpx, "post", respond)
    result = patchloop.repair(
        SHOP, "fix shipping", plan=True, team=True, llm=True, budget=40
    )
    assert len(requests) == 8 and result["completion_tokens"] == 40
    assert (
        decisions[1]["signal"] == "fail"
        and decisions[1]["previous"][0]["edit"] == "> → <"
    )
    assert tests == ["base", "0", "1"] and result["verdict"] == "solved"
    assert "dummy" not in str(result)


@pytest.mark.parametrize(
    "response,usage,expected",
    [
        ({"action": "stop"}, 1, "abstained"),
        ({"action": "focus:99"}, 1, "invalid"),
        ({"action": "operators", "cmd": "bad"}, 1, "invalid"),
        ({"action": "operators"}, None, "usage_unavailable"),
        ({"action": "operators"}, 999, "usage_unavailable"),
    ],
)
def test_reject_untrusted_plan_before_panel(monkeypatch, response, usage, expected):
    calls = fake_runner(monkeypatch)
    monkeypatch.setattr(
        planner, "ask", lambda *args: (response, {"completion_tokens": usage})
    )
    result = patchloop.repair(SHOP, "fix", team=True, plan=True, llm=True)
    assert calls == ["base"] and result["verdict"] == expected and not result["diff"]
    assert expected in markdown(result)


def test_budget_blocks_initial_planner(monkeypatch):
    calls = fake_runner(monkeypatch)
    monkeypatch.setattr(planner, "ask", lambda *args: pytest.fail("out of budget"))
    result = patchloop.repair(SHOP, "fix", team=True, plan=True, llm=True, budget=3)
    assert calls == ["base"] and result["verdict"] == "budget_exhausted"
