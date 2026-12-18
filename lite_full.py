"""SWE-bench Lite population run. Generation never selects the reference columns."""

import argparse
import hashlib
import json
import re
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

from autonomous import solve
from explorer import Browser
from swe_lite import dataset

SHARDS = 15
PACKAGES = {
    "django": "django",
    "pytest": "src",
    "flask": "src",
    "scikit-learn": "sklearn",
    "matplotlib": "lib",
    "pylint": "pylint",
    "requests": "requests",
    "xarray": "xarray",
    "sphinx": "sphinx",
    "sympy": "sympy",
    "astropy": "astropy",
    "seaborn": "seaborn",
}


def population(folder, download=False):
    import duckdb

    rows = (
        duckdb.connect()
        .execute(
            "select instance_id,repo,base_commit,problem_statement from read_parquet(?) order by instance_id",
            [str(dataset(folder, download))],
        )
        .fetchall()
    )
    if len(rows) != 300 or len({r[0] for r in rows}) != 300:
        raise ValueError("expected 300 unique Lite cases")
    return rows


def checkout(folder, repo, sha, root, download):
    if not re.fullmatch(r"[\w-]+/[\w-]+", repo) or not re.fullmatch(
        "[a-f0-9]{40}", sha
    ):
        raise ValueError("bad repository")
    package = PACKAGES[repo.split("/")[1]]
    archive = folder / (sha + ".zip")
    if download and not archive.exists():
        for attempt in range(3):
            try:
                with urllib.request.urlopen(
                    f"https://codeload.github.com/{repo}/zip/{sha}", timeout=75
                ) as stream:
                    data = stream.read(130_000_001)
                    if len(data) > 130_000_000:
                        raise ValueError("oversized archive")
                    archive.write_bytes(data)
                break
            except OSError:
                if attempt == 2:
                    raise
                time.sleep(3 * (attempt + 1))
    with zipfile.ZipFile(archive) as z:
        if z.comment != sha.encode():
            raise ValueError("bad checkout")
        size = 0
        for item in z.infolist():
            name = item.filename.partition("/")[2]
            if not re.fullmatch(r"[\w/-]+\.py", name) or not name.startswith(
                package + "/"
            ):
                continue
            if any(
                p in {"test", "tests", "vendor", "migrations"} or p.startswith("test_")
                for p in name.split("/")
            ):
                continue
            if item.file_size > 1_000_000:
                continue
            size += item.file_size
            if size > 60_000_000:
                raise ValueError("source limit")
            target = root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(z.read(item))


def generate(
    folder,
    out,
    shard,
    download,
    limit=None,
    guided=False,
    staged=False,
    cohort=None,
    sites=False,
):
    if not 0 <= shard < SHARDS:
        raise ValueError("bad shard")
    tasks = (
        population(folder, download)[shard::SHARDS][:limit]
        if cohort is None
        else cohort
    )
    out.mkdir(parents=True, exist_ok=True)
    summary = []
    predictions = []
    for key, repo, sha, issue in tasks:
        rec = {"id": key, "base": sha}
        stage = "checkout"
        try:
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                checkout(folder, repo, sha, root, download)
                stage = "index"
                browser = Browser(root)
                ranked = browser.search(issue[:12000])
                if not ranked:
                    raise ValueError("empty index")
                rec.update(paths=[p for p, _ in ranked])
                stage = "inference"
                if staged:
                    from staged import ENGINE, repair

                    rec["engine"] = ENGINE
                    if cohort is not None:
                        rec["mode"] = "sites" if sites else "linked"
                    diff, report = repair(
                        root,
                        issue,
                        browser=browser,
                        linked=cohort is not None,
                        sites=sites,
                    )
                    rec["reads"] = [e for e in report["events"] if e["tool"] == "read"]
                    rec["trace"] = report["events"]
                elif guided:
                    from guided import repair

                    rec["engine"] = "guided-7b"
                    diff, report = repair(
                        root, issue, browser=browser, steps=3, budget=720
                    )
                    rec["reads"] = [e for e in report["events"] if e["tool"] == "read"]
                else:
                    diff, report = solve(
                        root, issue, steps=3, budget=600, browser=browser
                    )
                rec.update(
                    status=report["status"],
                    actions=[e["tool"] for e in report["events"]],
                    rejects=[
                        e["reason"] for e in report["events"] if e["tool"] == "reject"
                    ],
                    inspected=list(
                        dict.fromkeys(
                            e["file"] for e in report["events"] if e["tool"] == "read"
                        )
                    ),
                    input_tokens=report["prompt_tokens"],
                    output_tokens=report["completion_tokens"],
                )
                if diff:
                    rec["files"] = report["files"]
                    rec["sha256"] = hashlib.sha256(diff.encode()).hexdigest()
                    predictions.append(
                        {
                            "model_name_or_path": "patchloop-repo",
                            "instance_id": key,
                            "model_patch": diff,
                        }
                    )
        except Exception as exc:  # noqa: BLE001 - isolate and count every failed instance
            rec.update(status=stage + "_error", error=type(exc).__name__)
            if isinstance(exc, ValueError) and str(exc) in (
                "bad checkout",
                "source limit",
                "empty index",
                "invalid model usage",
            ):
                rec["detail"] = str(exc)
        summary.append(rec)
        print("LITE_CASE " + json.dumps(rec, separators=(",", ":")), flush=True)
        raw = b"".join(
            (json.dumps(p, sort_keys=True) + "\n").encode() for p in predictions
        )
        (out / "repo.jsonl").write_bytes(raw)
        (out / "generation.json").write_text(
            json.dumps(
                {
                    "sha256": hashlib.sha256(raw).hexdigest(),
                    "tasks": [s for s in summary if s["status"] == "applicable"],
                }
            ),
            encoding="utf8",
        )
        (out / "coverage.json").write_text(
            json.dumps(summary, indent=2), encoding="utf8"
        )
    return summary


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--data", type=Path, default=Path("runs/data"))
    p.add_argument("--output", type=Path, default=Path("runs/batch"))
    p.add_argument("--shard", required=True, type=int)
    p.add_argument("--limit", type=int)
    p.add_argument("--download", action="store_true")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--guided", action="store_true")
    mode.add_argument("--staged", action="store_true")
    args = p.parse_args()
    generate(
        args.data,
        args.output,
        args.shard,
        args.download,
        args.limit,
        args.guided,
        args.staged,
    )
