"""Static candidate recall on QuixBugs. Never import, extract or execute its code."""

import argparse
import ast
import hashlib
import io
import json
import re
import tempfile
import urllib.request
import zipfile
from pathlib import Path

from engine import index, patch
from patchloop import ordered
from team import shortlist

REV = "4257f44b0ff1181dedaedee6a447e133219fcebf"
URL = f"https://codeload.github.com/jkoppel/QuixBugs/zip/{REV}"
DIGEST = "0926648bc8bb4a027428785c5fbb8e36acae4555e4beec181934859d53298c62"


def structure(source):
    tree = ast.parse(source)
    # Buggy modules often append prose as a standalone string after the code.
    tree.body = [
        n
        for n in tree.body
        if not (
            isinstance(n, ast.Expr)
            and isinstance(n.value, ast.Constant)
            and isinstance(n.value.value, str)
        )
    ]
    return ast.dump(tree)


def generate(source, name, expand):
    """Use only buggy input and its module name. Preserve original menu ranks."""
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        path = root / "program.py"
        path.write_text(source, encoding="utf-8", newline="\n")
        spans = index(root, name)
        actions, _ = shortlist(spans, ordered(spans, None, expand), set())
        dumps = []
        for proposal in actions:
            path.write_text(source, encoding="utf-8", newline="\n")
            try:
                patch(root, spans, proposal)
            except (ValueError, SyntaxError):
                dumps.append(None)
                continue
            dumps.append(structure(path.read_text(encoding="utf-8")))
        return dumps


def compare(dumps, reference):
    target = structure(reference)
    return {
        "menu": len(dumps),
        "invalid": dumps.count(None),
        "rank": dumps.index(target) + 1 if target in dumps else None,
    }


def evaluate(data):
    if hashlib.sha256(data).hexdigest() != DIGEST:
        raise ValueError("Unexpected QuixBugs archive SHA-256")
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        prefix = f"QuixBugs-{REV}/python_programs/"
        tasks = sorted(
            f[len(prefix) :]
            for f in z.namelist()
            if f.startswith(prefix)
            and re.fullmatch(r"[a-z_]+\.py", f[len(prefix) :])
            and not f.endswith("_test.py")
            and f != prefix + "node.py"
        )
        if len(set(tasks)) != 40 or len(tasks) != 40:
            raise ValueError("Expected exactly 40 unique tasks")
        rows = []
        for file in tasks:
            name = file[:-3]
            source = z.read(prefix + file).decode("utf-8")
            menus = {
                mode: generate(source, name, mode == "expanded")
                for mode in ("original", "expanded")
            }
            ref = z.read(f"QuixBugs-{REV}/correct_python_programs/" + file).decode(
                "utf-8"
            )
            if structure(source) == structure(ref):
                raise ValueError("Unchanged program: " + name)
            rows.append(
                {
                    "task": name,
                    **{mode: compare(menu, ref) for mode, menu in menus.items()},
                }
            )
    return {
        "source": "https://github.com/jkoppel/QuixBugs/tree/" + REV,
        "metric": "Reference module AST in first menu, ignoring standalone top-level string literals. No execution.",
        "tasks": len(rows),
        "matches": {
            mode: {
                f"top_{k}": sum(0 < (row[mode]["rank"] or 0) <= k for row in rows)
                for k in (1, 5, 10, 24)
            }
            for mode in ("original", "expanded")
        },
        "details": rows,
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    files = p.add_mutually_exclusive_group(required=True)
    files.add_argument("--archive", type=Path)
    files.add_argument("--download", action="store_true")
    p.add_argument("--output", type=Path, default=Path("quix-results.json"))
    args = p.parse_args()
    if args.download:
        with urllib.request.urlopen(URL, timeout=60) as response:
            data = response.read(16_000_000)
    else:
        data = args.archive.read_bytes()
    report = evaluate(data)
    args.output.write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print(report["matches"])
