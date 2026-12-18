"""Source-only reranking from verified definitions, before any benchmark grading."""

import argparse
import ast
import json
import re
import tempfile
from collections import defaultdict
from pathlib import Path

from explorer import Browser

DEFINITION = re.compile(r"(?m)^[ \t]*(?:async[ \t]+)?(?:def|class)[ \t]+([a-zA-Z_]\w*)")
NAME = re.compile(r"\b[A-Za-z_]\w{3,}\b")


def rerank(browser, issue, original):
    """Promote a small number of exact API owners, retaining the lexical entry point."""
    if not original:
        return []
    text = issue[:12000]
    title = set(NAME.findall(text.strip().split("\n")[0][:300]))
    words = set(NAME.findall(text))
    api = {n for n in words if "_" in n or re.search("[a-z][A-Z]", n)}
    api.update(re.findall(r"(?:[.\x60]|\b)([A-Za-z_]\w{3,})(?=\(|\x60)", text))
    api -= {
        "self",
        "None",
        "True",
        "False",
        "__init__",
        "__main__",
        "__name__",
        "__class__",
    }
    if not api:
        return original
    lower = {w.lower() for w in api}
    matches = defaultdict(list)
    for path, keys in browser.keys.items():
        if not keys & lower:
            continue
        for name in DEFINITION.findall(browser.texts[path]):
            if name in api:
                matches[name].append(path)
    candidates = defaultdict(set)
    for name, paths in matches.items():
        if len(paths) <= 5:
            for p in paths:
                candidates[p].add(name)
    weights = {}
    for path, names in candidates.items():
        try:
            tree = ast.parse(browser.texts[path])
        except (SyntaxError, RecursionError):
            continue
        for n in ast.walk(tree):
            if (
                not isinstance(n, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
                or n.name not in names
            ):
                continue
            k = n.name
            score = (
                5 * (k in title)
                + min(3, len(re.findall(r"\b" + re.escape(k) + r"\b", text)))
                + 2 * (len(matches[k]) == 1)
                + 2 * (len(k) >= 10)
                + int(isinstance(n, ast.ClassDef))
            )
            if score >= 5 and (path not in weights or score > weights[path][0]):
                weights[path] = (score, n.lineno)
    if not weights:
        return original
    base = dict(original)
    # Preserve precise frame positions for modules already found.
    score = {p: 7 - i for i, (p, _) in enumerate(original)}
    for path, (bonus, line) in sorted(weights.items()):
        score[path] = score.get(path, 0) + bonus
        base.setdefault(path, line)
    return [
        (path, base[path])
        for path in sorted(score, key=score.get, reverse=True)[: len(original)]
    ]


def sample(data, part):
    from lite_full import checkout, population

    rows = []
    for k, repo, sha, issue in population(data, True)[part::6]:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            checkout(data, repo, sha, root, True)
            b = Browser(root)
            old = b.search(issue[:12000])
            new = rerank(b, issue, old)
            rows.append(
                {
                    "id": k,
                    "base": sha,
                    "old": [p for p, _ in old],
                    "new": [p for p, _ in new],
                }
            )
    Path("routes.json").write_text(json.dumps(rows), encoding="utf8")


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--part", type=int, required=True, choices=range(6))
    sample(Path("runs/data"), cli.parse_args().part)
