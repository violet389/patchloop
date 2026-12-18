"""Compare file rankings only after freezing both orders for the full population."""

import argparse
import hashlib
import json
from pathlib import Path

from lite_full import population
from transfer import paths


def compare(folder, data):
    import duckdb

    order = population(data)
    rows = []
    hashes = {}
    for i in range(6):
        raw = (folder / f"routes-{i}" / "routes.json").read_bytes()
        hashes[i] = hashlib.sha256(raw).hexdigest()
        part = json.loads(raw)
        if [(r["id"], r["base"]) for r in part] != [
            (k, sha) for k, _, sha, _ in order[i::6]
        ]:
            raise ValueError("mismatched task")
        for r in part:
            if any(
                len(set(r[key])) != len(r[key]) or not 0 < len(r[key]) <= 6
                for key in ["old", "new"]
            ):
                raise ValueError("bad ranking")
        rows.extend(part)
    ref = {
        k: paths(s)
        for k, s in duckdb.connect()
        .execute(
            "select instance_id,patch from read_parquet(?)",
            [str(data / "lite.parquet")],
        )
        .fetchall()
    }

    def hits(r, key, n):
        return len(ref[r["id"]].intersection(r[key][:n]))

    def score(key):
        return {
            **{f"top{n}": sum(hits(r, key, n) > 0 for r in rows) for n in [1, 3, 6]},
            "two_reference_paths_in_six": sum(hits(r, key, 6) > 1 for r in rows),
        }

    return {
        "tasks": len(rows),
        "shard_sha256": hashes,
        "original": score("old"),
        "symbol": score("new"),
        "top1_gains": sorted(
            r["id"] for r in rows if hits(r, "new", 1) > hits(r, "old", 1)
        ),
        "top1_losses": sorted(
            r["id"] for r in rows if hits(r, "new", 1) < hits(r, "old", 1)
        ),
        "changed_orders": sorted(
            [r for r in rows if r["old"] != r["new"]], key=lambda r: r["id"]
        ),
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("folder", type=Path)
    p.add_argument("--data", type=Path, default=Path("runs/data"))
    p.add_argument("--out", type=Path, default=Path("runs/routes-summary.json"))
    a = p.parse_args()
    result = compare(a.folder, a.data)
    a.out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf8", newline="\n")
    print(result["original"], result["symbol"])
