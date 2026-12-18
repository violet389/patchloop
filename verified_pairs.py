"""Select a diagnostic cohort by footprint. Never return reference paths to generation."""

import argparse
import hashlib
import json
import re
import urllib.request
from pathlib import Path

import duckdb

DATASET = "SWE-bench/SWE-bench_Verified"
VERSION = "78f471bf655a3137b2e8a75af1501690ec009ec3"
DIGEST = "030cfd7f2a704c4c0226e7f104c725a3b41230b1d3517f9c915ad7ea5be3fa25"
INDEX = Path("verified-ids.json")
PARTS = 12


def dataset(path, download=False):
    if download and not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        url = f"https://huggingface.co/datasets/{DATASET}/resolve/{VERSION}/data/test-00000-of-00001.parquet"
        with urllib.request.urlopen(url, timeout=100) as f:
            path.write_bytes(f.read(7000000))
    if hashlib.sha256(path.read_bytes()).hexdigest() != DIGEST:
        raise ValueError("wrong Verified version")
    return str(path)


def footprint(diff):
    names = re.findall(r"^diff --git a/(\S+) b/(\S+)", diff, re.MULTILINE)
    if (
        len(names) != 2
        or diff.count("diff --git ") != 2
        or re.search(r"^(?:---|\+\+\+) /dev/null", diff, re.MULTILINE)
    ):
        return set()
    return {a for a, b in names if a == b and a.endswith(".py")}


def select(path):
    rows = (
        duckdb.connect()
        .execute("SELECT instance_id,patch FROM read_parquet(?)", [dataset(path)])
        .fetchall()
    )
    if len(rows) != 500:
        raise ValueError("wrong population")
    return sorted(k for k, diff in rows if len(footprint(diff)) == 2)


def tasks(path, download=False):
    ids = json.loads(INDEX.read_bytes())
    rows = (
        duckdb.connect()
        .execute(
            "SELECT instance_id,repo,base_commit,problem_statement FROM read_parquet(?) ORDER BY instance_id",
            [dataset(path, download)],
        )
        .fetchall()
    )
    picked = [r for r in rows if r[0] in ids]
    if [r[0] for r in picked] != ids or len(set(ids)) != len(ids):
        raise ValueError("invalid selection")
    return picked


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--data", type=Path, default=Path("runs/verified.parquet"))
    cli = p.add_mutually_exclusive_group(required=True)
    cli.add_argument("--select", action="store_true")
    cli.add_argument("--part", type=int, choices=range(PARTS))
    p.add_argument("--sites", action="store_true")
    args = p.parse_args()
    if args.select:
        picked = select(args.data)
        INDEX.write_text(
            json.dumps(picked, indent=2) + "\n", encoding="utf8", newline="\n"
        )
        print(len(picked))
    else:
        from lite_full import generate

        folder = Path("runs/data")
        folder.mkdir(parents=True, exist_ok=True)
        generate(
            folder,
            Path("runs/batch"),
            args.part,
            True,
            staged=True,
            sites=args.sites,
            cohort=tasks(args.data, True)[args.part :: PARTS],
        )
