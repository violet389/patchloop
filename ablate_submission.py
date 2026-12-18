"""Measure marginal patch contributions after generation with the same official harness."""

import argparse
import json
import re
from pathlib import Path

from lite_report import verify_batch
from portfolio import digest, freeze
from transfer import paths


def split(diff):
    chunks = re.split(r"(?m)(?=^--- a/[\w/-]+\.py\r?$)", diff)
    if len(chunks) != 3 or chunks[0] or len(paths(diff)) != 2:
        raise ValueError("expected two existing modules")
    for part in chunks[1:]:
        (name,) = paths(part)
        if not part.startswith(f"--- a/{name}\n+++ b/{name}\n"):
            raise ValueError("unexpected header")
    return chunks[1:]


def prepare(root, mode, index, key, side, out):
    from blind_batch import SHARDS, population_for

    folder = Path("runs/data")
    folder.mkdir(parents=True, exist_ok=True)
    expected = population_for(mode, folder, folder / "verified.parquet", True)[
        index :: SHARDS[mode]
    ]
    rows, _ = verify_batch(root, [(k, s) for k, _, s, _ in expected])
    (entry,) = [r for r in rows if r["id"] == key and r["status"] == "applicable"]
    (prediction,) = [
        p
        for line in (root / "repo.jsonl").read_bytes().splitlines()
        if (p := json.loads(line))["instance_id"] == key
    ]
    diff = split(prediction["model_patch"])[side]
    record = {
        "id": key,
        "base": entry["base"],
        "files": sorted(paths(diff)),
        "status": "applicable",
        "original": entry["sha256"],
        "sha256": digest(diff.encode()),
    }
    print(json.dumps(record))
    freeze(out, [record], [dict(prediction, model_patch=diff)])


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=["verified", "holdout", "paired"])
    p.add_argument("index", type=int, choices=range(15))
    p.add_argument("key")
    p.add_argument("side", type=int, choices=[0, 1])
    a = p.parse_args()
    prepare(Path("runs/input"), a.mode, a.index, a.key, a.side, Path("runs/batch"))
