"""Reconcile frozen predictions, ablations and official grades after inference."""

import argparse
import re
import tempfile
from collections import Counter
from pathlib import Path

from lite_full import SHARDS, population
from lite_report import audit, frozen_folder, read_json, verify_batch
from official import summarize
from portfolio import digest, select
from transfer import paths


def only(root, name):
    entries = list(root.rglob(name))
    if len(entries) != 1:
        raise ValueError(f"expected one {name} in {root}")
    return entries[0]


def verify_raw(evidence, prior=None):
    grade = read_json(only(evidence, "official.json"))
    suffix = "-retry" if prior else ""
    raw = read_json(only(evidence, f"patchloop-repo.{grade['run']}{suffix}.json"))
    ids = (
        prior["unscored"]
        if prior
        else grade["resolved"] + grade["unresolved"] + grade["unscored"]
    )
    if sorted(raw["submitted_ids"]) != sorted(ids):
        raise ValueError("different harness inputs")
    scores = summarize(ids, raw)
    for label in ("resolved", "unresolved", "unscored"):
        preserved = prior[label] if prior and label != "unscored" else []
        if sorted(grade[label]) != sorted(preserved + scores[label]):
            raise ValueError("raw harness result mismatch")
    return grade


def check_ablation(diff, trials):
    parts = re.split(r"(?m)(?=^--- a/\S+\.py$)", diff)
    if len(parts) != 3 or parts[0] or len(paths(diff)) != 2:
        raise ValueError("not a two-module patch")
    index = {t["sha256"]: t for t in trials if "sha256" in t}
    full = index[digest(diff.encode())]
    if full["failing"] or not full["fixed"] or sorted(paths(diff)) != full["files"]:
        raise ValueError("missing complete fix")
    result = {}
    for side in parts[1:]:
        remaining = paths(side)
        check = index[digest(side.encode())]
        if (
            not check["failing"]
            or check["regressions"]
            or check["files"] != sorted(remaining)
            or len(remaining) != 1
        ):
            raise ValueError("invalid leave-one-out")
        (omitted,) = paths(diff) - remaining
        result[omitted] = check["failing"]
    return result


def diagnostic(root, run, expected):
    results = []
    for batch in sorted(root.glob("frozen-predictions-*")):
        suite = batch.name.removeprefix("frozen-predictions-")
        evidence = root / f"diagnostic-evidence-{suite}"
        (row,) = read_json(batch / "coverage.json")
        key = row["id"]
        filename = (
            only(evidence, "official.json") if row["status"] == "applicable" else None
        )
        rows, sha = verify_batch(batch, [(key, expected[key])], filename)
        report = row["diagnostic"]
        data = {
            "id": key,
            "suite": suite,
            "base": expected[key],
            "workflow": run,
            "batch": sha,
            "baseline": report["baseline"],
            "verdict": "abstained",
            "calls": report["calls"],
            "trials": report["trials"],
        }
        if filename:
            grade = verify_raw(evidence)
            if (
                not grade["run"].startswith(f"agent-{run}-{suite}-")
                or grade["unscored"]
            ):
                raise ValueError("wrong or incomplete grade")
            diff = read_json(batch / "repo.jsonl")["model_patch"]
            failures = check_ablation(diff, report["trials"])
            winner = report["selected"]
            if (
                winner["sha256"] != row["sha256"]
                or winner.get("failures_if_omitted", failures) != failures
            ):
                raise ValueError("selection mismatch")
            data.update(
                verdict=rows[0]["verdict"],
                sha256=row["sha256"],
                method=winner["method"],
                failures_if_omitted=failures,
                files=row["files"],
            )
        elif report["selected"] or row["status"] != "abstained":
            raise ValueError("incomplete selection")
        results.append(data)
    if not results:
        raise ValueError("no diagnostic data")
    return results


def lite(root, data, run):
    tasks = population(data)
    with tempfile.TemporaryDirectory() as tmp:
        for i in range(SHARDS):
            expected = [(key, sha) for key, _, sha, _ in tasks[i::SHARDS]]
            out = Path(tmp) / str(i)
            select(
                [(n, root / n) for n in ("staged-full", "guided-full")],
                expected,
                i,
                out,
            )
            batch = frozen_folder(root / "portfolio-full", i)
            name = f"autonomous-evidence-{i}"
            original = verify_raw(root / "portfolio-full" / name)
            if original["unscored"]:
                verify_raw(root / "portfolio-replay" / name, original)
            for name in ["coverage.json", "repo.jsonl", "generation.json"]:
                if (out / name).read_bytes() != (batch / name).read_bytes():
                    raise ValueError("selection changed")
    report = audit(root / "portfolio-full", data, run, root / "portfolio-replay")
    fields = [
        "tasks",
        "submitted",
        "scored",
        "unresolved",
        "unscored_predictions",
        "abstained",
        "resolved",
        "resolution_rate_including_abstentions",
        "multi_file",
    ]
    rows = report["cases"]
    solved = {row["id"] for row in rows if row.get("verdict") == "resolved"}
    baseline = read_json(Path("results/fourth-pass.json"))
    old = {r["id"] for r in baseline["cases"] if r.get("verdict") == "resolved"}
    if len(rows) != 300 or report["overall"]["unscored_predictions"]:
        raise ValueError("incomplete population")
    return {
        "workflow": report["workflow"],
        "policy": "Fixed staged-first on equal static risk. Both 7B candidate sets precomputed. No grades used during selection. Official harness 5.0.2 on nonempty predictions.",
        "overall": {k: report["overall"][k] for k in fields},
        "multiple_candidates": sum(len(r["candidates"]) > 1 for r in rows),
        "wins_by_source": dict(Counter(r["source"] for r in rows if r["id"] in solved)),
        "multi_file_wins": sum(
            len(r.get("files", [])) > 1 and r["id"] in solved for r in rows
        ),
        "gained": sorted(solved - old),
        "lost": sorted(old - solved),
        "shards": report["shards"],
        "cases": [
            {
                k: r[k]
                for k in ("id", "base", "status", "source", "sha256", "verdict")
                if k in r
            }
            for r in rows
        ],
    }


if __name__ == "__main__":
    import json

    from verified_pairs import tasks

    p = argparse.ArgumentParser()
    p.add_argument("--runs", type=Path, default=Path("runs"))
    p.add_argument("--lite-data", type=Path, default=Path("runs/data"))
    p.add_argument("--verified-data", type=Path, default=Path("runs/verified.parquet"))
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    summary = lite(args.runs, args.lite_data, 50281745612)
    expected = {k: sha for k, _, sha, _ in tasks(args.verified_data)}
    runs = [50283966073, 50284294980, 50284810558]
    groups = [
        diagnostic(args.runs / f"diag-{i}", run, expected)
        for i, run in enumerate(runs, 1)
    ]
    if (
        [len(g) for g in groups] != [3, 3, 1]
        or {r["id"] for r in groups[0]} != {r["id"] for r in groups[1]}
        or groups[2][0]["suite"] != "environment"
    ):
        raise ValueError("incomplete development runs")
    history = [case for group in groups for case in group]
    latest = {r["id"]: r["verdict"] for r in history}
    result = {
        "lite": summary,
        "verified": {
            "protocol": "Targeted development cases. Report latest revision per case, not best-of or full Verified. Each side ablated on development checks only.",
            "latest": latest,
            "history": history,
        },
    }
    args.out.write_bytes((json.dumps(result, indent=2) + "\n").encode())
