import json
import os
import subprocess
from hashlib import sha256

import pytest

from autonomous import solve
from lite_report import metrics, verify_batch
from repository import docker_gate


def action(kind, file, line, value):
    return {
        "action": kind,
        "edits": [{"file": file, "start": line, "end": line, "code": value}],
    }


def sequence(*actions):
    def call(prompt, context, budget):
        call.history.append(context)
        return actions[len(call.history) - 1], {"completion_tokens": 20}

    call.history = []
    return call


def test_staging_survives_eviction_and_rejects_overlap(tmp_path):
    src = (
        b"def first():\n    return 1\n"
        + b"# spacer\n" * 50
        + b"def last():\n    return 0\n"
    )
    (tmp_path / "both.py").write_bytes(src)
    provider = sequence(
        action("stage", 0, 2, "return 9"),
        action("edit", 0, 2, "return 7"),
        action("stage", 0, 2, "return 3"),
        {"action": "read", "file": 0, "line": 54},
        action("stage", 0, 54, "return 4"),
        {"action": "commit"},
    )
    diff, r = solve(tmp_path, "both.py:2 first", provider=provider, interactive=True)
    assert "return 3" in diff and "return 4" in diff and r["edits"] == 2
    assert "overlapping" in provider.history[2]["observation"]
    assert "return 1" not in provider.history[-1]["windows"][0]
    assert (tmp_path / "both.py").read_bytes() == src


def test_discard_does_not_apply(tmp_path):
    (tmp_path / "both.py").write_bytes(b"def first():\n    return 1\n")
    provider = sequence(
        action("stage", 0, 2, "return 3"), {"action": "discard"}, {"action": "commit"}
    )
    diff, r = solve(tmp_path, "first", provider=provider, steps=3, interactive=True)
    assert not diff and r["status"] == "abstained"


def test_grade_requires_matching_generation(tmp_path):
    change = "+++ b/mod.py\n"
    raw = json.dumps(
        {
            "instance_id": "x",
            "model_name_or_path": "patchloop-repo",
            "model_patch": change,
        }
    ).encode()
    (tmp_path / "repo.jsonl").write_bytes(raw)
    row = {
        "id": "x",
        "base": "sha",
        "status": "applicable",
        "files": ["mod.py"],
        "sha256": sha256(change.encode()).hexdigest(),
    }
    manifest = {"sha256": sha256(raw).hexdigest(), "tasks": [row]}
    (tmp_path / "coverage.json").write_text(json.dumps([row]))
    (tmp_path / "generation.json").write_text(json.dumps(manifest))
    score = tmp_path / "score.json"
    report = {
        "scored": 1,
        "resolved": ["x"],
        "unresolved": [],
        "unscored": [],
        "sha256": manifest["sha256"],
    }
    score.write_text(json.dumps(report))
    assert verify_batch(tmp_path, [("x", "sha")], score)[0][0]["verdict"] == "resolved"
    for bad in ({"sha256": "stale"}, {"unresolved": ["x"]}, {"scored": 0}):
        score.write_text(json.dumps({**report, **bad}))
        with pytest.raises(ValueError):
            verify_batch(tmp_path, [("x", "sha")], score)


def test_infrastructure_failure_keeps_rate_null():
    flags = {"first_hit": 0, "read_hit": False, "changed_hit": False}
    rows = [
        dict(flags, status="applicable", verdict="resolved"),
        dict(flags, status="abstained"),
    ]
    assert metrics(rows)["resolution_rate_including_abstentions"] == 0.5
    assert (
        metrics(rows + [dict(flags, status="checkout_error")])[
            "resolution_rate_including_abstentions"
        ]
        is None
    )


@pytest.mark.skipif(
    os.getenv("GITHUB_ACTIONS") != "true" and os.getenv("PATCHLOOP_DOCKER_TEST") != "1",
    reason="requires Docker",
)
def test_staged_docker_acceptance(tmp_path):
    subprocess.run(
        ["docker", "build", "-t", "patchloop-test", "."], check=True, timeout=240
    )
    root = tmp_path / "src"
    private = tmp_path / "private"
    root.mkdir()
    private.mkdir()
    (root / "api.py").write_bytes(
        b"from core import price\ndef total(n):\n    return price(n) + 3\n"
    )
    (root / "core.py").write_bytes(b"def price(n):\n    return n * 4\n")
    (root / "test_public.py").write_bytes(
        b"from api import total\ndef test_total(): assert total(2)==6\n"
    )
    (private / "test_unseen.py").write_bytes(
        b"from api import total\ndef test_confidential(): assert total(3)==9\n"
    )
    gate = docker_gate(root, diagnostics=True, validation=private)
    provider = sequence(
        action("edit", 0, 3, "return 6"),
        action("stage", 0, 3, "return price(n)"),
        {"action": "follow", "file": 0, "symbol": "price"},
        action("edit", 1, 2, "return n * 3"),
    )
    diff, r = solve(
        root, "api.py:3 total", provider=provider, validator=gate, interactive=True
    )
    assert r["status"] == "regression_passed" and "core.py" in diff
    assert [e["passed"] for e in r["events"] if e["tool"] == "test"] == [False, True]
    assert "independent acceptance rejected" in str(provider.history[1])
    assert "test_confidential" not in str(provider.history) + str(r)
    assert "+ 3" in (root / "api.py").read_text()
