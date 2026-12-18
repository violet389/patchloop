"""Static failure classification. Persist only proven failed edit hashes under the exact task."""

import sqlite3
import time
from contextlib import closing


def learn(entry):
    reason = (
        "regression"
        if entry.get("regressions")
        else "coverage"
        if entry.get("missing_tests")
        else "generalization"
        if entry["status"] == "validation_failed"
        else "execution"
        if entry["status"] in {"error", "timeout"}
        else "verified"
        if entry["status"] == "pass"
        else "unchanged"
    )
    action = {
        "regression": "focus",
        "coverage": "focus",
        "generalization": "expand",
        "execution": "stop",
        "verified": "export",
        "unchanged": "expand",
    }[reason]
    if reason == "generalization" and any(
        len(r["compatible"]) > 1 for r in entry.get("probe", [])
    ):
        action = "probe"
    return {
        "cause": reason,
        "next": action,
        "target": entry.get("target"),
        "avoid": entry.get("edit")
        if reason in {"regression", "generalization", "unchanged"}
        and entry["status"] in ("validation_failed", "fail")
        else None,
    }


def recalled(path, key, lesson=None):
    if not path:
        return set()
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS rejected(task TEXT,edit TEXT,cause TEXT,seen INTEGER,PRIMARY KEY(task,edit))"
        )
        now = int(time.time())
        db.execute("DELETE FROM rejected WHERE seen<?", (now - 30 * 86400,))
        if lesson and lesson["avoid"]:
            db.execute(
                "INSERT OR REPLACE INTO rejected VALUES(?,?,?,?)",
                (key, lesson["avoid"], lesson["cause"], now),
            )
        return {
            row[0]
            for row in db.execute(
                "SELECT edit FROM rejected WHERE task=? ORDER BY seen DESC LIMIT 24",
                (key,),
            )
        }
