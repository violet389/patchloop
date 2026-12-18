"""Validate a frozen run and summarize only the cases actually scored by SWE-bench."""

import argparse
import json
import subprocess
import sys
from hashlib import sha256
from pathlib import Path


def summarize(ids, report):
    expected = set(ids)
    resolved = set(report["resolved_ids"])
    unresolved = set(report["unresolved_ids"])
    errors = (
        set(report.get("error_ids", []))
        | set(report.get("incomplete_ids", []))
        | set(report.get("infra_failure_ids", []))
    )
    if (
        not expected
        or resolved & unresolved
        or not (resolved | unresolved | errors) <= expected
    ):
        raise ValueError("unexpected evaluation identifiers")
    valid = (resolved | unresolved) - errors
    complete = valid == expected
    return {
        "requested": len(ids),
        "scored": len(valid),
        "resolved": sorted(resolved & valid),
        "unresolved": sorted(unresolved & valid),
        "unscored": sorted(expected - valid),
        "rate": len(resolved) / len(expected) if complete else None,
    }


def retry_missing(folder, previous, run):
    """Retry only cases without a verdict. Retain all previously graded outcomes."""
    prior = json.loads(previous.read_bytes())
    raw = (folder / "repo.jsonl").read_bytes()
    if prior["sha256"] != sha256(raw).hexdigest():
        raise ValueError("replay mismatch")
    lines = raw.splitlines(keepends=True)
    ids = [json.loads(row)["instance_id"] for row in lines]
    missing = set(prior["unscored"])
    if not missing or sorted(ids) != sorted(
        prior["resolved"] + prior["unresolved"] + prior["unscored"]
    ):
        raise ValueError("expected complete original report with missing verdicts")
    subset = folder / "retry"
    subset.mkdir(exist_ok=False)
    sub = b"".join(line for line, k in zip(lines, ids) if k in missing)
    (subset / "repo.jsonl").write_bytes(sub)
    (subset / "generation.json").write_text(
        json.dumps(
            {
                "sha256": sha256(sub).hexdigest(),
                "tasks": [{"id": k} for k in ids if k in missing],
            }
        )
    )
    grade(subset, run + "-retry", timeout=1500)
    new = json.loads((subset / "official.json").read_bytes())
    merged = summarize(
        ids, {k + "_ids": prior[k] + new[k] for k in ("resolved", "unresolved")}
    )
    merged.update(
        sha256=prior["sha256"],
        run=run,
        previous=prior["run"],
        retried=sorted(missing),
        retry_sha256=new["sha256"],
    )
    (folder / "official.json").write_text(
        json.dumps(merged, indent=2) + "\n", encoding="utf8"
    )
    print("MERGED_RESULT " + json.dumps(merged))


def grade(folder, run, workers=1, timeout=420, verified=False):
    raw = (folder / "repo.jsonl").read_bytes()
    manifest = json.loads((folder / "generation.json").read_text(encoding="utf8"))
    if sha256(raw).hexdigest() != manifest["sha256"]:
        raise ValueError("prediction file changed")
    ids = [r["id"] for r in manifest["tasks"]]
    entries = [json.loads(line) for line in raw.splitlines()]
    if (
        not entries
        or len(set(ids)) != len(ids)
        or ids != [row["instance_id"] for row in entries]
    ):
        raise ValueError("unpaired tasks")
    if any(
        not row["model_patch"] or row["model_name_or_path"] != "patchloop-repo"
        for row in entries
    ):
        raise ValueError("empty prediction or wrong model name")
    current = Path("logs/run_evaluation") / run / "results.json"
    classic = Path(f"patchloop-repo.{run}.json")
    if current.parent.exists() or classic.exists():
        raise FileExistsError("use a new run id")
    subprocess.run(
        [
            sys.executable,
            "-m",
            "swebench.harness.run_evaluation",
            "--dataset_name",
            "SWE-bench/SWE-bench_Verified" if verified else "SWE-bench/SWE-bench_Lite",
            "--predictions_path",
            str(folder / "repo.jsonl"),
            "--max_workers",
            str(workers),
            "--timeout",
            str(timeout),
            "--run_id",
            run,
            "--instance_ids",
            *ids,
        ],
        check=True,
    )
    path = current if current.exists() else classic
    report = json.loads(path.read_text(encoding="utf8"))
    result = summarize(ids, report)
    result.update(sha256=manifest["sha256"], run=run)
    (folder / "official.json").write_text(
        json.dumps(result, indent=2) + "\n", encoding="utf8"
    )
    print("OFFICIAL_RESULT " + json.dumps(result))
    if result["unscored"]:
        raise SystemExit("Incomplete evaluation")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--folder", type=Path, default=Path("runs/repo"))
    parser.add_argument("--run", required=True)
    parser.add_argument("--workers", type=int, choices=[1, 2], default=1)
    parser.add_argument("--retry-missing", type=Path)
    parser.add_argument("--timeout", type=int, choices=[420, 1200, 1500], default=420)
    parser.add_argument("--verified", action="store_true")
    args = parser.parse_args()
    if args.verified and args.retry_missing:
        parser.error("replay option is for Lite")
    if args.retry_missing:
        retry_missing(args.folder, args.retry_missing, args.run)
    else:
        grade(args.folder, args.run, args.workers, args.timeout, args.verified)
