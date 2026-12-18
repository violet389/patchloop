"""Verify frozen tests, candidate provenance, duplicate-free cohorts and Harness judgments."""

import argparse
import json
import tempfile
from collections import Counter
from pathlib import Path

from blind_batch import SHARDS, population_for
from feedback_report import only
from lite_full import SHARDS as LITE_SHARDS
from lite_full import population
from lite_report import frozen_folder, read_json, verify_batch
from merge_predictions import combine, read
from official import summarize
from portfolio import digest

GENERATORS = {
    "verified": 50288564228,
    "holdout": 50289996838,
    "lite": 50288582456,
    "paired": 50288915873,
}


def verify_grade(batch, expected, evidence, run_id, slot):
    raw = (batch / "repo.jsonl").read_bytes()
    if not raw:
        if list(evidence.rglob("official.json")):
            raise ValueError("unexpected grade on abstentions")
        return verify_batch(batch, expected)[0]
    report = only(evidence, "official.json")
    final = read_json(report)
    ids = [json.loads(line)["instance_id"] for line in raw.splitlines()]
    previous = list(evidence.rglob("prior.json"))
    initial = read_json(previous[0]) if previous else final
    if initial["sha256"] != digest(raw) or not initial["run"].startswith(
        f"agent-{run_id}-{slot}-"
    ):
        raise ValueError("grade from different generation")

    def check(name, keys):
        payload = read_json(only(evidence, f"patchloop-repo.{name}.json"))
        if sorted(payload["submitted_ids"]) != sorted(keys):
            raise ValueError("wrong raw submission")
        return summarize(keys, payload)

    grade = check(initial["run"], ids)
    if any(grade[k] != initial[k] for k in grade):
        raise ValueError("mismatched original verdicts")
    if previous:
        missing = grade["unscored"]
        replay = b"".join(
            line
            for line in raw.splitlines(keepends=True)
            if json.loads(line)["instance_id"] in missing
        )
        if (
            not missing
            or final["previous"] != initial["run"]
            or final["retried"] != missing
            or final["retry_sha256"] != digest(replay)
        ):
            raise ValueError("changed retry set")
        updated = check(final["run"] + "-retry", missing)
        for key in ("resolved", "unresolved"):
            if sorted(grade[key] + updated[key]) != final[key]:
                raise ValueError("changed prior result")
    return verify_batch(batch, expected, report)[0]


def audit_labels(root, mode):
    by_id = {}
    for slot in range(4):
        for row in read_json(only(root, f"{mode}-{slot}.json")):
            if row["id"] in by_id:
                raise ValueError("duplicate audit")
            by_id[row["id"]] = row["tests"]
    return by_id


def extract(row, labels):
    t = row.get("trace", {})
    probes = [x["probes"][-1] for x in t.get("experiments", [t]) if x.get("probes")]
    hashes = [digest(p["script"].encode()) for p in probes]
    if hashes != [p["sha256"] for p in probes] or hashes != [p[0] for p in labels]:
        raise ValueError("audited test changed")
    selected = t.get("selected")
    if selected != row.get("sha256"):
        raise ValueError("selection mismatch")
    trial = next(
        (z for z in t.get("trials", []) if selected and z.get("sha256") == selected), {}
    )
    if selected and not trial:
        raise ValueError("missing candidate trial")
    return {
        "id": row["id"],
        "base": row["base"],
        "status": row["status"],
        "sha256": selected,
        "files": row.get("files", []),
        "verdict": row.get("verdict", "not_submitted"),
        "test_status": [p["base"]["state"] for p in probes],
        "posthoc": labels,
        "model_calls": len(t.get("calls", [])),
        "inspected": len(t.get("read", [])),
        "generated_pair": any(
            len(a.get("files", [])) == 2 and a.get("sha256")
            for a in t.get("trials", [])
        )
        or bool(t.get("omit")),
        "local_flip": bool(trial.get("red_green") or trial.get("fixed")),
        "repeatable_assertion": any(
            p.get("repeat", {}).get("state") == p["base"]["state"] == "assertion"
            and p["repeat"].get("line") == p["base"].get("line")
            for p in probes
        ),
    }


