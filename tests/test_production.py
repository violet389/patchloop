import json
import os
from pathlib import Path
import shutil
import subprocess

import pytest

from code_index import Index
from patchloop import repair
from swe_lite import aggregate
from paired import ARMS
from reflection import recalled


class Tiny:
    def count(self, text):
        return len(text.split())

    def encode(self, rows):
        class Matrix(list):
            def __matmul__(self, other):
                return [float(x == other) for x in self]

        return Matrix("reserve" in r for r in rows)


def test_budget_graph_and_stack(tmp_path):
    (tmp_path / "api.py").write_text(
        "def first(): return reserve()\ndef reserve(): return 3\ndef third(): return 0\n"
    )
    idx = Index(tmp_path, Tiny())
    s = idx.select("api.py:3: in third", 100)
    assert s["locations"][0]["name"] == "third" and s["context_report"]["edges"] == 1
    assert idx.select("reserve", 1)["locations"] == []
    assert idx.select("reserve", 8)["context_report"]["tokens"] <= 8
    assert idx.select("reserve", 100)["links"]


def test_no_false_benchmark_claim():
    rows = {
        a: [{"id": "r", "rounds": 2, "applicable": True, "context_tokens": 80}]
        for a in ARMS
    }
    assert aggregate(rows)["full"]["resolution_rate"] is None
    reports = {a: {"resolved_ids": ["r"], "unresolved_ids": []} for a in ARMS}
    assert aggregate(rows, reports)["full"]["mean_rounds_on_resolved"] == 2
    reports["single"]["error_ids"] = ["r"]
    with pytest.raises(ValueError):
        aggregate(rows, reports)


def test_public_feedback_is_used(tmp_path):
    from swe_lite import generate

    (tmp_path / "mod.py").write_text("def free(x): return x > 100\n")
    seen = []

    def gate(path, edit, spans):
        seen.append(edit["operation"])
        return {
            "accepted": len(seen) == 2,
            "regressions": ["edge"],
            "log": "mod.py:1: failed",
        }

    candidate, history = generate(
        tmp_path, Index(tmp_path, Tiny()), "free", "full", gate
    )
    assert candidate and len(history) == 2 and len(set(seen)) == 2
    assert history[0]["reflection"]["cause"] == "regression"


def test_lesson_scope(tmp_path):
    db = tmp_path / "lessons.db"
    assert recalled(db, "a", {"avoid": "x", "cause": "regression"}) == {"x"}
    assert not recalled(db, "b")


def test_rollback_and_feedback(tmp_path):
    path = Path("examples/billing")
    before = (path / "billing.py").read_bytes()
    db = tmp_path / "experience.db"
    params = {
        "docker": False,
        "plan": True,
        "team": True,
        "validation_dir": Path("validation/billing"),
        "memory": db,
    }
    r = repair(path, "Fix invoice.", **params)
    assert (path / "billing.py").read_bytes() == before and r["verdict"] == "solved"
    first, last = r["history"]
    assert first["rolled_back"] and first["reflection"]["next"] == "probe"
    assert last["roles"] == ["Planner", "Coder", "Reviewer", "Tester"]
    assert last["validation"]["passed"] == 5 and "test_contract" not in json.dumps(r)
    second = repair(path, "Fix invoice.", **params)
    assert (
        second["avoided_edits"]
        and second["memory_hit"]
        and second["verdict"] == "solved"
    )


@pytest.mark.skipif(
    os.getenv("GITHUB_ACTIONS") != "true" and os.getenv("PATCHLOOP_DOCKER_TEST") != "1",
    reason="opt-in Docker integration",
)
def test_docker_acceptance():
    assert shutil.which("docker")
    subprocess.run(
        ["docker", "build", "-t", "patchloop-test", "."], check=True, timeout=240
    )
    r = repair(
        Path("examples/billing"),
        "Fix invoice.",
        plan=True,
        team=True,
        validation_dir=Path("validation/billing"),
        docker=True,
    )
    assert r["verdict"] == "solved" and r["history"][0]["rolled_back"]
    assert r["history"][-1]["validation"]["passed"] == 5
