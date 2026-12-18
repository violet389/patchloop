"""Post-freeze scoring only. No solver imports this module; no reference text is emitted."""

import argparse
import json
import re
import subprocess
import tempfile
from pathlib import Path

from blind_batch import SHARDS, population_for
from lite_full import checkout
from lite_report import frozen_folder, verify_batch
from portfolio import digest
from reproduce import fingerprint, run, validate


def checkouts(root, diff, package):
    """Apply all existing in-package Python hunks or decline the comparison."""
    headers = re.findall(r"(?m)^diff --git a/(\S+) b/(\S+)$", diff)
    if len(headers) != diff.count("diff --git "):
        return False
    wanted = []
    for before, after in headers:
        if not after.startswith(package + "/") or not after.endswith(".py"):
            continue
        if (
            before != after
            or not re.fullmatch(r"[\w/-]+\.py", after)
            or not (root / after).is_file()
        ):
            return False
        wanted.append(after)
    if not wanted or re.search(
        r"(?m)^(?:new file mode|deleted file mode|new mode|rename from|copy from|GIT binary patch)",
        diff,
    ):
        return False
    proc = subprocess.run(
        [
            "git",
            "apply",
            "--whitespace=nowarn",
            *("--include=" + n for n in wanted),
            "-",
        ],
        cwd=root,
        input=diff.encode(),
        capture_output=True,
        check=False,
        timeout=15,
    )
    return proc.returncode == 0


def compare(script, package, execute, apply):
    try:
        validate(script, package)
    except (ValueError, SyntaxError):
        return "invalid"
    a = execute()
    if a["state"] not in ("assertion", "error") or not a.get("line"):
        return "base_" + a["state"]
    if fingerprint(a) != fingerprint(execute()):
        return "unstable"
    if not apply():
        return "unsupported_reference"
    after = execute()
    if after["state"] != "pass":
        return "still_failing"
    if execute()["state"] != "pass":
        return "unstable"
    return "assertion_to_pass" if a["state"] == "assertion" else "exception_to_pass"


def audit(mode, root, slot):
    folder = Path("runs/cache")
    folder.mkdir(parents=True, exist_ok=True)
    verified = folder / "verified.parquet"
    tasks = population_for(mode, folder, verified, True)
    rows = []
    for i in range(SHARDS[mode]):
        batch = frozen_folder(root, i)
        records, _ = verify_batch(
            batch, [(k, s) for k, _, s, _ in tasks[i :: SHARDS[mode]]]
        )
        rows.extend(records)
    if len(rows) != len(tasks):
        raise ValueError("missing records")
    # The entire cohort was checked against its frozen manifest before this query.
    import duckdb

    db = duckdb.connect()
    data = folder / "lite.parquet" if mode == "lite" else verified
    src = {k: (r, s) for k, r, s, _ in tasks}
    result = []
    for row in rows[slot::4]:
        key = row["id"]
        repo, sha = src[key]
        package = repo.split("/")[-1]
        trace = row.get("trace", {})
        experiments = trace.get("experiments", [trace])
        labels = []
        for ex in experiments:
            if not ex.get("probes"):
                continue
            probe = ex["probes"][-1]
            script = probe["script"]
            if digest(script.encode()) != probe["sha256"]:
                raise ValueError("script mismatch")
            if probe["base"]["state"] not in ("error", "assertion"):
                labels.append([probe["sha256"], "original_" + probe["base"]["state"]])
                continue
            patch = db.execute(
                "SELECT patch FROM read_parquet(?) WHERE instance_id=?",
                [str(data), key],
            ).fetchone()[0]
            with tempfile.TemporaryDirectory() as tmp:
                work = Path(tmp)
                checkout(folder, repo, sha, work, True)
                work.chmod(0o755)
                status = compare(
                    script,
                    package,
                    lambda work=work, package=package, script=script: run(
                        work, package, script, {}
                    ),
                    lambda work=work, package=package, patch=patch: checkouts(
                        work, patch, package
                    ),
                )
            labels.append([probe["sha256"], status])
        result.append({"id": key, "tests": labels})
    Path(f"runs/{mode}-{slot}.json").write_bytes(json.dumps(result, indent=2).encode())


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=list(SHARDS))
    p.add_argument("slot", type=int, choices=range(4))
    args = p.parse_args()
    audit(args.mode, Path("runs/input"), args.slot)
