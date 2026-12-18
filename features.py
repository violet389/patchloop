"""Issue-driven edit templates for Python constructors, loaders and route tables."""

import ast
import re

from changes import Edit, Proposal


def features(path, src, issue):
    title = issue.splitlines()[0].lower() if issue.strip() else ""
    tree = ast.parse(src)
    lines = src.splitlines(True)
    match = re.search(r"(\w+)\s+(\w+) contains a (dot|slash|space)", title)
    if match and "error" in title:
        owner, field, name = match.groups()
        char = {"dot": ".", "slash": "/", "space": " "}[name]
        for cls in tree.body:
            if not isinstance(cls, ast.ClassDef) or cls.name.lower() != owner:
                continue
            for init in cls.body:
                if not isinstance(init, ast.FunctionDef) or init.name != "__init__":
                    continue
                if field not in {a.arg for a in init.args.args}:
                    continue
                for stmt in init.body:
                    if (
                        isinstance(stmt, ast.Assign)
                        and ast.unparse(stmt) == f"self.{field} = {field}"
                    ):
                        old = lines[stmt.lineno - 1]
                        pad = " " * stmt.col_offset
                        check = (
                            f'{pad}if "{char}" in {field}:\n'
                            f'{pad}    raise ValueError("Invalid {owner} {field}. A {name} is not allowed.")\n'
                        )
                        yield Proposal(
                            "validate-identifier", (Edit(path, old, check + old),)
                        )

    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef):
            continue
        body = "".join(lines[node.lineno - 1 : node.end_lineno])
        if (
            "file mode" in title
            and "binary" in issue.lower()
            and node.name in title
            and node.args.args
            and not node.args.kwonlyargs
            and not node.args.vararg
            and not node.args.kwarg
            and not {"text", "mode"} & {a.arg for a in node.args.args}
        ):
            # Restrict the new option to read-only modes. Preserve all existing defaults.
            last = lines[node.args.args[-1].lineno - 1]
            calls = [
                c
                for c in ast.walk(node)
                if isinstance(c, ast.Call)
                and isinstance(c.func, ast.Name)
                and c.func.id == "open"
                and len(c.args) == 1
                and not c.keywords
            ]
            header = "".join(lines[node.lineno - 1 : node.args.args[-1].lineno])
            if (
                len(calls) == 1
                and last.rstrip().endswith(",")
                and src.count(header) == 1
            ):
                anchor = lines[calls[0].lineno - 1]
                original = ast.get_source_segment(src, calls[0])
                if original not in anchor or not anchor.lstrip().startswith("with "):
                    continue
                pad = anchor[: len(anchor) - len(anchor.lstrip())]
                indent = last[: len(last) - len(last.lstrip())]
                signature = (
                    header
                    + f'{indent}*,\n{indent}text: bool = True,\n{indent}mode: str = "",\n'
                )
                check = (
                    f'{pad}if mode not in ("", "r", "t", "rt", "b", "rb"):\n'
                    f'{pad}    raise ValueError("Expected a read-only file mode")\n'
                )
                read = (
                    original[:-1]
                    + ', "rb" if mode in ("b", "rb") or not text else "r")'
                )
                edits = [
                    Edit(path, header, signature),
                    Edit(path, anchor, check + anchor.replace(original, read)),
                ]
                docs = next(
                    (s for s in body.splitlines(True) if ":param load:" in s), None
                )
                if docs:
                    edits.append(
                        Edit(
                            path,
                            docs,
                            docs
                            + f"{indent}:param text: Set to False to load bytes.\n{indent}:param mode: Optional read mode, b or rb for binary.\n",
                        )
                    )
                yield Proposal("binary-reader", tuple(edits))

        if (
            "routes" in title
            and "domain" in title
            and "rule_methods" in body
            and 'headers = ("Endpoint", "Methods", "Rule")' in body
            and "current_app.url_map.iter_rules()" in body
            and "click.echo" in body
        ):
            # Replace the fixed-width formatter only. Keep existing sorting and method filters.
            start = next(
                (
                    s
                    for s in node.body
                    if isinstance(s, ast.Assign)
                    and ast.unparse(s.targets[0]) == "headers"
                ),
                None,
            )
            if (
                not start
                or not isinstance(node.body[-1], ast.For)
                or not body.rstrip().endswith(".rstrip())")
            ):
                continue
            old = "".join(lines[start.lineno - 1 : node.end_lineno])
            code = """host_matching = current_app.url_map.host_matching
domains = [(rule.host if host_matching else rule.subdomain) or "" for rule in rules]
include_domain = any(domains)
headers = ["Endpoint", "Methods", "Rule"]
if include_domain:
    headers.insert(2, "Host" if host_matching else "Subdomain")
rows = [headers]
for rule, methods, domain in zip(rules, rule_methods, domains):
    cells = [rule.endpoint, methods, rule.rule]
    if include_domain:
        cells.insert(2, domain)
    rows.append(cells)
widths = [max(map(len, column)) for column in zip(*rows)]
rows.insert(1, ["-" * width for width in widths])
for cells in rows:
    click.echo("  ".join(value.ljust(width) for value, width in zip(cells, widths)).rstrip())"""
            new = "".join(" " * start.col_offset + s + "\n" for s in code.splitlines())
            yield Proposal("conditional-route-column", (Edit(path, old, new),))