def stats(rows):
    wins = [r["id"] for r in rows if r["verdict"] == "resolved"]
    return {
        "tasks": len(rows),
        "submitted": sum(bool(r["sha256"]) for r in rows),
        "unscored": sum(r["verdict"] == "unscored" for r in rows),
        "generation_errors": sum(r["status"].endswith("_error") for r in rows),
        "resolved": len(wins),
        "wins": wins,
        "rate": round(len(wins) / len(rows), 6),
        "two_files_submitted": sum(len(r["files"]) == 2 for r in rows),
        "two_files_solved": [
            r["id"] for r in rows if len(r["files"]) == 2 and r["id"] in wins
        ],
    }


def audit_mode(root, mode, data, verified):
    folder = root / mode
    dataset = population_for(mode, data, verified)
    post = audit_labels(root / "audits", mode)
    if set(post) != {t[0] for t in dataset}:
        raise ValueError("audit coverage")
    results = []
    for i in range(SHARDS[mode]):
        expected = [(k, s) for k, _, s, _ in dataset[i :: SHARDS[mode]]]
        batch = frozen_folder(folder, i)
        rows = verify_grade(
            batch, expected, folder / f"induction-evidence-{i}", GENERATORS[mode], i
        )
        results.extend(extract(r, post[r["id"]]) for r in rows)
    labels = Counter(status for r in results for _, status in r["posthoc"])
    return {
        "run": GENERATORS[mode],
        "summary": stats(results),
        "tests": {
            "cases_with_scripts": sum(bool(r["test_status"]) for r in results),
            "stable_base_assertion_cases": sum(
                r["repeatable_assertion"] for r in results
            ),
            "candidate_flip_cases": sum(r["local_flip"] for r in results),
            "posthoc_script_counts": dict(labels),
            "reference_confirmed_cases": [
                r["id"]
                for r in results
                if any(
                    s in {"assertion_to_pass", "exception_to_pass"}
                    for _, s in r["posthoc"]
                )
            ],
        },
        "inspected_multiple": sum(r["inspected"] > 1 for r in results),
        "valid_pair_generated": sum(r["generated_pair"] for r in results),
        "rows": results,
    }


def ablations(root, source, slot, key, run_id):
    from ablate_submission import split

    original = frozen_folder(root / source, slot)
    (entry,) = [
        item
        for line in (original / "repo.jsonl").read_bytes().splitlines()
        if (item := json.loads(line))["instance_id"] == key
    ]
    (base,) = [
        row["base"] for row in read_json(original / "coverage.json") if row["id"] == key
    ]
    sides = []
    for i, part in enumerate(split(entry["model_patch"])):
        folder = root / f"ablate-{slot}" / f"side-{i}"
        batch = folder / "runs/batch"
        (row,) = verify_grade(batch, [(key, base)], folder, run_id, i)
        if row["original"] != digest(entry["model_patch"].encode()) or row[
            "sha256"
        ] != digest(part.encode()):
            raise ValueError("different ablation")
        sides.append({"file": row["files"][0], "verdict": row["verdict"]})
    return {"id": key, "run": run_id, "single_file": sides}


def retries(root, data, verified):
    from retry_probes import select

    tasks = select(root / "verified", population_for("verified", data, verified))
    labels = audit_labels(root / "audits", "verified")
    folder = root / "retry"
    cases = []
    run_id = 50292165492
    for i, (key, _, sha, _, script) in enumerate(tasks):
        batch = frozen_folder(folder, i)
        (row,) = verify_grade(
            batch, [(key, sha)], folder / f"induction-evidence-{i}", run_id, i
        )
        if row["trace"]["probes"][0]["script"] != script:
            raise ValueError("different reproducer")
        cases.append(extract(row, labels[key]))
    return {"run": run_id, "summary": stats(cases), "rows": cases}


