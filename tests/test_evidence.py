import json
from hashlib import sha256

import pytest

from evidence import combine


def test_evidence_rejects_cross_run_and_unmatched_files(tmp_path):
    data = json.dumps({"instance_id": "a", "model_patch": "+++ b/a.py\n"}).encode()
    (tmp_path / "repo.jsonl").write_bytes(data)
    digest = sha256(data).hexdigest()
    task = {
        "id": "a",
        "base": "abc",
        "files": ["a.py"],
        "attempts": [{"rule": "edit"}],
        "context": {"tokens": 5},
        "edits": 1,
    }
    manifest = tmp_path / "generation.json"
    manifest.write_text(json.dumps({"sha256": digest, "tasks": [task]}))
    official = {
        "sha256": digest,
        "run": "test",
        "resolved": [],
        "unresolved": ["a"],
        "unscored": [],
    }
    assert combine(tmp_path, official)["cases"][0]["outcome"] == "unresolved"
    for change in ({"sha256": "stale"}, {"resolved": ["a"]}, {"unresolved": []}):
        with pytest.raises(ValueError):
            combine(tmp_path, {**official, **change})
    task["files"] = ["other.py"]
    manifest.write_text(json.dumps({"sha256": digest, "tasks": [task]}))
    with pytest.raises(ValueError):
        combine(tmp_path, official)
