"""Bound a multi-site transaction to numbered lines of an observed module."""

import re
import textwrap

from autonomous import executable
from changes import Edit, Proposal, review
from protocol import record


def focus(browser, w, issue):
    path = w["path"]
    text = browser.texts[path]
    rows = text.splitlines(keepends=True)
    # Prefer explicit source lines, then clusters of quoted identifiers.
    anchors = re.findall(re.escape(path) + r"#L(\d+)", issue)
    quoted = set(re.findall(r"""["'\x60]([a-zA-Z_]\w{1,64})["'\x60]""", issue))
    loc = w["line"]
    if anchors and 0 < int(anchors[0]) <= len(rows):
        loc = int(anchors[0])
    elif quoted:
        positions = {}
        for i, row in enumerate(rows, 1):
            keys = (
                set(re.findall(r"""["'\x60]([a-zA-Z_]\w{1,64})["'\x60]""", row))
                & quoted
            )
            if keys:
                positions[i] = keys

        def score(n):
            nearby = set().union(
                *(positions.get(j, set()) for j in range(n - 7, n + 8))
            )
            return len(nearby), -abs(n - loc)

        if positions:
            best = max(positions, key=score)
            if score(best)[0] >= 2:
                loc = best
    start = max(1, loc - 20)
    end = min(len(rows), loc + 33)
    while start < end and len("".join(rows[start - 1 : end])) > 3300:
        if loc - start > end - loc:
            start += 1
        else:
            end -= 1
    return dict(w, line=loc, start=start, end=end, view="".join(rows[start - 1 : end]))


def format_request(w):
    rows = {
        str(i): s for i, s in enumerate(w["view"].splitlines(), w["start"]) if s.strip()
    }
    ids = [n for n, row in rows.items() if not row.lstrip().startswith("#")]
    if not ids:
        raise ValueError("no editable lines")
    schema = record(
        edits={
            "type": "array",
            "items": record(
                line={"type": "string", "enum": ids}, code={"type": "string"}
            ),
            "minItems": 1,
            "maxItems": 6,
        }
    )
    return "\n".join(k + "|" + v for k, v in rows.items()), schema


def compile_module(w, obj):
    rows = w["view"].splitlines(keepends=True)
    seen = set()
    if not isinstance(obj["edits"], list) or not 1 <= len(obj["edits"]) <= 6:
        raise ValueError("bad edit count")
    for item in obj["edits"]:
        i = int(item["line"]) - w["start"]
        if (
            not 0 <= i < len(rows)
            or i in seen
            or not rows[i].strip()
            or rows[i].lstrip().startswith("#")
        ):
            raise ValueError("duplicate or hidden target")
        seen.add(i)
        code = item["code"]
        if (
            not isinstance(code, str)
            or len(code) > 2400
            or any(c in code for c in ("\r", "\x00", "\x60\x60\x60"))
        ):
            raise ValueError("invalid code")
        pad = re.match(r"[ \t]*", rows[i])[0]
        block = textwrap.dedent(code.strip("\n")).rstrip()
        rows[i] = textwrap.indent(block, pad) + "\n" if block else ""
    return Edit(w["path"], w["view"], "".join(rows))


def check_modules(browser, edits):
    from staged import unresolved

    if len({e.path for e in edits}) != len(edits):
        raise ValueError("modules must differ")
    diff, changed = review(browser.root, Proposal("agent", tuple(edits)))
    for path, value in changed.items():
        src = browser.texts[path]
        if executable(src) == executable(value):
            raise ValueError("no behavior change")
        missing = unresolved(value) - unresolved(src)
        if missing:
            raise ValueError("unbound global: " + ", ".join(sorted(missing))[:90])
    return diff, sorted(changed)
