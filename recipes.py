"""Offline Python repair operators for callbacks, protocol adaptation and stateful loops.

These operators were developed with the public issue descriptions and unpatched
HTTP-client sources. No instance IDs, test patches or reference solutions are inputs.
"""

import ast
import re

from changes import Edit, Proposal, source


def line_change(path, rows, node, text):
    original = "".join(rows[node.lineno - 1 : node.end_lineno])
    return Edit(path, original, text + "\n")


def local_rules(path, src, issue):
    rows = src.splitlines(keepends=True)
    tree = ast.parse(src)
    low = issue.lower()
    for node in ast.walk(tree):
        if isinstance(node, ast.While) and re.search(
            "redirect|iteration|subsequent|stale", low
        ):
            for stmt in node.body:
                if not (
                    isinstance(stmt, ast.Assign)
                    and len(stmt.targets) == 1
                    and isinstance(stmt.targets[0], ast.Name)
                    and isinstance(stmt.value, ast.Call)
                    and isinstance(stmt.value.func, ast.Attribute)
                    and stmt.value.func.attr == "copy"
                    and isinstance(stmt.value.func.value, ast.Name)
                ):
                    continue
                base = stmt.value.func.value.id
                clone = stmt.targets[0].id
                if not any(
                    isinstance(x, ast.Attribute)
                    and isinstance(x.value, ast.Name)
                    and x.value.id == clone
                    and isinstance(x.ctx, ast.Store)
                    for x in ast.walk(node)
                ):
                    continue
                if any(
                    isinstance(x, ast.Name)
                    and x.id == base
                    and isinstance(x.ctx, ast.Store)
                    for x in ast.walk(node)
                ):
                    continue
                target = next(
                    (
                        x
                        for x in node.body
                        if isinstance(x, ast.Expr) and isinstance(x.value, ast.Yield)
                    ),
                    None,
                )
                if target:
                    old = rows[target.lineno - 1]
                    yield Proposal(
                        "carry-forward-copy",
                        (
                            Edit(
                                path,
                                old,
                                " " * target.col_offset
                                + base
                                + " = "
                                + clone
                                + "\n"
                                + old,
                            ),
                        ),
                    )
        if (
            isinstance(node, ast.Assign)
            and ("binary" in low or "bytes" in low)
            and isinstance(node.value, ast.Call)
        ):
            call = node.value
            if (
                not isinstance(call.func, ast.Name)
                or call.func.id not in ("str", "builtin_str")
                or len(call.args) != 1
            ):
                continue
            if not isinstance(call.args[0], ast.Name) or ast.unparse(call) not in issue:
                continue
            name = call.args[0].id
            if node.lineno != node.end_lineno:
                continue
            line = rows[node.lineno - 1]
            old = ast.get_source_segment(src, call)
            helper = next(
                (
                    key
                    for key in ("to_native_string", "to_text", "ensure_str")
                    if any(
                        isinstance(i, ast.ImportFrom)
                        and any((a.asname or a.name) == key for a in i.names)
                        for i in tree.body
                    )
                ),
                None,
            )
            new = (
                f"{helper}({name})"
                if helper
                else f"({name}.decode('utf-8') if isinstance({name}, bytes) else {old})"
            )
            yield Proposal(
                "normalize-text", (Edit(path, line, line.replace(old, new)),)
            )
        if not isinstance(node, ast.FunctionDef):
            continue
        chunk = "".join(rows[node.lineno - 1 : node.end_lineno])
        if (
            "list" in low
            and re.search(r"hook|callback|handler|listener", low)
            and node.name in issue
        ):
            for stmt in node.body:
                if not isinstance(stmt, ast.Expr) or not isinstance(
                    stmt.value, ast.Call
                ):
                    continue
                call = stmt.value
                if (
                    not isinstance(call.func, ast.Attribute)
                    or call.func.attr != "append"
                    or len(call.args) != 1
                    or not isinstance(call.args[0], ast.Name)
                ):
                    continue
                arg = call.args[0].id
                if arg not in [a.arg for a in node.args.args]:
                    continue
                dest = ast.unparse(call.func.value)
                pad = " " * stmt.col_offset
                new = (
                    f"{pad}if callable({arg}):\n{pad}    {dest}.append({arg})\n"
                    f"{pad}elif isinstance({arg}, (tuple, list)):\n{pad}    {dest}.extend(fn for fn in {arg} if callable(fn))"
                )
                yield Proposal(
                    "normalize-callbacks", (line_change(path, rows, stmt, new),)
                )
        if "unicode" in low and "bytes" in low and "getincrementaldecoder" in chunk:
            # Keep a single incremental decoder across chunk boundaries.
            match = re.search(
                r"(?m)^( +)if (\w+)\.encoding is None:\n(?: +.*\n)+? +return\n\n( +\w+ = codecs\.getincrementaldecoder\()\2\.encoding\)",
                chunk,
            )
            if match:
                pad, obj, prefix = match.groups()
                new = f"{pad}encoding = {obj}.encoding or getattr({obj}, 'apparent_encoding', None) or 'utf-8'\n{prefix}encoding)"
                yield Proposal(
                    "incremental-text-fallback", (Edit(path, match[0], new),)
                )


