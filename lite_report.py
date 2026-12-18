"""Audit frozen predictions and official results before post-hoc file localization."""

import argparse
import functools
import hashlib
import json
import operator
from collections import Counter
from pathlib import Path

import staged_stats
from lite_full import SHARDS, population
from transfer import paths


def read_json(p):
    return json.loads(p.read_bytes())


def verify_batch(folder, expected, report=None):
    records = read_json(folder / "coverage.json")
    raw = (folder / "repo.jsonl").read_bytes()
    manifest = read_json(folder / "generation.json")
    if hashlib.sha256(raw).hexdigest() != manifest["sha256"]:
        raise ValueError("mismatched prediction archive")
    if [(r["id"], r["base"]) for r in records] != expected:
        raise ValueError("different instances or revisions")
    allowed = {
        "applicable",
        "abstained",
        "checkout_error",
        "index_error",
        "inference_error",
    }
    if any(r["status"] not in allowed for r in records):
        raise ValueError("unexpected generation status")
    proposed = [r for r in records if r["status"] == "applicable"]
    if manifest["tasks"] != proposed:
        raise ValueError("manifest differs from coverage")
    predictions = [json.loads(line) for line in raw.splitlines()]
    ids = [r["id"] for r in proposed]
    if ids != [p["instance_id"] for p in predictions]:
        raise ValueError("missing or duplicated prediction")
    for row, p in zip(proposed, predictions):
        diff = p["model_patch"]
        if (
            not diff
            or p["model_name_or_path"] != "patchloop-repo"
            or hashlib.sha256(diff.encode()).hexdigest() != row["sha256"]
            or set(row["files"]) != paths(diff)
        ):
            raise ValueError("case hash or files changed")
    if report is not None:
        verdict = read_json(report)
        if verdict["sha256"] != manifest["sha256"]:
            raise ValueError("official results from another generation")
        labels = {k: verdict[k] for k in ("resolved", "unresolved", "unscored")}
        all_ids = functools.reduce(operator.iadd, labels.values(), [])
        if sorted(all_ids) != sorted(ids) or verdict["scored"] != len(ids) - len(
            labels["unscored"]
        ):
            raise ValueError("incomplete or conflicting official verdicts")
        for row in proposed:
            row["verdict"] = next(k for k, v in labels.items() if row["id"] in v)
    else:
        for row in proposed:
            row["verdict"] = "unscored"
    return records, manifest["sha256"]


def guided_counts(rows):
    if not any(r.get("engine") in ("guided-7b", "staged-7b") for r in rows):
        return {}
    result = Counter()
    staged = any(r.get("engine") == "staged-7b" for r in rows)
    modes = (
        ("match", "definition", "callee", "search", "caller")
        if staged
        else ("match", "definition", "callee", "search")
    )
    for row in rows:
        if row["status"].endswith("_error"):
            continue
        reads = row.get("reads", [])
        if (
            not reads
            or reads[0]["source"] != "initial"
            or reads[0]["file"] != row["paths"][0]
        ):
            raise ValueError("missing initial observation")
        if (
            list(dict.fromkeys(e["file"] for e in reads)) != row["inspected"]
            or len(reads) != row["actions"].count("read")
            or not set(row.get("files", [])) <= set(row["inspected"])
            or any(e["source"] not in modes for e in reads[1:])
        ):
            raise ValueError("inconsistent navigation")
        for kind in modes:
            result["selected_" + kind] += any(e["source"] == kind for e in reads[1:])
        result["model_read_other_file"] += len(row["inspected"]) > 1
        result["resolved_after_navigation"] += (
            len(reads) > 1 and row.get("verdict") == "resolved"
        )
        result["multi_file_resolved"] += (
            len(row.get("files", [])) > 1 and row.get("verdict") == "resolved"
        )
    return {
        "guided": dict(result),
        **({"staged": staged_stats.stats(rows)} if staged else {}),
    }


def metrics(rows):
    total = len(rows)
    status = Counter(r["status"] for r in rows)
    verdicts = Counter(r.get("verdict") for r in rows)
    failures = sum(v for k, v in status.items() if k.endswith("_error"))
    resolved = verdicts["resolved"]
    scored = resolved + verdicts["unresolved"]
    return {
        **guided_counts(rows),
        "tasks": total,
        "indexed": sum(bool(r.get("paths")) for r in rows),
        "top1": sum(r["first_hit"] == 1 for r in rows),
        "top3": sum(0 < r["first_hit"] <= 3 for r in rows),
        "top6": sum(r["first_hit"] > 0 for r in rows),
        "read_hit": sum(r["read_hit"] for r in rows),
        "changed_file_hit": sum(r["changed_hit"] for r in rows),
        "model_completed": status["abstained"] + status["applicable"],
        "non_initial_exploration": sum(
            any(x in ("search", "follow") for x in r.get("actions", []))
            or r.get("actions", []).count("read") > 1
            for r in rows
        ),
        "model_requested_navigation": sum(
            any(
                a in ("search", "follow")
                or (
                    a == "read" and actions[i - 1] not in ("search", "follow", "replan")
                )
                for i, a in enumerate(actions)
                if i > 0
            )
            for r in rows
            if (actions := r.get("actions", []))
        ),
        "automatic_replan": sum("replan" in r.get("actions", []) for r in rows),
        "inspected_multiple_files": sum(
            len(set(r.get("inspected", []))) > 1 for r in rows
        ),
        "multi_file": sum(len(r.get("files", [])) > 1 for r in rows),
        "input_tokens_reported": sum(r.get("input_tokens", 0) for r in rows),
        "output_tokens_reported": sum(r.get("output_tokens", 0) for r in rows),
        "generation_errors": failures,
        "abstained": status["abstained"],
        "submitted": status["applicable"],
        "scored": scored,
        "unscored_predictions": verdicts["unscored"],
        "unresolved": verdicts["unresolved"],
        "resolved": resolved,
        "resolution_rate_including_abstentions": round(resolved / total, 6)
        if total and not failures and not verdicts["unscored"]
        else None,
    }


