"""File localization on two other repositories. Freeze rankings before scoring."""

import argparse
import json
import re
import tempfile
import urllib.request
import zipfile
from hashlib import sha256
from pathlib import Path

from code_index import Encoder, Index
from swe_lite import DIGEST

REPOS = ("pallets/flask", "mwaskom/seaborn")


def extract(folder, download, root, repo, sha):
    if repo not in REPOS or not re.fullmatch("[0-9a-f]{40}", sha):
        raise ValueError("unknown revision")
    archive = folder / (sha + ".zip")
    if download and not archive.exists():
        with urllib.request.urlopen(
            f"https://codeload.github.com/{repo}/zip/{sha}", timeout=90
        ) as response:
            archive.write_bytes(response.read())
    package = repo.split("/")[1]
    size = 0
    with zipfile.ZipFile(archive) as source:
        if source.comment != sha.encode():
            raise ValueError("wrong checkout")
        for info in source.infolist():
            _, _, name = info.filename.partition("/")
            if not re.fullmatch(rf"(?:src/)?{package}/[\w/]+\.py", name):
                continue
            size += info.file_size
            if size > 16_000_000:
                raise ValueError("source limit")
            dest = root / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(source.read(info))


def connect(folder):
    import duckdb

    dataset = folder / "lite.parquet"
    if sha256(dataset.read_bytes()).hexdigest() != DIGEST:
        raise ValueError("wrong dataset")
    return duckdb.connect().read_parquet(str(dataset))


def freeze(folder, model, output, download):
    tasks = (
        connect(folder)
        .select("repo,instance_id,base_commit,problem_statement")
        .order("instance_id")
        .fetchall()
    )
    encoder = Encoder(model)
    records = {}
    for repo, key, sha, issue in tasks:
        if repo not in REPOS:
            continue
        with tempfile.TemporaryDirectory() as work:
            extract(folder, download, Path(work), repo, sha)
            index = Index(Path(work), encoder)
            if not index.spans:
                raise ValueError("empty index")
            records[key] = {}
            for arm in ("lexical", "hybrid", "focused"):
                ctx = index.select(
                    issue, 4096, hybrid=arm != "lexical", focused=arm == "focused"
                )
                records[key][arm] = list(
                    dict.fromkeys(s["path"] for s in ctx["locations"])
                )
            print(key, len(index.spans), flush=True)
    output.mkdir(parents=True, exist_ok=True)
    pre_tuning = {
        k: {a: v for a, v in row.items() if a != "focused"}
        for k, row in records.items()
    }
    print(
        "original arms",
        sha256(json.dumps(pre_tuning, sort_keys=True).encode()).hexdigest(),
    )
    raw = json.dumps(records, sort_keys=True).encode()
    (output / "rankings.json").write_bytes(raw)
    print("rankings", sha256(raw).hexdigest())


def paths(diff):
    return set(re.findall(r"^\+\+\+ b/(\S+)", diff, re.MULTILINE))


def score(folder, output):
    raw = (output / "rankings.json").read_bytes()
    ranks = json.loads(raw)
    changes = (output / "repo.jsonl").read_bytes()
    manifest = json.loads((output / "generation.json").read_bytes())
    if sha256(changes).hexdigest() != manifest["sha256"]:
        raise ValueError("prediction mismatch")
    proposed = {
        row["instance_id"]: paths(row["model_patch"])
        for row in map(json.loads, changes.splitlines())
    }
    for row in manifest["tasks"]:
        ranks[row["id"]] = {"hybrid": row["ranked_files"]}
    comparison = {}
    for repo in (*REPOS, "psf/requests"):
        gold = (
            connect(folder)
            .filter(f"repo='{repo}'")
            .select("instance_id,patch")
            .fetchall()
        )
        result = {"total": len(gold)}
        for key, diff in gold:
            reference = paths(diff)
            for arm, files in ranks[key].items():
                for k in (1, 3):
                    metric = f"{arm}_top{k}"
                    result[metric] = result.get(metric, 0) + bool(
                        reference.intersection(files[:k])
                    )
            if repo == "psf/requests":
                result["changed_overlap"] = result.get("changed_overlap", 0) + bool(
                    reference & proposed[key]
                )
        comparison[repo] = result
    return {
        "ranking_sha256": sha256(raw).hexdigest(),
        "prediction_sha256": manifest["sha256"],
        "file_hits": comparison,
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--model", type=Path, default=Path("runs/bge"))
    p.add_argument("--data", type=Path, default=Path("runs/data"))
    p.add_argument("--output", type=Path, default=Path("runs/repo"))
    p.add_argument("--download", action="store_true")
    p.add_argument("--score", action="store_true")
    args = p.parse_args()
    if args.score:
        result = json.dumps(score(args.data, args.output), indent=2)
        Path("transfer-results.json").write_text(result + "\n", encoding="utf8")
        print(result)
    else:
        freeze(args.data, args.model, args.output, args.download)
