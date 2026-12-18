"""Pinned Requests slice of SWE-bench Lite. Generate in isolation, grade separately."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import statistics
import subprocess
import sys
import tempfile
import urllib.request
import zipfile

from code_index import Encoder, Index
from engine import Span, candidates, patch
from paired import ARMS
import planner
import team
from structural import expanded
from reflection import learn

DATA = "https://huggingface.co/datasets/SWE-bench/SWE-bench_Lite/resolve/b0dde1093fe417d83b7184254edf8199c1f0dff5/data/test-00000-of-00001.parquet"
DIGEST = "438e281d80587aa7be470896ce410557002fde02d2ceee3e099331d308f62dd3"


def dataset(folder, download=False):
    folder.mkdir(parents=True, exist_ok=True)
    src = folder / "lite.parquet"
    if download and not src.exists():
        with urllib.request.urlopen(DATA, timeout=120) as r:
            src.write_bytes(r.read())
    if sha256(src.read_bytes()).hexdigest() != DIGEST:
        raise ValueError("unexpected dataset")
    return src


def inputs(folder, download=False):
    import duckdb

    src = dataset(folder, download)
    # Do not request reference patches, test patches, hints or grading metadata.
    rows = (
        duckdb.connect()
        .execute(
            "select instance_id,base_commit,problem_statement from read_parquet(?) where repo='psf/requests' order by instance_id",
            [str(src)],
        )
        .fetchall()
    )
    if len(rows) != 6:
        raise ValueError("wrong subset")
    for instance, sha, issue in rows:
        if not re.fullmatch("[a-f0-9]{40}", sha):
            raise ValueError("bad revision")
        archive = folder / (sha + ".zip")
        if download and not archive.exists():
            with urllib.request.urlopen(
                "https://codeload.github.com/psf/requests/zip/" + sha, timeout=120
            ) as r:
                archive.write_bytes(r.read())
        yield instance, sha, issue, archive


def materialize(archive, sha, root):
    with zipfile.ZipFile(archive) as repo:
        if repo.comment != sha.encode():
            raise ValueError("revision mismatch")
        size = 0
        for info in repo.infolist():
            if not info.filename.startswith(
                f"requests-{sha}/requests/"
            ) or not info.filename.endswith(".py"):
                continue
            name = info.filename.split("/", 1)[1]
            if not re.fullmatch(r"[a-zA-Z0-9_/]+\.py", name) or "/packages/" in name:
                continue
            size += info.file_size
            if size > 16000000:
                raise ValueError("unexpected source size")
            f = root / name
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(repo.read(info))


def generate(root, index, issue, arm, public=None):
    hybrid, multi, reflect = ARMS[arm]
    tried = set()
    history = []
    for _ in range(3):
        signal = (
            issue
            if not reflect or not history
            else issue + " " + history[-1]["target"] + " " + history[-1].get("log", "")
        )
        ctx = index.select(signal, 2048, hybrid=hybrid)
        spans = [Span(**v) for v in ctx["locations"]]
        actions, menu = team.shortlist(spans, candidates(spans), set(tried))
        strategy = planner.choose(
            spans, issue, history if reflect else [], bool(menu), False, False, 0, 16000
        )
        if strategy["action"] == "expand":
            actions, menu = team.shortlist(spans, expanded(spans), set(tried))
        if not menu:
            break
        if multi:
            pick, _ = team.decide(
                menu,
                issue,
                {"baseline": {"log": ""}, "history": history if reflect else []},
                16000,
                4096,
                False,
                False,
            )
        else:
            pick = menu[0]["pick"]
        if pick < 0:
            break
        edit = actions[pick]
        span = spans[edit["id"]]
        key = team.action_key(span, edit)
        tried.add(key)
        entry = {
            "target": span.name,
            "path": span.path,
            "tokens": ctx["context_report"]["tokens"],
            "strategy": strategy["action"],
            "edit": key,
        }
        history.append(entry)
        with tempfile.TemporaryDirectory() as tmp:
            trial = Path(tmp)
            path = trial / span.path
            path.parent.mkdir(parents=True, exist_ok=True)
            old = (root / span.path).read_bytes()
            path.write_bytes(old)
            try:
                diff = patch(trial, spans, edit)
                path.write_bytes(old)
                valid = subprocess.run(
                    ["git", "apply", "--check", "--whitespace=nowarn", "-"],
                    cwd=trial,
                    input=diff.encode(),
                    capture_output=True,
                    timeout=10,
                    check=False,
                )
                if valid.returncode:
                    raise ValueError("not applicable")
                if public:
                    result = public(span.path, edit, spans)
                    if not result["accepted"]:
                        entry.update(
                            status="fail",
                            feedback="Public checks failed",
                            log=result["log"],
                            regressions=result["regressions"],
                        )
                        if reflect:
                            entry["reflection"] = learn(entry)
                        continue
                entry["status"] = "applicable"
                return diff, history
            except (ValueError, IndexError, SyntaxError):
                entry.update(
                    status="invalid", feedback="Patch rejected during static validation"
                )
                if reflect:
                    entry["reflection"] = learn(entry)
    return "", history


def public_checks(root, checks):
    """Optional operator-written reproductions, never the benchmark's hidden tests."""
    from patchloop import snapshot
    from runner import run_tests
    from strategy import verify_results
    import shutil

    if not checks.is_dir() or not any(checks.glob("test_*.py")):
        raise ValueError("expected independently authored public tests for every case")

    def run(edit=None, spans=None):
        with tempfile.TemporaryDirectory() as tmp:
            trial = Path(tmp) / "work"
            shutil.copytree(root, trial)
            snapshot(checks, trial / "public_checks")
            if edit:
                patch(trial, spans, edit)
            return run_tests(trial, True, suite="public_checks")

    baseline = run()
    if (
        baseline["status"] != "fail"
        or not baseline["failed"]
        or baseline.get("skipped")
    ):
        raise ValueError(
            "reproduction must fail on the baseline without collection errors"
        )

    def check(path, edit, spans):
        trial = run(edit, spans)
        ok = verify_results(baseline, trial) and not trial.get("skipped")
        return {
            "accepted": ok,
            "regressions": trial["regressions"],
            "log": trial["log"][-600:],
        }

    return check