def frozen_folder(root, shard):
    # Actions preserves batch/ when the upload also has optional demo paths.
    base = root / f"frozen-predictions-{shard}"
    folders = [p for p in (base, base / "batch") if (p / "repo.jsonl").is_file()]
    if len(folders) != 1:
        raise ValueError("missing or ambiguous prediction layout")
    return folders[0]


def audit(root, data, run, replay=None):
    import duckdb

    tasks = population(data)
    rows = []
    shards = []
    for i in range(SHARDS):
        expected = [(k, sha) for k, _, sha, _ in tasks[i::SHARDS]]
        frozen = frozen_folder(root, i)
        results = list((root / f"autonomous-evidence-{i}").rglob("official.json"))
        if replay:
            overlays = list(
                (replay / f"autonomous-evidence-{i}").rglob("official.json")
            )
            if overlays:
                if len(results) != 1 or len(overlays) != 1:
                    raise ValueError("missing original or ambiguous replay")
                prior = read_json(results[0])
                latest = read_json(overlays[0])
                sub = b"".join(
                    line
                    for line in (frozen / "repo.jsonl")
                    .read_bytes()
                    .splitlines(keepends=True)
                    if json.loads(line)["instance_id"] in prior["unscored"]
                )
                if (
                    latest.get("previous") != prior["run"]
                    or not sub
                    or latest.get("retried") != sorted(prior["unscored"])
                    or latest.get("retry_sha256") != hashlib.sha256(sub).hexdigest()
                    or latest["sha256"] != prior["sha256"]
                    or any(
                        set(prior[k]) - set(latest[k])
                        for k in ("resolved", "unresolved")
                    )
                ):
                    raise ValueError("invalid replay chain")
                results = overlays
        if len(results) > 1:
            raise ValueError("ambiguous grading")
        if results and not read_json(results[0])["run"].startswith(f"agent-{run}-{i}-"):
            raise ValueError("wrong run")
        batch, digest = verify_batch(frozen, expected, results[0] if results else None)
        rows.extend(batch)
        shards.append(
            {
                "shard": i,
                "sha256": digest,
                "grading_run": read_json(results[0])["run"] if results else None,
            }
        )
    engines = {
        r.get("engine", "legacy") for r in rows if not r["status"].endswith("_error")
    }
    if len(engines) != 1 or not engines.issubset({"legacy", "guided-7b", "staged-7b"}):
        raise ValueError("mixed or unknown generator")
    # Only now may the scoring stage read reference paths. Never expose reference code.
    ref = {
        k: paths(diff)
        for k, diff in duckdb.connect()
        .execute(
            "select instance_id,patch from read_parquet(?)",
            [str(data / "lite.parquet")],
        )
        .fetchall()
    }
    repos = {k: repo for k, repo, _, _ in tasks}
    pilot = {k for k, _, _, _ in tasks[::SHARDS][:2]}
    for r in rows:
        key = r["id"]
        r["repo"] = repos[key]
        r["previously_used"] = (
            r["repo"] in {"psf/requests", "pallets/flask", "mwaskom/seaborn"}
            or key in pilot
        )
        r["first_hit"] = next(
            (i for i, p in enumerate(r.get("paths", []), 1) if p in ref[key]), 0
        )
        if engines == {"staged-7b"}:
            r["reference_read_count"] = len(
                ref[key].intersection(r.get("inspected", []))
            )
            r["reference_changed_count"] = len(
                ref[key].intersection(r.get("files", []))
            )
        r["read_hit"] = bool(ref[key].intersection(r.get("inspected", [])))
        r["changed_hit"] = bool(ref[key].intersection(r.get("files", [])))
    return {
        "workflow": f"https://github.com/violet389/patchloop/actions/runs/{run}",
        "generator": "Qwen2.5-Coder-7B-Instruct Q4_K_M, CPU llama.cpp b13435, up to two added reads, staged edits, max 1120 generated tokens per case"
        if engines == {"staged-7b"}
        else "Qwen2.5-Coder-7B-Instruct Q4_K_M, CPU llama.cpp b13435, three actions, max 720 generated tokens per case"
        if engines == {"guided-7b"}
        else "Qwen2.5-Coder-1.5B-Instruct Q4_K_M, CPU llama.cpp b13435, three actions, max 600 generated tokens per case",
        "grading": "swebench==5.0.2, non-empty predictions only. Abstentions count as failures in the separate population metric. No leaderboard submission.",
        "overall": metrics(rows),
        "excluding_prior_development_and_pilot": metrics(
            [r for r in rows if not r["previously_used"]]
        ),
        "by_repo": {
            repo: metrics([r for r in rows if r["repo"] == repo])
            for repo in sorted(set(repos.values()))
        },
        "shards": shards,
        "cases": sorted(rows, key=lambda x: x["id"]),
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("--data", type=Path, default=Path("runs/data"))
    p.add_argument("--run", required=True, type=int)
    p.add_argument("--out", type=Path, default=Path("runs/full-report.json"))
    p.add_argument(
        "--replay", type=Path, help="Supplemental artifacts for a timed-out subset"
    )
    args = p.parse_args()
    result = audit(args.root, args.data, args.run, args.replay)
    print(result["overall"])
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(result, indent=2) + "\n", encoding="utf8", newline="\n"
    )
