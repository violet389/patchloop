"""Immutable replay must not change the verdict of an already scored case."""

import json
from hashlib import sha256

import official


def test_retry_only_unscored(tmp_path, monkeypatch):
    raw = b'{"instance_id":"a"}\n{"instance_id":"b"}\n{"instance_id":"c"}\n'
    (tmp_path / "repo.jsonl").write_bytes(raw)
    original = {
        "run": "first",
        "sha256": sha256(raw).hexdigest(),
        "resolved": ["a"],
        "unresolved": ["c"],
        "unscored": ["b"],
    }
    old = tmp_path / "original.json"
    old.write_text(json.dumps(original))

    def stub(folder, run, timeout):
        assert (folder / "repo.jsonl").read_bytes() == raw.splitlines(True)[1]
        assert timeout > 420
        (folder / "official.json").write_text(
            json.dumps(
                {
                    **official.summarize(
                        ["b"], {"resolved_ids": [], "unresolved_ids": ["b"]}
                    ),
                    "sha256": sha256(raw.splitlines(True)[1]).hexdigest(),
                }
            )
        )

    monkeypatch.setattr(official, "grade", stub)
    official.retry_missing(tmp_path, old, "extended")
    merged = json.loads((tmp_path / "official.json").read_bytes())
    assert merged["resolved"] == ["a"] and merged["unresolved"] == ["b", "c"]
    assert merged["sha256"] == original["sha256"] and merged["retried"] == ["b"]
    assert json.loads(old.read_bytes()) == original
