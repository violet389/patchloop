"""Ask for missing business examples before proposing a change. Never import input code."""

import argparse
import ast
import difflib
import itertools
import json
import keyword
import re
from collections import Counter
from pathlib import Path

import probe
from engine import Span
from structural import expanded


def parse(source):
    names, expr = probe.formula(source)
    fn = ast.parse(source).body[0]
    if (
        len(set(names)) != len(names)
        or any(arg.annotation for arg in fn.args.args)
        or fn.returns
    ):
        raise ValueError("Use distinct, unannotated parameters")
    for x in ast.walk(expr):
        if isinstance(x, ast.Name) and x.id in names:
            continue
        if isinstance(x, ast.Constant):
            probe.integer(x.value)
            continue
        if not isinstance(x, (ast.Load, ast.BinOp, ast.UnaryOp, ast.USub, *probe.OPS)):
            raise ValueError("Only simple integer expressions are supported")
    return names, expr


def run(formula, args):
    return probe.predict(formula, args)


def compatible(code, examples):
    try:
        model = parse(code)
        return all(run(model, x) == y for x, y in examples)
    except (ValueError, SyntaxError, RecursionError):
        return False


def generate(source):
    fn = ast.parse(source).body[0]
    span = Span("input.py", fn.name, 0, fn.end_lineno, source)
    seen = {source}
    for action in expanded([span]):
        code = action["replacement"]
        if code not in seen:
            seen.add(code)
            yield code


def question(choices, n):
    """Minimize the largest remaining group, preferring small positive examples."""
    models = [parse(c) for c in choices]
    best = None
    for x in itertools.product((1, 2, 3, 4, 5), repeat=n):
        try:
            values = [run(f, x) for f in models]
        except ValueError:
            continue
        groups = Counter(values)
        if len(groups) < 2:
            continue
        score = (max(groups.values()), -len(groups), sum(x), x)
        if not best or score < best[0]:
            best = (score, x, values)
            if score[0] == 1:
                break
    return best and best[1:]


def confirm_input(choices, checks, n):
    # Unequal inputs exercise argument swaps. Prefer a point far from previous answers.
    points = itertools.permutations(range(1, 6), n)
    fn = parse(choices[0])

    def distance(x):
        return min(sum(abs(a - b) for a, b in zip(x, y)) for y, _ in checks)

    for x in sorted(points, key=distance, reverse=True):
        if not distance(x):
            continue
        try:
            return x, run(fn, x)
        except ValueError:
            continue
    return None


def solve(source, examples, answer=None, *, confirm=True):
    names, _ = parse(source)
    if not 1 <= len(examples) <= 32:
        raise ValueError("Provide 1 to 32 examples")
    checks = []
    for args, y in examples:
        if len(args) != len(names):
            raise ValueError("Incorrect arity")
        checks.append((tuple(probe.integer(v) for v in args), probe.integer(y)))
    result = {
        "status": "unchanged",
        "questions": [],
        "checks": checks,
        "initial": 0,
        "first": None,
        "candidate": None,
    }
    if compatible(source, checks):
        return result
    options = [c for c in generate(source) if compatible(c, checks)]
    result.update(initial=len(options), first=options[0] if options else None)
    while len(options) > 1:
        result["status"] = "needs_clarification"
        if len(result["questions"]) >= 3:
            return result
        q = question(options, len(names))
        if not q:
            return result
        x, values = q
        record = {"args": x, "values": values, "answer": None}
        result["questions"].append(record)
        response = answer(x, tuple(sorted(set(values)))) if answer else None
        if response is None:
            return result
        record["answer"] = probe.integer(response)
        checks.append((x, response))
        options = [opt for opt, y in zip(options, values) if y == response]
    if not options:
        result["status"] = "no_match"
        return result
    if confirm:
        result["status"] = "needs_clarification"
        verify = confirm_input(options, checks, len(names))
        if not verify or len(result["questions"]) >= 3:
            return result
        x, prediction = verify
        record = {"args": x, "values": [], "answer": None}
        result["questions"].append(record)
        response = answer(x, ()) if answer else None
        if response is None:
            return result
        record["answer"] = probe.integer(response)
        checks.append((x, response))
        if prediction != response:
            result["status"] = "rejected"
            return result
    if compatible(options[0], checks):
        result.update(status="review", candidate=options[0])
    return result


def artifacts(filename, source, result):
    if result["status"] != "review" or not result["candidate"]:
        raise ValueError("No reviewable patch")
    if not re.fullmatch(r"[A-Za-z_]\w*\.py", filename) or keyword.iskeyword(
        filename[:-3]
    ):
        raise ValueError("Provide a simple Python module filename")
    if not compatible(result["candidate"], result["checks"]):
        raise ValueError("Candidate no longer matches")
    diff = "".join(
        difflib.unified_diff(
            source.splitlines(True),
            result["candidate"].splitlines(True),
            "a/" + filename,
            "b/" + filename,
        )
    )
    name = ast.parse(source).body[0].name
    test = f"from {filename[:-3]} import {name}\n\n\ndef test_confirmed_examples():\n"
    for args, y in result["checks"]:
        test += f"    assert {name}({', '.join(map(str, args))}) == {y}\n"
    return diff, test


def ask(args, values):
    print(
        f"输入 {args} 时，候选预测为 {values}。"
        if values
        else f"请用新输入 {args} 独立核对最后一份候选。"
    )
    try:
        raw = input("请输入业务期望值，直接回车可暂停：").strip()
    except EOFError:
        return None
    return int(raw) if raw else None


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("module", type=Path)
    p.add_argument("--case", action="append", required=True, help="e.g. 5,2,5=15")
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    if args.module.stat().st_size > 6000:
        p.error("Use a file containing a single short function")
    source = args.module.read_text("utf-8")
    if not source.endswith("\n"):
        p.error("Source file must end with a newline")
    cases = []
    for case in args.case:
        left, right = case.split("=")
        cases.append((tuple(map(int, left.split(","))), int(right)))
    result = solve(source, cases, ask)
    args.out.mkdir(parents=True, exist_ok=False)
    record = {k: v for k, v in result.items() if k not in ("candidate", "first")}
    (args.out / "trace.json").write_text(
        json.dumps(record, indent=2) + "\n", encoding="utf-8"
    )
    print(result["status"], args.out)
    if result["candidate"]:
        diff, test = artifacts(args.module.name, source, result)
        (args.out / "candidate.patch").write_text(diff, encoding="utf-8", newline="\n")
        (args.out / "test_confirmed.py").write_text(
            test, encoding="utf-8", newline="\n"
        )
        print(diff)
