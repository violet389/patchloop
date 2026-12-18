"""Post-development retry on frozen failing scripts; no official grades are read."""

import sys
import tempfile
from pathlib import Path

from blind_batch import SHARDS, population_for
from induction import solve
from lite_full import checkout
from lite_report import frozen_folder, verify_batch
from portfolio import digest, freeze
from transfer import paths


def select(folder, tasks):
    scripts = {}
    for i in range(SHARDS["verified"]):
        frozen = frozen_folder(folder, i)
        rows, _ = verify_batch(
            frozen, [(k, s) for k, _, s, _ in tasks[i :: SHARDS["verified"]]]
        )
        for row in rows:
            trace = row.get("trace", {})
            if trace.get("probe_status") != "repeatable_assertion":
                continue
            probe = trace["probes"][-1]
            if digest(probe["script"].encode()) != probe["sha256"]:
                raise ValueError("script changed")
            scripts[row["id"]] = probe["script"]
    if len(scripts) != 7:
        raise ValueError("unexpected stable script set")
    return [(*t, scripts[t[0]]) for t in tasks if t[0] in scripts]


def retry(i):
    data = Path("runs/data")
    data.mkdir(parents=True, exist_ok=True)
    tasks = population_for("verified", data, data / "verified.parquet", True)
    key, repo, sha, issue, script = select(Path("runs/input"), tasks)[i]
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        checkout(data, repo, sha, root, True)
        root.chmod(0o755)
        diff, trace = solve(root, issue, repo.split("/")[-1], fixed_probe=script)
    row = {"id": key, "base": sha, "status": "abstained", "trace": trace}
    entries = []
    if diff:
        row.update(
            status="applicable", sha256=digest(diff.encode()), files=sorted(paths(diff))
        )
        entries.append(
            {
                "instance_id": key,
                "model_name_or_path": "patchloop-repo",
                "model_patch": diff,
            }
        )
    freeze(Path("runs/batch"), [row], entries)
    print(key, row["status"], trace["probe_status"])


if __name__ == "__main__":
    retry(int(sys.argv[1]))
