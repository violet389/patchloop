"""Bounded one-site edits inside a function body. Never import the target."""

import ast
import io
import tokenize

from engine import candidates

SCOPES = (
    ast.FunctionDef,
    ast.AsyncFunctionDef,
    ast.ClassDef,
    ast.Lambda,
    ast.ListComp,
    ast.DictComp,
    ast.SetComp,
    ast.GeneratorExp,
)
OPERATORS = {
    "/": ("//", "%", "*"),
    "//": ("/", "%"),
    "%": ("//", "/"),
    "*": ("-", "//"),
    "-": ("*",),
    ">=": ("<=", "<"),
    "<=": (">=", ">"),
    ">": ("<=",),
    "<": (">=",),
    "and": ("or",),
    "or": ("and",),
    "+=": ("-=",),
    "-=": ("+=",),
    "&": ("|", "^"),
    "|": ("&", "^"),
    "^": ("&", "|"),
    "&=": ("|=", "^="),
    "|=": ("&=", "^="),
    "^=": ("&=", "|="),
}


def body_nodes(fn):
    todo = list(reversed(fn.body))
    while todo:
        node = todo.pop()
        if isinstance(node, SCOPES):
            continue
        yield node
        todo.extend(reversed(list(ast.iter_child_nodes(node))))


def sites(fn):
    params = [a.arg for a in (*fn.args.posonlyargs, *fn.args.args, *fn.args.kwonlyargs)]
    names = [p for p in params if p not in {"self", "cls"}]
    loads = []
    for node in body_nodes(fn):
        if isinstance(node, ast.Constant):
            v = node.value
            if type(v) is int and v in (0, 1):
                yield node, str(1 - v), "boundary"
            elif type(v) is bool:
                yield node, str(not v), "boolean"
        if isinstance(node, ast.Call) and len(node.args) == 2:
            a, b = node.args
            if a.lineno == b.end_lineno and all(
                isinstance(
                    n,
                    (
                        ast.Name,
                        ast.Constant,
                        ast.BinOp,
                        ast.UnaryOp,
                        ast.Load,
                        ast.operator,
                        ast.unaryop,
                    ),
                )
                for arg in (a, b)
                for n in ast.walk(arg)
            ):
                yield (a, b), None, "swap arguments"
        if (
            isinstance(node, ast.Name)
            and isinstance(node.ctx, ast.Load)
            and node.id in names
        ):
            loads.append(node)
    for node in loads:
        for other in names[:8]:
            if other != node.id:
                yield node, other, "parameter"


def edits(span):
    # AST columns are UTF-8 byte offsets. Do not dedent or reprint the function.
    code = span.code
    wrapped = code[0].isspace()
    try:
        tree = ast.parse(("if True:\n" if wrapped else "") + code)
    except SyntaxError:
        return
    fn = tree.body[0].body[0] if wrapped else tree.body[0]
    lines = code.splitlines(keepends=True)
    for tok in tokenize.generate_tokens(io.StringIO(code).readline):
        if tok.type not in (tokenize.OP, tokenize.NAME) or tok.string not in OPERATORS:
            continue
        row, col = tok.start
        first = fn.body[0]
        line = lines[row - 1]
        if (row + wrapped, len(line[:col].encode())) < (first.lineno, first.col_offset):
            continue
        for op in OPERATORS[tok.string]:
            yield row, line[:col] + op + line[tok.end[1] :], f"{tok.string} → {op}"
    for site, value, kind in sites(fn):
        a, b = site if isinstance(site, tuple) else (site, site)
        row = a.lineno - wrapped
        if b.end_lineno != a.lineno:
            continue
        raw = lines[row - 1].encode()
        start, end = a.col_offset, b.end_col_offset
        if value is None:
            sep = raw[a.end_col_offset : b.col_offset]
            if sep.strip() != b",":
                continue
            value = (
                raw[b.col_offset : end] + sep + raw[start : a.end_col_offset]
            ).decode()
        old = raw[start:end].decode()
        yield (
            row,
            (raw[:start] + value.encode() + raw[end:]).decode(),
            f"{kind}: {old} → {value}",
        )


def expanded(spans):
    # Preserve the original menu prefix, even when several functions compete.
    yield from candidates(spans)
    yield from additional(spans)


def additional(spans):
    for i, span in enumerate(spans):
        seen = set()
        lines = span.code.splitlines(keepends=True)
        for row, line, operation in edits(span):
            replacement = "".join([*lines[: row - 1], line, *lines[row:]])
            if replacement in seen or replacement == span.code:
                continue
            seen.add(replacement)
            yield {
                "id": i,
                "replacement": replacement,
                "operation": operation,
                "reason": f"Try {operation} at line {span.start + row}",
            }
            if len(seen) >= 128:
                break
