"""Evaluate a fixed cache-first policy without rerunning identical submissions.

Do not inspect scores until after writing a prediction manifest based on the two
frozen generations. This is a derived statistic, not a new harness run.
"""

import argparse
import hashlib
import json
from pathlib import Path

from compare_lite import population as graded
from lite_full import SHARDS, population
from lite_report import frozen_folder, read_json, verify_batch


def predictions(folder, data):
    tasks = population(data)
    result = {}
    for shard in range(SHARDS):
        batch = frozen_folder(folder, shard)
        rows, _ = verify_batch(
            batch, [(k, sha) for k, _, sha, _ in tasks[shard::SHARDS]]
        )
        if any(r["status"].endswith("_error") for r in rows):
            raise ValueError("incomplete inputs")
        for line in (batch / "repo.jsonl").read_bytes().splitlines():
            obj = json.loads(line)
            result[obj["instance_id"]] = obj
    return result


def freeze(base, new, data, dest):
    old, latest = predictions(base, data), predictions(new, data)
    dest.mkdir(parents=True, exist_ok=True)
    manifest = []
    entries = []
    for key, _, sha, _ in population(data):
        source = "cached" if key in old else "staged" if key in latest else "abstain"
        chosen = old.get(key, latest.get(key))
        digest = None
        if chosen:
            entries.append(chosen)
            digest = hashlib.sha256(chosen["model_patch"].encode()).hexdigest()
        manifest.append({"id": key, "base": sha, "source": source, "sha256": digest})
    raw = b"".join((json.dumps(p, sort_keys=True) + "\n").encode() for p in entries)
    (dest / "repo.jsonl").write_bytes(raw)
    (dest / "selection.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf8", newline="\n"
    )
    return manifest


def estimate(manifest, base, latest):
    before, after = graded(base), graded(latest)
    if sorted(r["id"] for r in manifest) != sorted(before) or set(before) != set(after):
        raise ValueError("different instance set")
    totals = {"cached": 0, "staged": 0, "abstain": 0}
    solved = {"cached": [], "staged": []}
    for m in manifest:
        a, b = before[m["id"]], after[m["id"]]
        if m["base"] != a["base"] or m["base"] != b["base"]:
            raise ValueError("base mismatch")
        expected = (
            "cached"
            if a["status"] == "applicable"
            else "staged"
            if b["status"] == "applicable"
            else "abstain"
        )
        r = a if expected == "cached" else b
        if expected != m["source"] or r.get("sha256") != m["sha256"]:
            raise ValueError("cache priority or hash mismatch")
        totals[expected] += 1
        if r.get("verdict") == "resolved":
            solved[expected].append(m["id"])
    total = sum(map(len, solved.values()))
    return {
        "policy": "Reuse every prior nonempty prediction. Only fill previous abstentions. Hash-matched verdicts, no new harness run.",
        "tasks": len(manifest),
        "counts": totals,
        "resolved_by_source": solved,
        "resolved": total,
        "rate": round(total / len(manifest), 6),
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("cached", type=Path)
    cli.add_argument("staged", type=Path)
    cli.add_argument("--data", type=Path, default=Path("runs/data"))
    cli.add_argument("--dest", type=Path, default=Path("runs/cache-policy"))
    args = cli.parse_args()
    locked = freeze(args.cached, args.staged, args.data, args.dest)
    report = estimate(
        locked,
        read_json(Path("results/third-pass.json")),
        read_json(Path("results/fourth-pass.json")),
    )
    print(json.dumps(report, indent=2))
