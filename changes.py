"""Reviewable multi-site edits. Compile and check the whole change before returning a diff."""

import ast
import difflib
from dataclasses import dataclass
from pathlib import Path
import re
import subprocess
import tempfile


@dataclass(frozen=True)
class Edit:
    path: str
    before: str
    after: str


@dataclass(frozen=True)
class Proposal:
    rule: str
    edits: tuple[Edit, ...]


def source(root, name):
    if not isinstance(name, str) or not re.fullmatch(r"[\w/-]+\.py", name):
        raise ValueError("invalid module path")
    rel = Path(name)
    if rel.is_absolute() or any(
        x.startswith(("test_", "tests"))
        or x in ("test", "conftest.py", "setup.py", "venv")
        or x.endswith("_test.py")
        for x in rel.parts
    ):
        raise ValueError("source modules only")
    target = root / rel
    if (
        target.is_symlink()
        or not target.resolve().is_relative_to(root.resolve())
        or target.stat().st_size > 1_000_000
    ):
        raise ValueError("invalid file")
    return target.read_bytes().decode("utf8")


def layout(tree):
    return [
        (n.name, ast.dump(n.args), [ast.dump(d) for d in n.decorator_list])
        for n in ast.walk(tree)
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
    ]


def review(root, proposal):
    """All offsets are against the unmodified base. Reject partial and overlapping transactions."""
    if not 1 <= len(proposal.edits) <= 12:
        raise ValueError("edit budget")
    grouped = {}
    for edit in proposal.edits:
        if (
            not isinstance(edit.before, str)
            or not isinstance(edit.after, str)
            or not edit.before.strip()
            or edit.before == edit.after
            or len(edit.after) > 12000
        ):
            raise ValueError("invalid edit")
        grouped.setdefault(edit.path, []).append(edit)
    if len(grouped) > 4:
        raise ValueError("file budget")
    updated = {}
    chunks = []
    with tempfile.TemporaryDirectory() as tmp:
        for name, edits in sorted(grouped.items()):
            original = source(root, name)
            old = original.replace("\r\n", "\n")
            if not old.endswith("\n"):
                raise ValueError("missing trailing newline")
            offsets = []
            for e in edits:
                if old.count(e.before) != 1:
                    raise ValueError("ambiguous or missing anchor")
                start = old.index(e.before)
                offsets.append((start, start + len(e.before), e.after))
            pos = len(old)
            new = old
            for a, b, v in sorted(offsets, reverse=True):
                if b > pos:
                    raise ValueError("overlapping anchors")
                new = new[:a] + v + new[b:]
                pos = a
            if new == old or layout(ast.parse(new)) != layout(ast.parse(old)):
                raise ValueError("public function contract changed")
            compile(new, name, "exec", dont_inherit=True)
            if "\r\n" in original:
                new = new.replace("\n", "\r\n")
            updated[name] = new
            dest = Path(tmp) / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(original.encode())
            chunks.extend(
                difflib.unified_diff(
                    original.splitlines(True),
                    new.splitlines(True),
                    "a/" + name,
                    "b/" + name,
                )
            )
        diff = "".join(chunks)
        if len(diff.encode()) > 48000:
            raise ValueError("patch budget")
        check = subprocess.run(
            ["git", "apply", "--check", "--whitespace=nowarn", "-"],
            input=diff.encode(),
            cwd=tmp,
            capture_output=True,
            timeout=10,
            check=False,
        )
        if check.returncode:
            raise ValueError("git apply failed")
    return diff, updated


def structured(payload, allowed):
    if (
        not isinstance(payload, dict)
        or set(payload) != {"edits"}
        or type(payload["edits"]) is not list
    ):
        raise ValueError("invalid edit protocol")
    edits = []
    for row in payload["edits"]:
        if (
            not isinstance(row, dict)
            or set(row) != {"path", "before", "after"}
            or row["path"] not in allowed
        ):
            raise ValueError("unapproved edit")
        edits.append(Edit(**row))
    return Proposal("structured", tuple(edits))
