"""Cohort assignment uses public metadata only. No grading files or reference fields."""

import argparse
import json
import tempfile
from pathlib import Path

from induction import solve
from lite_full import checkout, population
from portfolio import digest, freeze
from transfer import paths

SHARDS = {"verified": 15, "lite": 16, "paired": 3, "holdout": 10}
QUOTAS = {"django/django": 40, "sympy/sympy": 16, "psf/requests": 4}


def select(rows, excluded, quotas=None):
    quotas = quotas or QUOTAS
    chosen = []
    for repo, n in quotas.items():
        pool = [t for t in rows if t[1] == repo and t[0] not in excluded]
        chosen.extend(
            sorted(pool, key=lambda t: digest(("repro-v1:" + t[0]).encode()))[:n]
        )
    if len(chosen) != sum(quotas.values()) or len({r[0] for r in chosen}) != sum(
        quotas.values()
    ):
        raise ValueError("unexpected cohort")
    return chosen


def population_for(mode, folder, verified, download=False):
    if mode == "paired":
        from diagnose import SUITES
        from verified_pairs import tasks

        return [r for r in tasks(verified, download) if r[0] in SUITES]
    lite = population(folder, download)
    if mode == "lite":
        ids = json.loads(Path("lite-open.json").read_bytes())
        selected = [r for r in lite if r[0] in ids]
        if len(ids) != 80 or [t[0] for t in selected] != ids:
            raise ValueError("unexpected fill set")
        return selected
    import duckdb

    from verified_pairs import dataset

    rows = (
        duckdb.connect()
        .execute(
            "select instance_id,repo,base_commit,problem_statement from read_parquet(?) order by instance_id",
            [dataset(verified, download)],
        )
        .fetchall()
    )
    excluded = {row[0] for row in lite} | set(
        json.loads(Path("verified-ids.json").read_bytes())
    )
    original = select(rows, excluded)
    if mode == "holdout":
        return select(
            rows,
            excluded | {row[0] for row in original},
            {"django/django": 12, "sympy/sympy": 8},
        )
    return original


def batch(mode, shard, retained=None, recover=None):
    folder, out = Path("runs/data"), Path("runs/batch")
    if shard not in range(SHARDS[mode]):
        raise ValueError("invalid shard")
    folder.mkdir(exist_ok=True, parents=True)
    rows = population_for(mode, folder, folder / "verified.parquet", True)[
        shard :: SHARDS[mode]
    ]
    if recover is not None:
        from lite_report import verify_batch

        prev, _ = verify_batch(recover, [(k, sha) for k, _, sha, _ in rows])
        rows = [
            item
            for item, record in zip(rows, prev)
            if record.get("error") == "URLError"
            and record["status"] == "inference_error"
        ]
        if not rows:
            raise ValueError("nothing to recover")
    records = []
    predictions = []
    carry = {}
    frozen = {}
    if retained is not None:
        if mode != "lite":
            raise ValueError("retention is only for Lite")
        from lite_report import verify_batch

        previous, _ = verify_batch(retained, [(key, sha) for key, _, sha, _ in rows])
        carry = {r["id"]: r for r in previous}
        for line in (retained / "repo.jsonl").read_bytes().splitlines():
            frozen_row = json.loads(line)
            frozen[frozen_row["instance_id"]] = frozen_row
    for key, repo, sha, issue in rows:
        if key in frozen:
            existing = carry[key]
            existing.pop("verdict", None)
            records.append(existing)
            predictions.append(frozen[key])
            freeze(out, records, predictions)
            continue
        row = {"id": key, "base": sha, "status": "abstained"}
        stage = "checkout"
        try:
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                checkout(folder, repo, sha, root, True)
                root.chmod(0o755)
                stage = "inference"
                engine = solve
                if mode == "paired":
                    from cooperative import solve as engine
                opts = {"prior_trace": carry[key].get("trace")} if key in carry else {}
                diff, trace = engine(root, issue, repo.split("/")[-1], **opts)
                row["trace"] = trace
                if diff:
                    predictions.append(
                        {
                            "instance_id": key,
                            "model_name_or_path": "patchloop-repo",
                            "model_patch": diff,
                        }
                    )
                    row.update(
                        status="applicable",
                        sha256=digest(diff.encode()),
                        files=sorted(paths(diff)),
                    )
        except Exception as exc:  # noqa: BLE001 - isolate and record failures
            row.update(
                status=stage + "_error",
                error=type(exc).__name__,
                detail=str(exc)[:180],
            )
        records.append(row)
        freeze(out, records, predictions)
        print(
            "CASE",
            key,
            row["status"],
            row.get("trace", {}).get("probe_status"),
            row.get("error", ""),
            row.get("detail", ""),
            flush=True,
        )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=list(SHARDS))
    p.add_argument("shard", type=int)
    p.add_argument("--retain", type=Path)
    p.add_argument("--recover", type=Path)
    args = p.parse_args()
    batch(args.mode, args.shard, args.retain, args.recover)
