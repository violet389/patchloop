from pathlib import Path

import pytest

import patchloop
from engine import index, patch
from runner import run_tests

SHOP = Path("examples/shop")


@pytest.mark.parametrize(
    "case,expected", [("shop", "total >= 100"), ("cart", "count * price")]
)
def test_repair(case, expected):
    src = Path("examples") / case
    before = {p: p.read_bytes() for p in src.glob("*.py")}
    r = patchloop.repair(src, (src / "issue.txt").read_text(), docker=False)
    assert r["verdict"] == "solved" and expected in r["diff"]
    assert len(r["history"]) == 2
    if case == "shop":
        assert len(r["history"][0]["regressions"]) == 2
    assert all(p.read_bytes() == data for p, data in before.items())


def test_budget_stops_after_regression():
    r = patchloop.repair(SHOP, "shipping", docker=False, attempts=1)
    assert r["verdict"] == "exhausted" and not r["diff"]


def test_local_guard(tmp_path):
    with pytest.raises(ValueError):
        patchloop.repair(tmp_path, "test", docker=False)
    with pytest.raises(ValueError):
        patchloop.repair(SHOP, "test", docker=False, llm=True)


def test_index_excludes_tests():
    spans = index(SHOP, "shipping")
    assert {s.name for s in spans} == {"shipping", "checkout"}
    assert spans[0].name == "shipping"


def test_invalid_edit(tmp_path):
    base = tmp_path / "src"
    patchloop.snapshot(SHOP, base)
    spans = index(base, "shipping")
    with pytest.raises(ValueError):
        patch(base, spans, {"id": -1, "replacement": "pass"})
    with pytest.raises(SyntaxError):
        patch(base, spans, {"id": 0, "replacement": "def ?"})


def test_no_tests(tmp_path):
    assert run_tests(tmp_path, False)["status"] == "error"


def test_mocked_model(monkeypatch):
    def fake(prompt, data, budget):
        i, fn = next(
            (k, v) for k, v in data["functions"].items() if v["name"] == "shipping"
        )
        return {"id": i, "replacement": fn["code"].replace("> ", ">= ")}, {
            "completion_tokens": 20
        }

    monkeypatch.setattr(patchloop, "ask", fake)
    monkeypatch.setattr(
        patchloop, "run_tests", lambda path, docker: run_tests(path, False)
    )
    r = patchloop.repair(SHOP, "shipping", llm=True)
    assert (
        r["verdict"] == "solved" and r["history"][0]["usage"]["completion_tokens"] == 20
    )
