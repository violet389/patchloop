"""Freeze a verdict-blind portfolio of precomputed candidate patches."""

import hashlib
import json
import re
import sys
from pathlib import Path

from lite_full import SHARDS, population
from lite_report import frozen_folder, verify_batch


def digest(data):
    return hashlib.sha256(data).hexdigest()


def freeze(out, rows, predictions):
    out.mkdir(parents=True, exist_ok=True)
    raw = b"".join((json.dumps(p, sort_keys=True) + "\n").encode() for p in predictions)
    (out / "repo.jsonl").write_bytes(raw)
    (out / "coverage.json").write_bytes(json.dumps(rows, indent=2).encode())
    manifest = {
        "sha256": digest(raw),
        "tasks": [r for r in rows if r["status"] == "applicable"],
    }
    (out / "generation.json").write_bytes(json.dumps(manifest).encode())
    verify_batch(out, [(r["id"], r["base"]) for r in rows])


def risk(diff):
    adds = [
        line[1:].strip()
        for line in diff.splitlines()
        if line.startswith("+") and not line.startswith("+++ ")
    ]
    removed = [
        line[1:].strip()
        for line in diff.splitlines()
        if line.startswith("-") and not line.startswith("--- ")
    ]
    code = lambda lines: [s for s in lines if s and not s.startswith("#")]
    empty_change = code(adds) == code(removed)
    speculative = any(
        re.search(r"^(?:pass$|\.\.\.$|raise NotImplementedError|#\s*(?:TODO|FIXME))", s)
        for s in adds
    )
    return 4 * empty_change + 2 * speculative + int(len(adds) + len(removed) > 80)


def select(sources, expected, shard, out):
    pools = []
    for name, root in sources:
        batch = frozen_folder(root, shard)
        records, sha = verify_batch(batch, expected)
        if any(r["status"].endswith("_error") for r in records):
            raise ValueError("incomplete source")
        by_id = {r["id"]: r for r in records}
        items = {}
        for line in (batch / "repo.jsonl").read_bytes().splitlines():
            pred = json.loads(line)
            key = pred["instance_id"]
            items[key] = (
                {
                    "source": name,
                    "batch": sha,
                    "risk": risk(pred["model_patch"]),
                    "sha256": by_id[key]["sha256"],
                },
                pred,
                by_id[key]["files"],
            )
        pools.append(items)
    rows, preds = [], []
    for key, base in expected:
        choices = [pool[key] for pool in pools if key in pool]
        row = {
            "id": key,
            "base": base,
            "status": "abstained",
            "candidates": [item[0] for item in choices],
        }
        if choices:
            info, pred, files = min(choices, key=lambda item: item[0]["risk"])
            row.update(
                status="applicable",
                files=files,
                source=info["source"],
                sha256=info["sha256"],
            )
            preds.append(pred)
        rows.append(row)
    freeze(out, rows, preds)
    return rows


if __name__ == "__main__":
    i = int(sys.argv[1])
    if i not in range(SHARDS):
        raise ValueError("invalid shard")
    root = Path("runs")
    (root / "data").mkdir(exist_ok=True)
    tasks = population(root / "data", True)[i::SHARDS]
    select(
        [(n, root / n) for n in ("staged-full", "guided-full")],
        [(k, sha) for k, _, sha, _ in tasks],
        i,
        root / "batch",
    )
