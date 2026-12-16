from pathlib import Path

import pytest

import live_eval
from context_map import locate
from strategy import assemble, encode_size


def test_multifile_map():
    state = locate(Path("examples/inventory"), "reserve")
    names = [s["name"] for s in state["locations"]]
    assert [names.index("reserve"), names.index("can_reserve")] in state["links"]


def test_helper_promoted(tmp_path):
    (tmp_path / "api.py").write_text(
        "def checkout(): return helper()\n"
        + "".join(f"def noise{i}(): return 1\n" for i in range(8))
    )
    (tmp_path / "util.py").write_text("def helper(): return 2")
    state = locate(tmp_path, "checkout")
    assert state["locations"][2]["name"] == "helper"
    assert state["links"] == [[0, 2]]
    (tmp_path / "other.py").write_text("def helper(): return 0")
    assert locate(tmp_path, "checkout")["links"] == []


def test_edges_cannot_point_to_trimmed_functions():
    state = {
        "locations": [{"code": "x" * 3000}, {"code": "small"}],
        "links": [[0, 1]],
        "history": [],
        "baseline": {"log": ""},
    }
    data = assemble("issue", state, 2100)
    assert list(data["functions"]) == [1] and not data.get("caller_to_callee")
    assert encode_size(data) <= 2100


@pytest.mark.parametrize("case", list(live_eval.MANIFEST))
def test_public_reference(monkeypatch, case, tmp_path):
    def mock(system, data, budget):
        assert budget == 700
        filename, old, new, _ = live_eval.REFERENCE[case]
        i, row = next(
            (i, r)
            for i, r in data["functions"].items()
            if r["path"] == filename and old in r["code"]
        )
        return {
            "action": "patch",
            "id": i,
            "replacement": row["code"].replace(old, new),
        }, {"completion_tokens": 30}

    monkeypatch.setattr(live_eval, "ask", mock)
    result = live_eval.evaluate(case, tmp_path)
    assert result["ast_match"]


def test_ast_mismatch_not_executed(monkeypatch, tmp_path):
    def mock(system, data, budget):
        return {
            "action": "patch",
            "id": 0,
            "replacement": "def amount(count, price): raise RuntimeError()",
        }, {}

    monkeypatch.setattr(live_eval, "ask", mock)
    assert not live_eval.evaluate("cart", tmp_path)["ast_match"]


def test_fixture_change_blocks_request(monkeypatch, tmp_path):
    monkeypatch.setitem(live_eval.MANIFEST["shop"], "issue.txt", "changed")
    monkeypatch.setattr(live_eval, "ask", lambda *a: pytest.fail("should not call"))
    with pytest.raises(ValueError, match="changed"):
        live_eval.evaluate("shop", tmp_path)
