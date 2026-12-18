"""Join filtered generation metrics to the corresponding frozen official result."""

import argparse
import json
from hashlib import sha256
from pathlib import Path


def combine(folder, score):
    data = (folder / "repo.jsonl").read_bytes()
    generated = json.loads((folder / "generation.json").read_bytes())
    if (
        sha256(data).hexdigest() != score["sha256"]
        or generated["sha256"] != score["sha256"]
    ):
        raise ValueError("prediction mismatch")
    tasks = generated["tasks"]
    predictions = [json.loads(line) for line in data.splitlines()]
    ids = [row["instance_id"] for row in predictions]
    if ids != [t["id"] for t in tasks] or len(set(ids)) != len(ids):
        raise ValueError("manifest mismatch")
    outcomes = {
        key: status
        for status in ("resolved", "unresolved", "unscored")
        for key in score[status]
    }
    if set(outcomes) != set(ids) or sum(
        len(score[k]) for k in ("resolved", "unresolved", "unscored")
    ) != len(ids):
        raise ValueError("incomplete or conflicting report")
    cases = []
    for t, pred in zip(tasks, predictions):
        paths = sorted(
            line[6:]
            for line in pred["model_patch"].splitlines()
            if line.startswith("+++ b/")
        )
        if paths != t["files"]:
            raise ValueError("unexpected changed paths")
        cases.append(
            {
                "instance_id": t["id"],
                "base": t["base"],
                "operation": t["attempts"][-1]["rule"],
                "edited_files": paths,
                "edit_count": t["edits"],
                "selected_code_tokens_bge": t["context"]["tokens"],
                "outcome": outcomes[t["id"]],
            }
        )
    return {"prediction_sha256": score["sha256"], "run": score["run"], "cases": cases}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("result", type=Path)
    args = parser.parse_args()
    evidence = combine(args.folder, json.loads(args.result.read_bytes()))
    print(json.dumps(evidence, indent=2))