def generate_all(folder, model, output, download, repro=None):
    encoder = Encoder(model)
    data = {a: [] for a in ARMS}
    output.mkdir(parents=True, exist_ok=True)
    predictions = {a: [] for a in ARMS}
    for instance, sha, issue, archive in inputs(folder, download):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            materialize(archive, sha, root)
            index = Index(root, encoder)
            verify = public_checks(root, repro / instance) if repro else None
            for arm in ARMS:
                diff, history = generate(root, index, issue, arm, verify)
                for h in history:
                    h.pop("log", None)
                predictions[arm].append(
                    {
                        "instance_id": instance,
                        "model_name_or_path": "patchloop-" + arm,
                        "model_patch": diff,
                    }
                )
                data[arm].append(
                    {
                        "id": instance,
                        "base": sha,
                        "applicable": bool(diff),
                        "rounds": len(history),
                        "context_tokens": sum(h["tokens"] for h in history),
                        "llm_tokens": 0,
                        "trace": history,
                    }
                )
            print(instance, len(index.spans), flush=True)
    for arm, rows in predictions.items():
        (output / (arm + ".jsonl")).write_text(
            "".join(json.dumps(row) + "\n" for row in rows), encoding="utf8"
        )
    (output / "runs.json").write_text(
        json.dumps(data, indent=2) + "\n", encoding="utf8"
    )
    return data


def aggregate(data, reports=None):
    summary = {}
    ids = {r["id"] for r in data["full"]}
    for arm, rows in data.items():
        if not ids or {r["id"] for r in rows} != ids or len(rows) != len(ids):
            raise ValueError("unpaired results")
        rate = None
        solved = None
        mean_solved = None
        if reports is not None:
            report = reports[arm]
            resolved = set(report["resolved_ids"])
            unresolved = set(report["unresolved_ids"])
            if (
                resolved & unresolved
                or (resolved | unresolved) != ids
                or report.get("error_ids")
                or report.get("incomplete_ids")
                or report.get("infra_failure_ids")
                or any(not r["applicable"] and r["id"] in resolved for r in rows)
            ):
                raise ValueError("partial or inconsistent official report")
            solved = len(resolved)
            rate = solved / len(rows)
            if solved:
                mean_solved = statistics.mean(
                    r["rounds"] for r in rows if r["id"] in resolved
                )
        summary[arm] = {
            "n": len(ids),
            "applicable": sum(r["applicable"] for r in rows),
            "resolved": solved,
            "resolution_rate": rate,
            "mean_rounds_on_resolved": mean_solved,
            "mean_generation_rounds": statistics.mean(r["rounds"] for r in rows),
            "mean_context_tokens": statistics.mean(r["context_tokens"] for r in rows),
            "llm_tokens": 0,
        }
    return summary


def grade(directory, run_id):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,48}", run_id):
        raise ValueError("bad run id")
    data = json.loads((directory / "runs.json").read_text())
    reports = {}
    for arm in ARMS:
        name = run_id + "-" + arm
        result = Path(f"patchloop-{arm}.{name}.json")
        current = Path("logs/run_evaluation") / name / "results.json"
        if result.exists() or current.parent.exists():
            raise FileExistsError("choose a new run ID")
        subprocess.run(
            [
                sys.executable,
                "-m",
                "swebench.harness.run_evaluation",
                "--dataset_name",
                "princeton-nlp/SWE-bench_Lite",
                "--predictions_path",
                str(directory / (arm + ".jsonl")),
                "--max_workers",
                "1",
                "--run_id",
                name,
                "--instance_ids",
                *[row["id"] for row in data[arm]],
            ],
            check=True,
        )
        reports[arm] = json.loads(
            (current if current.exists() else result).read_text(encoding="utf8")
        )
    return aggregate(data, reports)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, default=Path("runs/data"))
    parser.add_argument("--output", type=Path, default=Path("runs/lite"))
    parser.add_argument("--model", type=Path, default=Path("runs/bge"))
    parser.add_argument("--download", action="store_true")
    parser.add_argument(
        "--repro",
        type=Path,
        help="Independent visible pytest suites per instance; requires Docker",
    )
    parser.add_argument("--grade", metavar="NEW_RUN_ID")
    args = parser.parse_args()
    if args.grade:
        report = grade(args.output, args.grade)
        name = "graded.json"
    else:
        report = aggregate(
            generate_all(args.data, args.model, args.output, args.download, args.repro)
        )
        name = "generation.json"
    (args.output / name).write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf8"
    )
    print(report)
