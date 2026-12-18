"""Repository planner regression tests without network or a hosted model."""

import json
import os
import subprocess

import pytest

from changes import Edit, Proposal, review, structured
from code_index import Index
from official import grade, summarize
from repository import docker_gate, propose


class Tiny:
    def count(self, text):
        return len(text.split())

    def encode(self, rows):
        class Matrix(list):
            def __matmul__(self, other):
                return [0.0] * len(self)

        return Matrix([0.0] * len(rows))


def module(root, name, text):
    (root / name).write_bytes(text.encode())


def test_relative_alias_does_not_link_unrelated_duplicate(tmp_path):
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    module(
        pkg, "api.py", "from .util import load as fetch\ndef run(): return fetch()\n"
    )
    module(pkg, "util.py", "def load(): return 1\n")
    module(pkg, "other.py", "def load(): return 2\n")
    index = Index(tmp_path, Tiny())
    ctx = index.select("run", 100, focused=True)
    links = [
        (ctx["locations"][a]["path"], ctx["locations"][b]["path"])
        for a, b in ctx["links"]
    ]
    assert links == [("pkg/api.py", "pkg/util.py")]


def test_title_overrides_distractor(tmp_path):
    module(tmp_path, "config.py", "class Settings:\n    def load(self): return 1\n")
    module(tmp_path, "other.py", "class Client:\n    def load(self): return 2\n")
    index = Index(tmp_path, Tiny())
    ctx = index.select("pkg.Settings.load() fails\nother.py:2", 80, focused=True)
    assert ctx["locations"][0]["path"] == "config.py"


@pytest.mark.parametrize(
    "path",
    [
        "../a.py",
        "Tests/a.py",
        "setup.py",
        "a//b.py",
        "tests/a.py",
        "test_x.py",
        "a.txt",
        "/a.py",
    ],
)
def test_file_boundary(tmp_path, path):
    with pytest.raises(ValueError):
        review(tmp_path, Proposal("demo", (Edit(path, "old", "new"),)))


@pytest.mark.parametrize(
    "after", ["async def run(x) -> int:", "def run(x) -> str:", "def run(y) -> int:"]
)
def test_signature_change_fails(tmp_path, after):
    sig = "def run(x) -> int:"
    module(tmp_path, "a.py", sig + " return 2\n")
    with pytest.raises(ValueError, match="contract"):
        review(tmp_path, Proposal("demo", (Edit("a.py", sig, after),)))


def test_atomic_rollback_and_overlap(tmp_path):
    module(tmp_path, "a.py", "def run(x): return x + 1\n")
    module(tmp_path, "b.py", "def run(x): return x + 1\n")
    good = Edit("a.py", "x + 1", "x + 3")
    for bad in (
        Edit("a.py", "+ 1", "+ 2"),
        Edit("b.py", "gone", "missing"),
        Edit("b.py", "return", "break"),
    ):
        with pytest.raises((ValueError, SyntaxError)):
            review(tmp_path, Proposal("demo", (good, bad)))
        assert b"x + 1" in (tmp_path / "a.py").read_bytes()
    with pytest.raises(ValueError):
        structured({"edits": [{"path": "a.py", "before": "1", "after": "2"}]}, {"b.py"})


def test_multifile_retry_uses_only_bounded_feedback(tmp_path):
    module(tmp_path, "a.py", "def one(x): return x + 1\n")
    module(tmp_path, "b.py", "def two(x): return x + 2\n")
    calls = []

    def model(system, context, limit):
        calls.append(context)
        edits = [
            {"path": "a.py", "before": "x + 1", "after": "x - 1"},
            {
                "path": "b.py",
                "before": "x + 2",
                "after": "x - 2" if len(calls) == 2 else "x - 3",
            },
        ]
        return {"edits": edits}, {"completion_tokens": 16}

    diff, report = propose(
        tmp_path,
        Index(tmp_path, Tiny()),
        "one two",
        provider=model,
        validator=lambda changed: "x - 2" in changed["b.py"],
    )
    assert report["status"] == "regression_passed" and report["model_tokens"] == 32
    assert "+++ b/a.py" in diff and "+++ b/b.py" in diff
    assert calls[1]["feedback"] == [
        {"rule": "structured", "result": "regression rejected"}
    ]
    assert "x + 2" in (tmp_path / "b.py").read_text()


def test_offline_rule_and_rejection(tmp_path):
    module(tmp_path, "hooks.py", "def register(cb):\n    hooks.append(cb)\n")
    args = (
        tmp_path,
        Index(tmp_path, Tiny()),
        "register should accept a list of callbacks",
    )
    diff, report = propose(*args)
    assert "extend(" in diff and report["status"] == "applicable"
    diff, report = propose(*args, validator=lambda _: False)
    assert not diff and report["status"] == "abstained"


def test_incomplete_or_tampered_evaluation(tmp_path):
    data = {"resolved_ids": ["a"], "unresolved_ids": ["b"], "error_ids": ["b"]}
    assert summarize(["a", "b"], data)["rate"] is None
    with pytest.raises(ValueError):
        summarize(["a"], data)
    (tmp_path / "generation.json").write_text(json.dumps({"sha256": "wrong"}))
    (tmp_path / "repo.jsonl").write_text("modified")
    with pytest.raises(ValueError, match="changed"):
        grade(tmp_path, "offline")


@pytest.mark.skipif(
    os.getenv("GITHUB_ACTIONS") != "true" and os.getenv("PATCHLOOP_DOCKER_TEST") != "1",
    reason="opt-in Docker",
)
def test_docker_gate_real_multisite(tmp_path):
    subprocess.run(
        ["docker", "build", "-t", "patchloop-test", "."], check=True, timeout=240
    )
    # pytest's private temporary parent can be mode 0700. Bind a readable child.
    tmp_path = tmp_path / "base"
    tmp_path.mkdir(mode=0o755)
    module(tmp_path, "a.py", "def one(): return 1\n")
    module(tmp_path, "b.py", "def two(): return 2\n")
    module(
        tmp_path,
        "test_both.py",
        "import a,b\ndef test_both(): assert (a.one(),b.two()) == (2,3)\n",
    )
    validate = docker_gate(tmp_path)
    assert not validate({"a.py": "def one(): return 2\n"})
    assert validate({"a.py": "def one(): return 2\n", "b.py": "def two(): return 3\n"})
    assert "return 1" in (tmp_path / "a.py").read_text()