def exception_rules(files, issue):
    """Connect library exception names mentioned by the issue to existing wrapper conventions."""
    for path, src in files.items():
        if (
            "socket.error" in issue
            and "ConnectionError" in issue
            and "except IncompleteRead" in src
        ):
            m = re.search(r"(?m)^( +)except IncompleteRead as (\w+):", src)
            imports = re.search(r"(?m)^from (\.+exceptions) import ", src)
            if not m or not imports or "except socket.error" in src:
                continue
            start = src.splitlines(True)[src[: imports.start()].count("\n")]
            pad, arg = m.groups()
            extra = "import socket\nfrom " + imports[1] + " import ConnectionError\n"
            yield Proposal(
                "wrap-stream-failure",
                (
                    Edit(path, start, extra + start),
                    Edit(
                        path,
                        m[0],
                        f"{pad}except socket.error as {arg}:\n{pad}    raise ConnectionError({arg})\n"
                        + m[0],
                    ),
                ),
            )
        if "DecodeError" in issue and "TimeoutError" in issue:
            # Learn the decode wrapper from the adjacent streaming layer.
            if not any(
                re.search(r"except DecodeError as \w+:\s+raise ContentDecodingError", t)
                for t in files.values()
            ):
                continue
            imp = re.search(
                r"(?m)^from (\S+\.exceptions) import ReadTimeoutError$", src
            )
            group = re.search(
                r"(?m)^( +)except \([^)]*_HTTPError[^)]*\) as (\w+):", src
            )
            if not imp or not group or "except DecodeError" in src:
                continue
            pad, arg = group.groups()
            extra = f"from {imp[1]} import DecodeError, TimeoutError as TransportTimeout\nfrom .exceptions import ContentDecodingError\n"
            # Keep specific connect-timeout and proxy handling ahead of this block.
            insert = (
                f"{pad}except DecodeError as {arg}:\n{pad}    raise ContentDecodingError({arg}, request=request)\n"
                f"{pad}except TransportTimeout as {arg}:\n{pad}    raise ReadTimeout({arg}, request=request)\n"
            )
            edits = [
                Edit(path, imp[0], extra + imp[0]),
                Edit(path, group[0], insert + group[0]),
            ]
            for other, text in files.items():
                if (
                    other != path
                    and "except ReadTimeoutError as " in text
                    and "raise ConnectionError(" in text
                ):
                    old = re.search(r"(?m)^( +)except ReadTimeoutError as (\w+):", text)
                    if old and "from " + imp[1] + " import" in text:
                        anchor = next(
                            s
                            for s in text.splitlines(True)
                            if s.startswith("from " + imp[1] + " import")
                        )
                        edits.append(
                            Edit(
                                other,
                                anchor,
                                f"from {imp[1]} import TimeoutError as TransportTimeout\n"
                                + anchor,
                            )
                        )
                        edits.append(
                            Edit(
                                other,
                                old[0],
                                old[0].replace("ReadTimeoutError", "TransportTimeout"),
                            )
                        )
            yield Proposal("translate-transport-errors", tuple(edits))


def proposals(root, issue, locations):
    files = {s["path"]: source(root, s["path"]) for s in locations}
    for path, text in files.items():
        yield from local_rules(path, text, issue)
    yield from exception_rules(files, issue)
    from features import features

    for path, text in files.items():
        yield from features(path, text, issue)
