"""Static hints from public integer assertions. Never import or execute a project."""

import ast
import itertools
import operator

OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
}
LIMIT = 10**9


def integer(value):
    if type(value) is not int or abs(value) > LIMIT:
        raise ValueError("outside integer subset")
    return value


def expression(node, variables):
    if isinstance(node, ast.Name) and node.id in variables:
        return variables[node.id]
    if isinstance(node, ast.Constant):
        return integer(node.value)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        return -expression(node.operand, variables)
    if isinstance(node, ast.BinOp) and type(node.op) in OPS:
        try:
            return integer(
                OPS[type(node.op)](
                    expression(node.left, variables), expression(node.right, variables)
                )
            )
        except ZeroDivisionError as exc:
            raise ValueError("zero divisor") from exc
    raise ValueError("unsupported expression")


def formula(code):
    if len(code) > 6000 or code[:1].isspace():
        raise ValueError("require a top-level function")
    tree = ast.parse(code)
    if len(tree.body) != 1 or not isinstance(tree.body[0], ast.FunctionDef):
        raise ValueError("require one function")
    fn = tree.body[0]
    a = fn.args
    if (
        fn.decorator_list
        or a.vararg
        or a.kwarg
        or a.kwonlyargs
        or a.defaults
        or a.posonlyargs
        or not 1 <= len(a.args) <= 4
    ):
        raise ValueError("unsupported signature")
    body = fn.body[1:] if ast.get_docstring(fn, clean=False) is not None else fn.body
    if (
        len(body) != 1
        or not isinstance(body[0], ast.Return)
        or len(list(ast.walk(body[0]))) > 40
    ):
        raise ValueError("require a short return expression")
    return [p.arg for p in a.args], body[0].value


def public_examples(base):
    """Only literal assert f(1,2)==3 in a direct, unaliased top-level import."""
    found = {}
    tests = sorted(
        p
        for p in base.rglob("*.py")
        if p.name.startswith("test_") or p.name.endswith("_test.py")
    )
    for path in tests[:32]:
        if path.stat().st_size > 65536:
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeError, RecursionError):
            continue
        bindings = {}
        for stmt in tree.body:
            if isinstance(stmt, ast.ImportFrom) and stmt.module and not stmt.level:
                for symbol in stmt.names:
                    if not symbol.asname:
                        bindings.setdefault(symbol.name, set()).add(
                            stmt.module.replace(".", "/") + ".py"
                        )
        for fn in tree.body:
            if not isinstance(fn, ast.FunctionDef) or not fn.name.startswith("test_"):
                continue
            for stmt in fn.body:
                if not isinstance(stmt, ast.Assert) or not isinstance(
                    stmt.test, ast.Compare
                ):
                    continue
                check = stmt.test
                call = check.left
                if (
                    len(check.ops) != 1
                    or not isinstance(check.ops[0], ast.Eq)
                    or not isinstance(call, ast.Call)
                    or not isinstance(call.func, ast.Name)
                    or call.keywords
                    or not 1 <= len(call.args) <= 4
                ):
                    continue
                name = call.func.id
                files = bindings.get(name, set())
                args = [*call.args, check.comparators[0]]
                if len(files) != 1 or not all(
                    isinstance(x, ast.Constant)
                    and type(x.value) is int
                    and abs(x.value) <= LIMIT
                    for x in args
                ):
                    continue
                key = (next(iter(files)), name)
                bucket = found.setdefault(key, [])
                if len(bucket) < 32:
                    bucket.append(([x.value for x in call.args], args[-1].value))
    return found


def predict(parsed, args):
    names, expr = parsed
    if len(names) != len(args):
        raise ValueError("arity mismatch")
    return expression(expr, dict(zip(names, args)))


def witness(choices):
    """Search a deterministic, bounded grid. Predictions are not expected answers."""
    if len(choices) < 2:
        return None
    _, first = choices[0]
    for args in itertools.islice(
        itertools.product((1, 2, 3, 0), repeat=len(first[0])), 64
    ):
        try:
            predictions = [predict(f, args) for _, f in choices]
        except ValueError:
            continue
        if len(set(predictions)) > 1:
            return {
                "inputs": dict(zip(first[0], args)),
                "outputs": [
                    {"pick": i, "value": v} for (i, _), v in zip(choices, predictions)
                ],
            }
    return None


def prioritize(spans, actions, menu, examples):
    """Keep unsupported candidates in place. Rank consistent edits within each function."""
    groups = {}
    for position, row in enumerate(menu):
        candidate = actions[row["pick"]]
        span = spans[candidate["id"]]
        cases = examples.get((span.path, span.name))
        if not cases:
            continue
        try:
            parsed = formula(candidate["replacement"])
            matches = sum(predict(parsed, args) == target for args, target in cases)
        except (SyntaxError, ValueError, RecursionError):
            continue
        groups.setdefault(candidate["id"], []).append(
            (position, matches, len(cases), parsed)
        )
    ranked = list(menu)
    evidence = []
    for span_id, records in groups.items():
        ordered = sorted(records, key=lambda row: -row[1])
        for (position, *_), (source, *_) in zip(records, ordered):
            ranked[position] = menu[source]
        compatible = [
            (menu[pos]["pick"], parsed) for pos, n, m, parsed in records if n == m
        ]
        evidence.append(
            {
                "function": spans[span_id].name,
                "checks": records[0][2],
                "examined": len(records),
                "compatible": [i for i, _ in compatible],
                "witness": witness(compatible),
            }
        )
    return ranked, evidence
