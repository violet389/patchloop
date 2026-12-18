"""Audit staged action logs after the generator has frozen its single prediction per issue."""

from collections import Counter


def check(row):
    trace = row["trace"]
    if row["actions"] != [e["tool"] for e in trace] or row["reads"] != [
        e for e in trace if e["tool"] == "read"
    ]:
        raise ValueError("inconsistent stage log")
    if row["rejects"] != [e["reason"] for e in trace if e["tool"] == "reject"]:
        raise ValueError("inconsistent rejection log")
    plan, commit, windows, last, rolled = None, None, [], None, False
    for e in trace:
        tool = e["tool"]
        if tool == "read":
            if (
                plan
                or len(windows) >= 3
                or not 1 <= e["start"] <= e["line"] <= e["end"]
            ):
                raise ValueError("invalid inspection")
            windows.append(e["file"])
        elif tool == "plan":
            if (
                plan
                or e["primary"] not in range(len(windows))
                or (
                    e["secondary"] is not None
                    and (
                        e["secondary"] == e["primary"]
                        or e["secondary"] not in range(len(windows))
                    )
                )
            ):
                raise ValueError("invalid plan")
            plan = e
        elif tool == "generate":
            if (
                not plan
                or e["format"] not in ("snippet", "line", "native")
                or e["phase"] != (2 if commit else 1)
                or e["window"] != plan["secondary" if commit else "primary"]
            ):
                raise ValueError("unplanned generation")
            last = e
        elif tool in ("stage", "compose"):
            if (
                not last
                or tool != ("compose" if commit else "stage")
                or (commit and commit["tool"] != "stage")
            ):
                raise ValueError("unplanned commit")
            files = set(commit["files"] if commit else []) | {windows[last["window"]]}
            if files != set(e["files"]):
                raise ValueError("commit file mismatch")
            commit, last = e, None
        elif tool == "rollback":
            if not commit or commit["tool"] != "stage" or e["to"] != commit["hash"]:
                raise ValueError("rollback mismatch")
            rolled = True
        elif tool not in ("ready", "reject"):
            raise ValueError("unknown action")
    if not plan or (row["status"] == "applicable") != bool(commit):
        raise ValueError("incomplete plan or commit")
    if commit and (commit["hash"] != row["sha256"] or commit["files"] != row["files"]):
        raise ValueError("final prediction differs from staged commit")
    if not 0 < row["output_tokens"] <= 1120 or (
        commit
        and (plan["secondary"] is not None) != (rolled or commit["tool"] == "compose")
    ):
        raise ValueError("invalid budget or unfinished composition")


def stats(rows):
    c = Counter()
    for row in rows:
        if row["status"].endswith("_error"):
            continue
        check(row)
        trace = row["trace"]
        stages = [e for e in trace if e["tool"] in ("stage", "compose")]
        plan = next(e for e in trace if e["tool"] == "plan")
        native = any(e.get("format") == "native" for e in trace)
        accepted_native = any(
            next(x["format"] for x in reversed(trace[:i]) if x["tool"] == "generate")
            == "native"
            for i, e in enumerate(trace)
            if e["tool"] in ("stage", "compose")
        )
        solved = row.get("verdict") == "resolved"
        c["two_additional_reads"] += len(row["reads"]) == 3
        c["multiple_modules_read"] += len(row["inspected"]) > 1
        c["native_attempted"] += native
        c["native_in_final"] += accepted_native
        c["native_solved"] += accepted_native and solved
        c["planned_pair"] += plan["secondary"] is not None
        c["second_attempted"] += any(e.get("phase") == 2 for e in trace)
        c["composed"] += len(stages) == 2
        c["composed_solved"] += len(stages) == 2 and solved
        c["rolled_back"] += "rollback" in row["actions"]
        c["new_global_rejected"] += any(
            r.startswith("unbound global:") for r in row["rejects"]
        )
        c["read_two_reference_files"] += row.get("reference_read_count", 0) >= 2
        c["changed_two_reference_files"] += row.get("reference_changed_count", 0) >= 2
    return dict(c)
