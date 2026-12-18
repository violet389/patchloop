"""Post-hoc localization only. Run separately after all predictions have been frozen."""

from pathlib import Path
import json
import re
import argparse
from hashlib import sha256
from swe_lite import DIGEST, ARMS


def audit(folder, output):
    import duckdb

    frozen = {}
    for arm in ARMS:
        raw = (output / (arm + ".jsonl")).read_bytes()
        items = [json.loads(line) for line in raw.splitlines()]
        if len(items) != 6:
            raise ValueError("expected six predictions")
        frozen[arm] = (
            sha256(raw).hexdigest(),
            {r["instance_id"]: r["model_patch"] for r in items},
        )
    dataset = folder / "lite.parquet"
    if sha256(dataset.read_bytes()).hexdigest() != DIGEST:
        raise ValueError("wrong dataset")
    rows = (
        duckdb.connect()
        .execute(
            "select instance_id,patch from read_parquet(?) where repo='psf/requests'",
            [str(dataset)],
        )
        .fetchall()
    )

    def paths(diff):
        return set(re.findall(r"^\+\+\+ b/([^\s]+)", diff, re.M))

    result = {}
    for arm, (checksum, predictions) in frozen.items():
        if set(predictions) != {key for key, _ in rows}:
            raise ValueError("different cases")
        flags = {
            key: bool(paths(predictions[key]) & paths(reference))
            for key, reference in rows
        }
        result[arm] = {
            "prediction_sha256": checksum,
            "changed_file_overlap": sum(flags.values()),
            "total": len(flags),
            "cases": flags,
        }
    return result


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--data", type=Path, default=Path("runs/data"))
    cli.add_argument("--output", type=Path, default=Path("runs/lite"))
    args = cli.parse_args()
    result = audit(args.data, args.output)
    Path("lite-localization.json").write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf8"
    )
    print({k: r["changed_file_overlap"] for k, r in result.items()})
