"""Paired, CPU-only local controls. The independent tests never enter context."""

import argparse
import json
from pathlib import Path
from statistics import mean
from code_index import Encoder
from patchloop import repair

ARMS = {
    "full": (True, True, True),
    "lexical": (False, True, True),
    "single": (True, False, True),
    "no_reflection": (True, True, False),
}


def controls(encoder):
    results = {}
    for name, (hybrid, team, reflect) in ARMS.items():
        rows = []
        for case in ["shop", "inventory", "cart", "duration", "batches", "billing"]:
            root = Path("examples") / case
            issue = (root / "issue.txt").read_text(encoding="utf8")
            if case == "billing":
                issue = "Fix invoice."
            result = repair(
                root,
                issue,
                encoder=encoder,
                hybrid=hybrid,
                team=True,
                plan=True,
                single_vote=not team,
                reflexion=reflect,
                attempts=3,
                docker=False,
                validation_dir=Path("validation/billing")
                if case == "billing"
                else None,
            )
            rows.append(
                {
                    "case": case,
                    "verdict": result["verdict"],
                    "rounds": len(result["history"]),
                    "context_tokens": result["code_tokens"],
                    "completion_tokens": result["completion_tokens"],
                }
            )
        results[name] = {
            "cases": rows,
            "solved": sum(r["verdict"] == "solved" for r in rows),
            "mean_rounds": round(mean(r["rounds"] for r in rows), 2),
            "mean_context_tokens": round(mean(r["context_tokens"] for r in rows), 2),
        }
        print(name, results[name]["solved"], results[name]["mean_rounds"], flush=True)
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("model_dir")
    args = parser.parse_args()
    Path("paired-results.json").write_text(
        json.dumps(controls(Encoder(args.model_dir)), indent=2) + "\n", encoding="utf8"
    )