def extension(root, data, run_id):
    tasks = population(data)
    ids = read_json(Path("lite-open.json"))
    ext = root / "extension"
    extra = root / "refill"
    open_tasks = [t for t in tasks if t[0] in ids]
    old, preds = read(root / "lite", open_tasks, SHARDS["lite"])
    new, expanded = read(extra, open_tasks, SHARDS["lite"])
    if any(expanded.get(k) != p or old[k] != new[k] for k, p in preds.items()):
        raise ValueError("replaced previous candidate")
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        dest = Path(tmp)
        combine(tasks, root / "prior", extra, ids, dest, root / "native", root / "lite")
        for i in range(LITE_SHARDS):
            batch = frozen_folder(ext / "fixed-lite", i)
            for file in ["repo.jsonl", "coverage.json", "generation.json"]:
                if (batch / file).read_bytes() != (
                    frozen_folder(dest, i) / file
                ).read_bytes():
                    raise ValueError("frozen extension changed")
            expected = [(k, s) for k, _, s, _ in tasks[i::LITE_SHARDS]]
            records = verify_grade(
                batch, expected, ext / f"autonomous-evidence-{i}", run_id, i
            )
            for r in records:
                r.setdefault("sha256", None)
                r.setdefault("files", [])
                r.setdefault("verdict", "not_submitted")
                if (
                    r["origin"] != "native"
                    and r["id"] in expanded
                    and r["id"] not in preds
                ):
                    r["origin"] = "bounded_refill"
            rows.extend(records)
    old_wins = {
        r["id"]
        for r in read_json(Path("results/feedback.json"))["lite"]["cases"]
        if r.get("verdict") == "resolved"
    }
    summary = stats(rows)
    return {
        "run": run_id,
        "summary": summary,
        "gained": sorted(set(summary["wins"]) - old_wins),
        "lost": sorted(old_wins - set(summary["wins"])),
        "new_submissions": summary["submitted"] - 220,
        "bounded_additions": sum(r["origin"] == "bounded_refill" for r in rows),
        "native_additions": sum(r["origin"] == "native" for r in rows),
        "sources": dict(
            Counter(r["origin"] for r in rows if r["verdict"] == "resolved")
        ),
        "rows": rows,
    }


def followups(root, blind, paired):
    recovery = next(row for row in blind if row["status"] == "inference_error")
    follow = []
    for path, slot, run_id, src in [
        ("recovery", 1, 50294303252, recovery),
        *(("paired-review", i, 50294376926, r) for i, r in enumerate(paired)),
    ]:
        folder = root / path
        rows = verify_grade(
            frozen_folder(folder, slot),
            [(src["id"], src["base"])],
            folder / f"induction-evidence-{slot}",
            run_id,
            slot,
        )
        record = rows[0]
        follow.append(
            {
                "run": run_id,
                "id": src["id"],
                "status": record["status"],
                "verdict": record.get("verdict", "not_submitted"),
                "rejections": [
                    t["reject"] for t in record["trace"]["trials"] if "reject" in t
                ],
            }
        )
    return follow


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--root", type=Path, default=Path("runs/induced"))
    p.add_argument("--data", type=Path, default=Path("runs/data"))
    p.add_argument("--verified", type=Path, default=Path("runs/verified.parquet"))
    p.add_argument("--extension", type=int)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    result = {
        m: audit_mode(args.root, m, args.data, args.verified)
        for m in GENERATORS
        if m != "lite" or args.extension
    }
    blind = result["verified"]["rows"] + result["holdout"]["rows"]
    if len({r["id"] for r in blind}) != 80:
        raise ValueError("cohort overlap")
    result["blind_aggregate"] = stats(blind)
    result["ablations"] = [
        ablations(args.root, "verified", 6, "django__django-16569", 50291100708),
        ablations(args.root, "verified", 14, "django__django-12143", 50291964094),
    ]
    result["retry"] = retries(args.root, args.data, args.verified)
    if args.extension:
        result["followups"] = followups(args.root, blind, result["paired"]["rows"])
        result["full_lite"] = extension(args.root, args.data, args.extension)
    args.out.write_bytes((json.dumps(result, indent=2) + "\n").encode())
