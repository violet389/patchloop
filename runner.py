import json
import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

# Pytest's human summary may truncate long names and split parameter IDs at " - ".
# Collect node IDs before formatting, including skips and fixture failures.
PROBE = """
import json, sys, pytest
class Recorder:
    def __init__(self):
        self.passed, self.failed = [], []
        self.skipped = self.error = False
    def pytest_runtest_logreport(self, report):
        if report.skipped or hasattr(report, "wasxfail"):
            self.skipped = True
        elif report.when != "call":
            if report.failed:
                self.error = True
        elif report.passed:
            self.passed.append(report.nodeid)
        elif report.failed:
            self.failed.append(report.nodeid)
recorder = Recorder()
code = pytest.main(sys.argv[1:], plugins=[recorder])
print()
print("PATCHLOOP_RESULTS " + json.dumps(vars(recorder), ensure_ascii=True))
sys.exit(int(code))
"""


def run_tests(path: Path, docker: bool, timeout=45, *, suite=None):
    cmd = [
        "python",
        "-c",
        PROBE,
        "-q",
        "-rA",
        "--color=no",
        "--disable-warnings",
        "--tb=short",
        "-p",
        "no:cacheprovider",
    ]
    if suite:
        cmd.append(suite)
    name = "patchloop-" + uuid4().hex
    if docker:
        cmd = [
            "docker",
            "run",
            "--rm",
            "--name",
            name,
            "--network=none",
            "--read-only",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            "--cpus=1",
            "--memory=512m",
            "--pids-limit=64",
            "--tmpfs",
            "/tmp:size=64m",
            "--mount",
            f"type=bind,source={path},target=/work,readonly",
            "patchloop-test",
            *cmd,
        ]
    else:
        cmd[0] = sys.executable
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper()
        in {
            "PATH",
            "SYSTEMROOT",
            "WINDIR",
            "TEMP",
            "TMP",
            "HOME",
            "USERPROFILE",
            "LOCALAPPDATA",
            "DOCKER_HOST",
            "DOCKER_CONTEXT",
            "DOCKER_CONFIG",
            "PROGRAMDATA",
            "PATHEXT",
        }
    }
    env.update(
        PYTHONDONTWRITEBYTECODE="1", PYTEST_DISABLE_PLUGIN_AUTOLOAD="1", PYTHONUTF8="1"
    )
    try:
        p = subprocess.run(
            cmd,
            check=False,
            cwd=path,
            env=env,
            capture_output=True,
            timeout=timeout,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except subprocess.TimeoutExpired:
        if docker:
            subprocess.run(
                ["docker", "rm", "-f", name],
                timeout=10,
                capture_output=True,
                check=False,
            )
        return {
            "status": "timeout",
            "failed": [],
            "passed_ids": [],
            "passed": 0,
            "log": "timeout",
        }
    output, marker, payload = p.stdout.rpartition("\nPATCHLOOP_RESULTS ")
    log = (output if marker else p.stdout) + "\n" + p.stderr
    try:
        report = json.loads(payload)
        if not isinstance(report, dict) or report["error"]:
            raise ValueError("fixture or recorder failure")
        passed_ids, failed = report["passed"], report["failed"]
        skipped = report["skipped"]
        if not all(
            isinstance(ids, list) and all(isinstance(i, str) for i in ids)
            for ids in (passed_ids, failed)
        ):
            raise ValueError("invalid node IDs")
    except (KeyError, ValueError):
        passed_ids, failed, skipped = [], [], False
    passed = len(passed_ids)
    status = (
        "pass"
        if p.returncode == 0 and passed
        else "fail"
        if p.returncode == 1 and failed
        else "error"
    )
    return {
        "status": status,
        "failed": failed,
        "passed_ids": passed_ids,
        "passed": passed,
        "skipped": skipped,
        "log": log[-2500:].replace(str(path), "<work>"),
    }
