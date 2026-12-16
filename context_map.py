"""Static one-hop context for direct calls, without importing any repository code."""

import ast
import textwrap
from collections import defaultdict
from dataclasses import asdict

from engine import index


def locate(root, signal, symbol=None):
    spans = [span for span in index(root, signal) if len(span.code) < 6000]
    if symbol:
        spans.sort(key=lambda s: s.name != symbol)
    by_name = defaultdict(list)
    for span in spans:
        by_name[span.name].append(span)
    edges = []
    for caller in spans:
        try:
            tree = ast.parse(textwrap.dedent(caller.code))
        except SyntaxError:
            # Some multiline strings prevent isolated methods from dedenting.
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
                continue
            matches = by_name.get(node.func.id, [])
            if len(matches) == 1 and caller != matches[0]:
                edges.append((caller, matches[0]))
    # Preserve the top two lexical targets and promote their nearest neighbors.
    roots = spans[:2]
    neighbors = [b if a in roots else a for a, b in edges if a in roots or b in roots]
    chosen = list(dict.fromkeys(roots + neighbors + spans[:5]))[:5]
    ids = {s: i for i, s in enumerate(chosen)}
    links = sorted({(ids[a], ids[b]) for a, b in edges if a in ids and b in ids})
    return {
        "locations": [asdict(s) for s in chosen],
        "links": [list(edge) for edge in links],
    }
