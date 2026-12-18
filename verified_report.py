"""Grade only the specified two-existing-Python-files cohort. Not a Verified leaderboard score."""

import argparse
import json
from pathlib import Path

import duckdb

from lite_report import frozen_folder, metrics, read_json, verify_batch
from verified_pairs import DATASET, PARTS, dataset, footprint, select, tasks


def audit(folder, parquet, run, sites=False):
    mode = "sites" if sites else "linked"
    cases = tasks(parquet)
    if select(parquet) != [r[0] for r in cases]:
        raise ValueError("diagnostic cohort has changed")
    records = []
    shards = []
    for shard in range(PARTS):
        expected = [(k, base) for k, _, base, _ in cases[shard::PARTS]]
        frames = list((folder / f"autonomous-evidence-{shard}").rglob("official.json"))
        if len(frames) > 1:
            raise ValueError("ambiguous verdict")
        verdict = read_json(frames[0]) if frames else {}
        if frames and not verdict["run"].startswith(f"agent-{run}-{shard}-"):
            raise ValueError("different run")
        rows, digest = verify_batch(
            frozen_folder(folder, shard), expected, frames[0] if frames else None
        )
        if any(
            r.get("mode") != mode for r in rows if not r["status"].endswith("_error")
        ):
            raise ValueError("different navigation policy")
        shards.append(
            {"shard": shard, "sha256": digest, "grading_run": verdict.get("run")}
        )
        records.extend(rows)
    refs = {
        k: footprint(d)
        for k, d in duckdb.connect()
        .execute("select instance_id,patch from read_parquet(?)", [dataset(parquet)])
        .fetchall()
    }
    repos = {r[0]: r[1] for r in cases}
    for row in records:
        key = row["id"]
        expected = refs[key]
        row.update(
            repo=repos[key],
            first_hit=next(
                (i for i, p in enumerate(row.get("paths", []), 1) if p in expected), 0
            ),
            reference_read_count=len(expected.intersection(row.get("inspected", []))),
            reference_changed_count=len(expected.intersection(row.get("files", []))),
        )
        row.update(
            read_hit=row["reference_read_count"] > 0,
            changed_hit=row["reference_changed_count"] > 0,
        )
    return {
        "dataset": DATASET,
        "mode": mode,
        "protocol": "Diagnostic cohort selected by reference footprint, two existing Python files. Linked exploration. No reference paths or test patches in prompts. Not a full Verified run.",
        "workflow": f"https://github.com/violet389/patchloop/actions/runs/{run}",
        "shards": shards,
        "overall": metrics(records),
        "by_repo": {
            repo: metrics([r for r in records if r["repo"] == repo])
            for repo in sorted(set(repos.values()))
        },
        "cases": sorted(records, key=lambda r: r["id"]),
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("folder", type=Path)
    p.add_argument("--run", required=True, type=int)
    p.add_argument("--data", type=Path, default=Path("runs/verified.parquet"))
    p.add_argument("--out", type=Path, default=Path("runs/paired-summary.json"))
    p.add_argument("--sites", action="store_true")
    args = p.parse_args()
    result = audit(args.folder, args.data, args.run, args.sites)
    print(result["overall"])
    args.out.write_text(
        json.dumps(result, indent=2) + "\n", encoding="utf8", newline="\n"
    )
