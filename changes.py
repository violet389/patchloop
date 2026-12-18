"""Reviewable multi-site edits. Compile and check the whole change before returning a diff."""

import ast
import difflib
import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path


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
    if (
        rel.as_posix() != name
        or rel.is_absolute()
        or any(
            x.startswith(("test_", "tests"))
            or x in ("test", "conftest.py", "setup.py", "venv")
            or x.endswith("_test.py")
            for x in (part.lower() for part in rel.parts)
        )
    ):
        raise ValueError("source modules only")
    target = root / rel
    if (
        not target.is_file()
        or target.is_symlink()
        or not target.resolve().is_relative_to(root.resolve())
        or target.stat().st_size > 1_000_000
    ):
        raise ValueError("invalid file")
    return target.read_bytes().decode("utf8")


def layout(tree):
    def walk(node, owner=()):
        for n in ast.iter_child_nodes(node):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                here = owner + (n.name,)
                decorators = tuple(ast.dump(d) for d in n.decorator_list)
                if isinstance(n, ast.ClassDef):
                    signature = tuple(ast.dump(b) for b in n.bases + n.keywords)
                else:
                    signature = (
                        ast.dump(n.args),
                        ast.dump(n.returns) if n.returns else None,
                    )
                yield (here, type(n), decorators, signature)
                yield from walk(n, here)
            else:
                yield from walk(n, owner)

    return list(walk(tree))


def compatible(old, new, rule):
    before = layout(old)
    if rule != "binary-reader":
        return before == layout(new)
    # The only approved extension is the literal, optional read-only API.
    added = 0
    for node in ast.walk(new):
        if not isinstance(node, ast.FunctionDef):
            continue
        args = node.args
        if [a.arg for a in args.kwonlyargs] != ["text", "mode"]:
            continue
        if [ast.unparse(a) for a in args.kwonlyargs] != ["text: bool", "mode: str"]:
            continue
        if any(v is None for v in args.kw_defaults) or [
            ast.unparse(v) for v in args.kw_defaults
        ] != ["True", "''"]:
            continue
        args.kwonlyargs.clear()
        args.kw_defaults.clear()
        added += 1
    return added == 1 and before == layout(new)


def unreachable(tree):
    """Count direct unreachable statements, preserving pre-existing legacy code."""
    from collections import Counter

    result = Counter()
    for node in ast.walk(tree):
        for field in ("body", "orelse", "finalbody"):
            statements = getattr(node, field, None)
            if not isinstance(statements, list):
                continue
            terminated = False
            for stmt in statements:
                if terminated:
                    result[ast.dump(stmt)] += 1
                if isinstance(stmt, (ast.Return, ast.Raise, ast.Continue, ast.Break)):
                    terminated = True
    return result


def review(root, proposal, *, optional_parameter=None, appended_parameter=None):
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
    if len(grouped) > 4 or len({p.casefold() for p in grouped}) != len(grouped):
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
            before, after = ast.parse(old), ast.parse(new)
            if appended_parameter:
                if optional_parameter or len(grouped) != 1:
                    raise ValueError("only one signature extension allowed")
                fn, arg = appended_parameter
                selected = [
                    n
                    for n in ast.walk(after)
                    if isinstance(n, ast.FunctionDef) and n.name == fn
                ]
                if (
                    len(selected) != 1
                    or not selected[0].args.args
                    or selected[0].args.vararg
                ):
                    raise ValueError("ambiguous signature")
                args = selected[0].args
                if (
                    args.args.pop().arg != arg
                    or not args.defaults
                    or ast.unparse(args.defaults.pop()) != "None"
                ):
                    raise ValueError("expected new trailing optional parameter")
            if optional_parameter is not None:
                # Narrow opt-in for issue-requested API migrations. Every
                # participating module must make exactly the same extension.
                fn, arg = optional_parameter
                matches = [
                    n
                    for n in ast.walk(after)
                    if isinstance(n, ast.FunctionDef)
                    and n.name == fn
                    and n.args.args
                    and n.args.args[-1].arg == arg
                ]
                if (
                    len(matches) != 1
                    or not matches[0].args.defaults
                    or not isinstance(
                        default := matches[0].args.defaults.pop(), ast.Constant
                    )
                    or default.value is not None
                ):
                    raise ValueError("inconsistent optional parameter")
            if new == old or not compatible(before, after, proposal.rule):
                raise ValueError("public function contract changed")
            if unreachable(ast.parse(new)) - unreachable(ast.parse(old)):
                raise ValueError("unreachable statements after terminator")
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
