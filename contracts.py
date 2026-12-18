"""Source-driven migration candidates. No task IDs, test patches or reference paths."""

import ast
import re
from dataclasses import dataclass

from changes import Edit


@dataclass(frozen=True)
class Contract:
    optional: tuple | None = None
    aliases: tuple = ()
    nullable: tuple = ()


def parse(issue):
    match = re.search(
        r"make (?:the )?(\w+) (?:argument|parameter) of (\w+) optional",
        issue,
        re.IGNORECASE,
    )
    if match:
        return Contract((match[2], match[1]))
    q = r"""['"](\w+)['"]"""
    pair = q + r" and " + q
    match = re.search(
        pair + r".{0,450}?deprecated.{0,800}in favou?r of " + pair + r" respectively",
        issue,
        re.DOTALL | re.IGNORECASE,
    )
    if match:
        a, b, c, d = match.groups()
        return Contract(aliases=((a, c), (b, d)))
    if "None" in issue and re.search(r"\bempty\b", issue, re.IGNORECASE):
        return Contract(
            nullable=tuple(
                sorted(
                    set(
                        re.findall(
                            r"\b(?:for|variable|parameter|named)\s+([a-z_]\w*)\b", issue
                        )
                    )
                )
            )
        )
    return Contract()


def locate(texts, issue, contract):
    """Find parallel definitions, alias readers/writers or a method and its delegate."""
    paths = []
    words = set(re.findall(r"\w+", issue.lower()))
    hooks = set()
    if not contract.optional and not contract.aliases:
        for src in texts.values():
            if not any(f"def {word}(" in src for word in words if len(word) > 4):
                continue
            try:
                tree = ast.parse(src)
            except SyntaxError:
                continue
            hooks.update(
                v.func.attr
                for f in ast.walk(tree)
                if isinstance(f, ast.FunctionDef) and f.name in words
                for v in ast.walk(f)
                if isinstance(v, ast.Call)
                and isinstance(v.func, ast.Attribute)
                and isinstance(v.func.value, ast.Name)
                and v.func.value.id == "self"
            )
    for path, src in texts.items():
        if contract.optional:
            name, arg = contract.optional
            if not re.search(r"def " + re.escape(name) + r"\(", src) or arg not in src:
                continue
        elif contract.aliases:
            if not all(
                re.search(r"""['"]""" + re.escape(k) + r"""['"]""", src)
                for k, _ in contract.aliases
            ):
                continue
        elif not any(f"def {word}(" in src for word in words | hooks if len(word) > 4):
            continue
        try:
            tree = ast.parse(src)
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef):
                continue
            lines = src.splitlines(keepends=True)
            block = "".join(lines[node.lineno - 1 : node.end_lineno])
            if contract.optional:
                if (
                    node.name != name
                    or not node.args.args
                    or node.args.args[-1].arg != arg
                    or node.args.defaults
                ):
                    continue
            elif contract.aliases:
                values = {
                    v.value
                    for v in ast.walk(node)
                    if isinstance(v, ast.Constant) and isinstance(v.value, str)
                }
                if not all(k in values for k, _ in contract.aliases):
                    continue
            else:
                # Pair inherited hooks with overridden implementations.
                if node.name not in words | hooks or isinstance(
                    node.body[-1], ast.Raise
                ):
                    continue
            if len(block) > 4100:
                continue
            score = (
                10 * (path in issue)
                + len(set(re.findall(r"\w+", path.lower())) & words)
                + 4 * any(term in block for term in re.findall(r"\b\w+\.\w+\b", issue))
                + 2 * len(set(re.findall(r"\b\w+\b", block)) & set(contract.nullable))
            )
            paths.append(
                (
                    -score,
                    path,
                    node.lineno,
                    {
                        "path": path,
                        "start": node.lineno,
                        "end": node.end_lineno,
                        "view": block,
                    },
                    node,
                )
            )
    seen = set()
    result = []
    for _, path, _, w, node in sorted(paths):
        if path not in seen:
            result.append((w, node))
            seen.add(path)
    return result[:2]


def rewrite(w, replacements):
    lines = w["view"].splitlines(keepends=True)
    for start, end, code in sorted(replacements, reverse=True):
        index = start - w["start"]
        pad = re.match(r"\s*", lines[index])[0]
        lines[index : end - w["start"] + 1] = [
            pad + s + "\n" for s in code.splitlines()
        ]
    return Edit(w["path"], w["view"], "".join(lines))


