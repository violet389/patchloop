"""Fixed synthetic arithmetic regressions. No reference source is passed to the repair loop."""

from itertools import product
from pathlib import Path
import json

# name, broken expression, business oracle. Integer amounts use the smallest currency unit.
CASES = [
    ("licenses", "a + b + c", lambda a, b, c: a + b * c),
    ("setup_fee", "a + b + c", lambda a, b, c: a * b + c),
    ("two_orders", "a * b + c + d", lambda a, b, c, d: a * b + c * d),
    ("split_bill", "(a + b) * c", lambda a, b, c: (a + b) // c),
    ("unboxed", "a // b", lambda a, b: a % b),
    ("packs", "a % b", lambda a, b: a // b),
    ("elapsed", "a + b", lambda a, b: a - b),
    ("gross", "a - b", lambda a, b: a + b),
    ("remaining", "a + b * c", lambda a, b, c: a - b * c),
    ("per_unit", "a * b + c", lambda a, b, c: a // b + c),
    ("net", "a * b + c", lambda a, b, c: a * b - c),
    ("transfer", "a + b - c", lambda a, b, c: a - b - c),
    ("credit", "a - b - c", lambda a, b, c: a - b + c),
    ("area", "a + b", lambda a, b: a * b),
    ("freight", "a + (b + c)", lambda a, b, c: a * (b + c)),
    ("capacity", "a * (b + c)", lambda a, b, c: a * (b - c)),
    ("effort", "(a - b) * c", lambda a, b, c: (a + b) * c),
    ("tax_basis", "a * b - b", lambda a, b, c: a * b - c),
    ("surcharge", "a * c + c", lambda a, b, c: a * b + c),
    ("reserve", "a - a * c", lambda a, b, c: a - b * c),
    ("refund", "a + b * a", lambda a, b, c: a + b * c),
    ("round_up", "(a + b - 0) // b", lambda a, b: (a + b - 1) // b),
    ("start_index", "a * b + 1", lambda a, b: a * b),
    ("slots", "a * b - 1", lambda a, b: a * b + 1),
    # Beyond the one-edit scope. Count them in the denominator too.
    ("minimum", "a + b", lambda a, b: min(a, b)),
    ("tier", "a + b", lambda a, b: 0 if a >= b else b - a),
    ("two_fixes", "a + b + c + d", lambda a, b, c, d: a * b + c * d),
    ("cap", "a * b", lambda a, b, c: min(a * b, c)),
]


def score():
    from clarify import solve, parse, run

    rows = []
    for name, expr, oracle in CASES:
        n = oracle.__code__.co_argcount
        source = f"def {name}({', '.join('abcd'[:n])}):\n    return {expr}\n"
        original = parse(source)
        # First disagreement in lexicographic order. Same seed for both arms.
        sample = next(
            x for x in product(range(1, 6), repeat=n) if run(original, x) != oracle(*x)
        )
        seed = [(sample, oracle(*sample))]
        result = solve(source, seed, lambda args, values: oracle(*args))
        alone = solve(source, seed, lambda args, values: oracle(*args), confirm=False)
        held = list(product(range(6, 13), repeat=n))

        def check(code):
            if not code:
                return None
            fn = parse(code)
            return sum(run(fn, x) == oracle(*x) for x in held)

        initial = check(result["first"])
        final = check(result["candidate"])
        rows.append(
            dict(
                name=name,
                seed=sample,
                expected=seed[0][1],
                choices=result["initial"],
                questions=len(result["questions"]),
                status=result["status"],
                tests=len(held),
                first=initial,
                clarified=check(alone["candidate"]),
                after=final,
            )
        )
    return {
        "scope": "synthetic integer rules; oracle answers up to three questions; no model",
        "tasks": len(rows),
        "checks": sum(r["tests"] for r in rows),
        "first_pass": sum(r["first"] == r["tests"] for r in rows),
        "clarified_pass": sum(r["clarified"] == r["tests"] for r in rows),
        "clarified_wrong": sum(
            r["clarified"] is not None and r["clarified"] < r["tests"] for r in rows
        ),
        "after_pass": sum(r["after"] == r["tests"] for r in rows),
        "withheld": sum(r["after"] is None for r in rows),
        "wrong_export": sum(
            r["after"] is not None and r["after"] < r["tests"] for r in rows
        ),
        "asked": sum(r["questions"] > 0 for r in rows),
        "rows": rows,
    }


if __name__ == "__main__":
    report = score()
    print({k: v for k, v in report.items() if k != "rows"})
    Path("results/formulas.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
