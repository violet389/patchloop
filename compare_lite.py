"""Paired, post-grading comparison. Never use either verdict to select patches."""

import argparse
import json
from collections import Counter
from pathlib import Path

from lite_report import metrics, read_json


def population(report):
    rows = report["cases"]
    if len(rows) != 300 or len({row["id"] for row in rows}) != 300:
        raise ValueError("expected 300 unique cases")
    if report["overall"] != metrics(rows):
        raise ValueError("totals disagree with case evidence")
    for row in rows:
        if row["status"] == "applicable":
            if row.get("verdict") not in ("resolved", "unresolved"):
                raise ValueError("ungraded submission")
        elif row["status"] != "abstained" or "verdict" in row:
            raise ValueError("incomplete generation")
    return {row["id"]: row for row in rows}


def compare(first, second):
    old, new = population(first), population(second)
    if {k: r["base"] for k, r in old.items()} != {k: r["base"] for k, r in new.items()}:
        raise ValueError("not the same benchmark instances")

    def solved(rows):
        return {k for k, r in rows.items() if r.get("verdict") == "resolved"}

    a, b = solved(old), solved(new)
    changed = sum(new[k]["read_hit"] and not old[k]["read_hit"] for k in new)
    lost = sum(old[k]["read_hit"] and not new[k]["read_hit"] for k in new)
    return {
        "compared": [r["workflow"] for r in (first, second)],
        "population": len(new),
        "solved_both": sorted(a & b),
        "solved_only_before": sorted(a - b),
        "solved_only_after": sorted(b - a),
        "net_solved": len(b) - len(a),
        "percentage_point_change": round(100 * (len(b) - len(a)) / len(new), 4),
        "read_hits_gained": changed,
        "read_hits_lost": lost,
        "multi_file_candidates": {
            k: r["verdict"] for k, r in new.items() if len(r.get("files", [])) > 1
        },
        "non_submission_rejections": Counter(
            reason
            for r in new.values()
            if r["status"] == "abstained"
            for reason in r["rejects"]
        ),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    args = parser.parse_args()
    print(
        json.dumps(
            compare(read_json(args.before), read_json(args.after)),
            indent=2,
            sort_keys=True,
        )
    )
