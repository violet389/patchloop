"""Targeted development evaluation on public Django issues. Not a blind cohort."""

import argparse
import json
import tempfile
from pathlib import Path

from explorer import Browser
from feedback import sandbox, solve
from lite_full import checkout
from portfolio import freeze
from transfer import paths
from verified_pairs import tasks

SUITES = {
    "django__django-14315": "environment",
    "django__django-14376": "aliases",
    "django__django-15103": "markup",
}


def generate(suite, folder, out):
    folder.mkdir(exist_ok=True, parents=True)
    entries = []
    rows = []
    for key, repo, sha, issue in tasks(folder / "verified.parquet", True):
        if SUITES.get(key) != suite:
            continue
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            checkout(folder, repo, sha, root, True)
            root.chmod(0o755)
            diff, report = solve(
                root,
                Browser(root).texts,
                issue,
                lambda changed, root=root: sandbox(root, suite, changed),
            )
        row = {"id": key, "base": sha, "status": "abstained", "diagnostic": report}
        if diff:
            if len(paths(diff)) != 2:
                raise ValueError("not paired")
            entries.append(
                {
                    "instance_id": key,
                    "model_name_or_path": "patchloop-repo",
                    "model_patch": diff,
                }
            )
            row.update(
                status="applicable",
                files=sorted(paths(diff)),
                sha256=report["selected"]["sha256"],
            )
        print("DEVELOPMENT", json.dumps(row))
        rows.append(row)
    if len(rows) != 1:
        raise ValueError("unknown suite")
    freeze(out, rows, entries)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("suite", choices=list(SUITES.values()))
    generate(p.parse_args().suite, Path("runs/data"), Path("runs/batch"))
