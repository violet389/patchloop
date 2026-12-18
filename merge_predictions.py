"""Apply generation to a predetermined abstention list with no access to scores."""

import json
from pathlib import Path

from blind_batch import SHARDS
from lite_full import SHARDS as LITE_SHARDS
from lite_full import population
from lite_report import frozen_folder, verify_batch
from portfolio import freeze


def read(root, tasks, n):
    rows = {}
    predictions = {}
    for i in range(n):
        batch = frozen_folder(root, i)
        expected = [(k, sha) for k, _, sha, _ in tasks[i::n]]
        records, _ = verify_batch(batch, expected)
        for row in records:
            row.pop("verdict", None)
            if row["id"] in rows:
                raise ValueError("overlap")
            rows[row["id"]] = row
        for line in (batch / "repo.jsonl").read_bytes().splitlines():
            p = json.loads(line)
            predictions[p["instance_id"]] = p
    return rows, predictions


def combine(tasks, prior, extra, open_ids, output, native=None, first=None):
    original, preds = read(prior, tasks, LITE_SHARDS)
    if (
        sorted(key for key, r in original.items() if r["status"] == "abstained")
        != open_ids
    ):
        raise ValueError("open tasks changed")
    new, additions = read(extra, [t for t in tasks if t[0] in open_ids], SHARDS["lite"])
    if set(preds) & set(additions) or set(new) != set(open_ids):
        raise ValueError("would replace a submitted prediction")
    native_ids = set()
    if native:
        initial, retained = read(
            first, [t for t in tasks if t[0] in open_ids], SHARDS["lite"]
        )
        if any(additions.get(k) != p for k, p in retained.items()):
            raise ValueError("replaced first-round patch")
        eligible = [
            r
            for r in initial.values()
            if r["status"] == "abstained"
            and r.get("trace", {}).get("probe_status") == "repeatable_assertion"
        ]
        if len(eligible) != 9:
            raise ValueError("different replay cohort")
        for i, base in enumerate(eligible):
            # The last optional full-function generation timed out in attempt
            # one. If still absent at freeze, keep the existing bounded result.
            if i == 8 and not (native / "frozen-predictions-8").exists():
                print("No native artifact for", base["id"], "keeping the bounded decision")
                continue
            folder = frozen_folder(native, i)
            key = base["id"]
            records, _ = verify_batch(folder, [(key, base["base"])])
            entry = records[0]
            trace = entry["trace"]
            if trace["probes"][-1] != base["trace"]["probes"][-1]:
                raise ValueError("changed reproduction")
            if entry["status"] != "applicable":
                continue
            if not any(
                t.get("red_green") and t.get("sha256") == entry["sha256"]
                for t in trace["trials"]
            ):
                raise ValueError("missing test gate")
            native_ids.add(key)
            additions[key] = json.loads((folder / "repo.jsonl").read_bytes())
            new[key] = entry
    preds.update(additions)
    rows = {}
    for key, _, sha, _ in tasks:
        src = new[key] if key in new else original[key]
        row = {
            "id": key,
            "base": sha,
            "status": src["status"],
            "origin": "native"
            if key in native_ids
            else "generated"
            if key in new
            else "retained",
        }
        if key in preds:
            row.update(sha256=src["sha256"], files=src["files"])
        rows[key] = row
    for i in range(LITE_SHARDS):
        keys = [t[0] for t in tasks[i::LITE_SHARDS]]
        freeze(
            output / f"frozen-predictions-{i}",
            [rows[k] for k in keys],
            [preds[k] for k in keys if k in preds],
        )
    return len(preds)


if __name__ == "__main__":
    print(
        combine(
            population(Path("runs/data"), True),
            Path("runs/prior"),
            Path("runs/extra"),
            json.loads(Path("lite-open.json").read_bytes()),
            Path("runs/combined"),
            Path("runs/native"),
            Path("runs/first"),
        )
    )
