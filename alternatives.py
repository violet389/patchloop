"""Optional model-ranked, test-gated fallback after a rejected free-form edit."""

import ast
import hashlib
import io
import tokenize

from changes import Proposal, review
from engine import MUTATIONS


def options(browser, visible, tried, compile_edits, retained=()):
    """Propose unique token substitutions only in inspected executable statements."""
    menu = []
    for i, w in visible.items():
        src = browser.texts[w["path"]]
        if len(src) > 80000:
            continue
        try:
            tree = ast.parse(src)
        except (SyntaxError, RecursionError):
            continue
        eligible = set()
        for node in ast.walk(tree):
            if (
                isinstance(node, (ast.Compare, ast.BinOp))
                and node.lineno == node.end_lineno
            ):
                eligible.add(node.lineno)
        for token in tokenize.generate_tokens(io.StringIO(src).readline):
            line, col = token.start
            if (
                line not in eligible
                or not w["start"] <= line <= w["end"]
                or token.type != tokenize.OP
            ):
                continue
            for replacement in MUTATIONS.get(token.string, ()):
                code = (
                    token.line[:col] + replacement + token.line[token.end[1] :]
                ).strip()
                if len(code) > 160:
                    continue
                item = {"file": i, "start": line, "end": line, "code": code}
                try:
                    diff, _ = review(
                        browser.root,
                        Proposal(
                            "agent",
                            retained + compile_edits(browser, visible, [item]).edits,
                        ),
                    )
                except (ValueError, TypeError, SyntaxError):
                    continue
                if hashlib.sha256(diff.encode()).hexdigest() not in tried:
                    menu.append(item)
                    if len(menu) >= 8:
                        return menu
    return menu