def optional_edit(w, node, parameter):
    """Omit a bound format attribute only when the argument is absent."""
    first = w["view"].splitlines()[0]
    header, n = re.subn(
        r"\b" + re.escape(parameter) + r"(?=\s*\))", parameter + "=None", first
    )
    if not n:
        return None
    replacements = [(node.lineno, node.lineno, header.strip())]
    for stmt in node.body:
        if not isinstance(stmt, ast.Return) or not isinstance(stmt.value, ast.Call):
            continue
        call = stmt.value
        if not call.args:
            continue
        method = isinstance(call.func, ast.Attribute) and call.func.attr == "format"
        literal = call.func.value if method else call.args[0]
        if not isinstance(literal, ast.Constant) or not isinstance(literal.value, str):
            continue
        fmt = literal.value
        attrs = list(re.finditer(r"""\s+[\w:-]+=(["'])\{\}\1""", fmt))
        for m in attrs:
            i = int(not method) + fmt[: m.start()].count("{}")
            if (
                i >= len(call.args)
                or not isinstance(call.args[i], ast.Name)
                or call.args[i].id != parameter
            ):
                continue
            alternate = ast.parse(ast.unparse(call), mode="eval").body
            template = alternate.func.value if method else alternate.args[0]
            template.value = fmt[: m.start()] + fmt[m.end() :]
            del alternate.args[i]
            original = w["view"].splitlines()[
                stmt.lineno - w["start"] : stmt.end_lineno - w["start"] + 1
            ]
            replacements.append(
                (
                    stmt.lineno,
                    stmt.end_lineno,
                    f"if {parameter} is None:\n    return {ast.unparse(alternate)}\n"
                    + "\n".join(line[stmt.col_offset :] for line in original),
                )
            )
            break
    return rewrite(w, replacements)


def migrate(w, node, aliases, legacy=True):
    changes = []
    for stmt in ast.walk(node):
        if not isinstance(stmt, ast.Assign) or len(stmt.targets) != 1:
            continue
        target = stmt.targets[0]
        call = stmt.value
        if (
            isinstance(target, ast.Subscript)
            and isinstance(target.slice, ast.Constant)
            and target.slice.value in aliases
        ):
            new = ast.parse(ast.unparse(stmt)).body[0]
            new.targets[0].slice.value = aliases[target.slice.value]
        elif (
            isinstance(call, ast.Call)
            and isinstance(call.func, ast.Attribute)
            and call.func.attr == "get"
            and len(call.args) == 2
            and isinstance(call.args[0], ast.Constant)
            and call.args[0].value in aliases
        ):
            new = ast.parse(ast.unparse(stmt)).body[0]
            new.value.args[0].value = aliases[call.args[0].value]
            if legacy:
                new.value.args[1] = call
        else:
            continue
        changes.append((stmt.lineno, stmt.end_lineno, ast.unparse(new)))
    if changes:
        return rewrite(w, changes)


def nullable_edit(w, node, names):
    """Explore normalizing empty return slots and guarding only against None."""
    replacements = []
    for stmt in node.body:
        if (
            isinstance(stmt, ast.If)
            and isinstance(stmt.test, ast.Name)
            and stmt.test.id in names
        ):
            line = w["view"].splitlines()[stmt.lineno - w["start"]].strip()
            if line == f"if {stmt.test.id}:":
                replacements.append(
                    (stmt.lineno, stmt.lineno, f"if {stmt.test.id} is not None:")
                )
        elif isinstance(stmt, ast.Return) and isinstance(stmt.value, ast.Tuple):
            parts = [ast.unparse(v) for v in stmt.value.elts]
            for i, v in enumerate(stmt.value.elts):
                if (
                    isinstance(v, ast.Name)
                    and v.id in names
                    and any(
                        isinstance(a, ast.Assign)
                        and isinstance(a.value, (ast.Dict, ast.List))
                        and any(
                            isinstance(t, ast.Name) and t.id == v.id for t in a.targets
                        )
                        for a in node.body
                    )
                ):
                    parts[i] += " or None"
            if any(p.endswith(" or None") for p in parts):
                replacements.append(
                    (stmt.lineno, stmt.end_lineno, "return " + ", ".join(parts))
                )
    if replacements:
        return rewrite(w, replacements)
    return None


def synthesize(pair, contract, legacy):
    if contract.optional:
        return [optional_edit(w, n, contract.optional[1]) for w, n in pair]
    if contract.aliases:
        return [migrate(w, n, dict(contract.aliases), legacy) for w, n in pair]
    if contract.nullable:
        return [nullable_edit(w, n, contract.nullable) for w, n in pair]
    return []
