"""Targeted repair of Python functions, without modifying the input tree."""

import ast
import difflib
import io
import re
import textwrap
import tokenize
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Span:
    path: str
    name: str
    start: int
    stop: int
    code: str


def index(root: Path, signal: str):
    words = set(re.findall(r"\w+", signal.lower()))
    scored = []
    for path in sorted(root.rglob("*.py")):
        if (
            path.name.startswith("test")
            or path.name.endswith("_test.py")
            or "tests" in path.relative_to(root).parts
            or path.name == "conftest.py"
        ):
            continue
        src = path.read_text(encoding="utf-8")
        try:
            tree = ast.parse(src)
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            lines = src.splitlines(keepends=True)
            code = "".join(lines[node.lineno - 1 : node.end_lineno])
            calls = {
                n.func.id.lower()
                for n in ast.walk(node)
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
            }
            score = (
                8 * (node.name.lower() in words)
                + 4 * (path.stem.lower() in words)
                + 2 * len(calls & words)
                + len(set(re.findall(r"\w+", code.lower())) & words)
            )
            span = Span(
                path.relative_to(root).as_posix(),
                node.name,
                node.lineno - 1,
                node.end_lineno,
                code,
            )
            scored.append((score, span))
    return [span for _, span in sorted(scored, key=lambda pair: -pair[0])]


# Mutate a single operator token. Do not touch literals, names, comments or tests.
MUTATIONS = {
    ">": ("<", ">="),
    "<": (">", "<="),
    ">=": (">",),
    "<=": ("<",),
    "+": ("-", "*"),
    "-": ("+",),
    "*": ("+",),
    "==": ("!=",),
    "!=": ("==",),
}


def candidates(spans):
    for i, span in enumerate(spans):
        for tok in tokenize.generate_tokens(io.StringIO(span.code).readline):
            if tok.type != tokenize.OP:
                continue
            for op in MUTATIONS.get(tok.string, ()):
                lines = span.code.splitlines(keepends=True)
                row, col = tok.start
                line = lines[row - 1]
                lines[row - 1] = line[:col] + op + line[tok.end[1] :]
                yield {
                    "id": i,
                    "operation": tok.string + " → " + op,
                    "replacement": "".join(lines),
                    "reason": f"Try {tok.string} → {op} at line {span.start + row}",
                }


def patch(root, spans, proposal):
    i = proposal["id"]
    if type(i) is not int or not 0 <= i < len(spans):
        raise ValueError("Unknown span")
    span = spans[i]
    new = proposal["replacement"]
    if not isinstance(new, str) or not new.strip() or len(new) > 16000:
        raise ValueError("Bad replacement")
    path = root / span.path
    before = path.read_text(encoding="utf-8")
    lines = before.splitlines(keepends=True)
    lines[span.start : span.stop] = [new.rstrip() + "\n"]
    after = "".join(lines)
    ast.parse(after)
    old_fn = ast.parse(textwrap.dedent(span.code)).body[0]
    nodes = ast.parse(textwrap.dedent(new)).body
    if len(nodes) != 1 or type(nodes[0]) is not type(old_fn):
        raise ValueError("Expected one function of the original kind")
    fn = nodes[0]
    if (
        fn.name != old_fn.name
        or fn.decorator_list
        or ast.dump(fn.returns or ast.Constant(None))
        != ast.dump(old_fn.returns or ast.Constant(None))
        or ast.dump(fn.args) != ast.dump(old_fn.args)
    ):
        raise ValueError("Function name, decorators and parameters must be preserved")
    if len(new) - len(new.lstrip(" ")) != len(span.code) - len(span.code.lstrip(" ")):
        raise ValueError("Preserve original indentation")
    if before == after:
        raise ValueError("No change")
    path.write_text(after, encoding="utf-8", newline="\n")
    return "".join(
        difflib.unified_diff(
            before.splitlines(True),
            after.splitlines(True),
            "a/" + span.path,
            "b/" + span.path,
        )
    )
