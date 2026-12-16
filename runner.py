import os
import re
import subprocess
import sys
from pathlib import Path
from uuid import uuid4


def run_tests(path: Path, docker: bool, timeout=45, *, suite=None):
    cmd = [
        "python",
        "-m",
        "pytest",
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
    log = p.stdout + "\n" + p.stderr
    # Only consider pytest's final report, not a traceback or captured print output.
    summary = p.stdout.rsplit("short test summary info", 1)[-1]
    passed_ids = re.findall(r"^PASSED (.+)$", summary, re.MULTILINE)
    failed = re.findall(r"^FAILED (.+?)(?: - |$)", summary, re.MULTILINE)
    count = re.search(r"(\d+) passed", summary)
    passed = int(count[1]) if count else 0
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
        "skipped": bool(
            re.search(
                r"^SKIPPED |^XFAIL |^XPASS |\d+ (?:skipped|xfailed|xpassed)",
                summary,
                re.MULTILINE,
            )
        ),
        "log": log[-2500:].replace(str(path), "<work>"),
    }
