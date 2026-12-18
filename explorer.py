"""Read-only repository tools. Never import or execute target modules on the host."""

import ast
import math
import re
from collections import Counter
from pathlib import Path

from changes import source

WORD = re.compile(r"[A-Za-z_]\w{2,}", re.ASCII)
STOP = {
    "the",
    "and",
    "for",
    "not",
    "that",
    "you",
    "with",
    "from",
    "this",
    "have",
    "when",
    "are",
    "was",
    "has",
    "but",
    "can",
    "use",
    "using",
    "should",
    "would",
    "could",
    "does",
    "into",
    "there",
    "been",
    "will",
    "any",
    "def",
    "self",
    "return",
    "true",
    "false",
    "none",
    "try",
    "import",
    "class",
}


def terms(s):
    return {w.lower() for w in WORD.findall(s)} - STOP


def frame_hints(s):
    return [
        (p, int(n))
        for p, n in re.findall(
            r'([\w./-]+\.py)(?::|", line )(\d{1,7})', s.replace("\\", "/")
        )
    ]


class Browser:
    def __init__(self, root):
        self.root = Path(root)
        self.texts = {}
        self.keys = {}
        self.df = Counter()
        for path in sorted(self.root.rglob("*.py")):
            rel = path.relative_to(self.root)
            if any(
                p.startswith(".")
                or p
                in {"build", "dist", "node_modules", "vendor", "venv", "migrations"}
                for p in rel.parts
            ):
                continue
            try:
                text = source(self.root, rel.as_posix()).replace("\r\n", "\n")
            except (ValueError, OSError):
                continue
            if not text.strip():
                continue
            name = rel.as_posix()
            self.texts[name] = text
            keys = terms(text)
            self.keys[name] = keys
            self.df.update(keys)

    def frames(self, log, trial=None):
        """Map public traceback frames back to clean sources after a rejected edit."""
        from difflib import SequenceMatcher

        found = []
        for raw, number in frame_hints(log):
            path = raw.removeprefix("/work/").removeprefix("./")
            if path not in self.texts:
                continue
            before = self.texts[path].splitlines()
            after = (trial or {}).get(path, self.texts[path]).splitlines()
            if not 1 <= number <= len(after):
                continue
            if before != after:
                for op, i, j, a, b in SequenceMatcher(
                    None, before, after
                ).get_opcodes():
                    if a <= number - 1 < b:
                        number = (
                            i + number - a if op == "equal" else min(i + 1, len(before))
                        )
                        break
            if (path, number) not in found:
                found.append((path, number))
        return found[-5:]

    def search(self, query, limit=6):
        q = terms(query)
        title = terms(query.strip().split("\n", 1)[0][:260])
        quoted = terms(" ".join(re.findall(r"\x60([^\x60\n]{1,80})\x60", query)))
        weights = {
            w: (1 + 2 * (w in title) + 1.5 * (w in quoted))
            * math.log(1 + len(self.keys) / (self.df[w] + 1))
            for w in q
        }
        frames = frame_hints(query)

        def score(path):
            hits = q & self.keys[path]
            path_tokens = terms(path.replace("/", " "))
            return (
                100 * any(p == path or p.endswith("/" + path) for p, _ in frames)
                + 70 * (path in query)
                + 10 * len(path_tokens & title)
                + sum(weights[k] for k in sorted(hits))
                / (len(self.keys[path]) + 1) ** 0.18
            )

        ranked = sorted(self.keys, key=score, reverse=True)[:30]
        results = []
        for path in ranked:
            rows = self.texts[path].splitlines()
            direct = [
                n
                for p, n in frames
                if (p == path or p.endswith("/" + path)) and 1 <= n <= len(rows)
            ]
            pattern = re.compile(r"^\s*(?:async\s+)?(?:class|def)\s+(\w+)")
            best = (-1, 1)
            for i, row in enumerate(rows, 1):
                match = pattern.match(row)
                key = match[1].lower() if match else ""
                value = sum(weights[t] for t in sorted(terms(row) & q))
                if key in q:
                    value += (38 if key in title else 16) + 2 * weights[key]
                if row.strip() and len(row.strip()) >= 12 and row.strip() in query:
                    value += 40
                if row.lstrip().startswith("#"):
                    value *= 0.35
                if value > best[0]:
                    best = (value, i)
            line = direct[-1] if direct else best[1]
            results.append((score(path) + min(best[0], 100) * 0.65, path, line))
        return [(p, n) for _, p, n in sorted(results, reverse=True)[:limit]]

    def implementation(self, path, line):
        """Move hits inside long documentation blocks to the first executable line."""
        try:
            tree = ast.parse(self.texts[path])
        except (SyntaxError, RecursionError):
            return line
        for fn in ast.walk(tree):
            if not isinstance(
                fn, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
            ):
                continue
            first = fn.body[0]
            if (
                isinstance(first, ast.Expr)
                and isinstance(first.value, ast.Constant)
                and isinstance(first.value.value, str)
                and len(fn.body) > 1
                and fn.lineno <= line <= first.end_lineno
                and first.end_lineno - fn.lineno >= 8
            ):
                return fn.body[1].lineno
        return line

    def read(self, path, line, radius=14):
        if path not in self.texts or type(line) != int:
            raise ValueError("unknown location")
        rows = self.texts[path].splitlines(keepends=True)
        if not 1 <= line <= len(rows):
            raise ValueError("invalid line")
        start = max(1, line - radius)
        end = min(len(rows), line + radius)
        # Center a short routine on its body instead of the preceding docstring.
        if re.match(r"^\s*(?:async )?def ", rows[line - 1]):
            start = max(1, line - 2)
            end = min(len(rows), line + 2 * radius - 2)
        return {
            "path": path,
            "line": line,
            "start": start,
            "end": end,
            "view": "\n".join(
                f"{i}|{rows[i - 1].rstrip()}" for i in range(start, end + 1)
            ),
        }

    def dependencies(self, window):
        """Give the planner a bounded menu of actual project callees."""
        path = window["path"]
        try:
            tree = ast.parse(self.texts[path])
        except (SyntaxError, RecursionError):
            return []
        found = []
        tried = set()
        for node in ast.walk(tree):
            if (
                not isinstance(node, ast.Call)
                or not window["start"] <= node.lineno <= window["end"]
            ):
                continue
            call = node.func
            symbol = (
                call.id
                if isinstance(call, ast.Name)
                else call.attr
                if isinstance(call, ast.Attribute)
                else ""
            )
            if not symbol or symbol in tried or len(tried) >= 20:
                continue
            tried.add(symbol)
            try:
                target, line = self.follow(path, symbol)
            except ValueError:
                continue
            if target == path and window["start"] <= line <= window["end"]:
                continue
            found.append(
                {
                    "symbol": symbol,
                    "path": target,
                    "line": line,
                    "call_line": node.lineno,
                }
            )
            if len(found) >= 6:
                break
        return found

    def follow(self, path, name):
        if path not in self.texts or not WORD.fullmatch(name):
            raise ValueError("bad symbol")
        try:
            tree = ast.parse(self.texts[path])
        except SyntaxError:
            tree = ast.Module(body=[], type_ignores=[])
        module = ""
        for node in tree.body:
            if isinstance(node, ast.ImportFrom):
                for alias in node.names:
                    if (alias.asname or alias.name) == name:
                        name = alias.name
                        module = (node.module or "").replace(".", "/") + ".py"
        pattern = re.compile(
            r"(?m)^\s*(?:async\s+)?(?:def|class)\s+" + re.escape(name) + r"\b"
        )
        matches = []
        for p, text in self.texts.items():
            if name.lower() not in self.keys[p]:
                continue
            m = pattern.search(text)
            if m:
                matches.append(
                    (
                        bool(module and p.endswith(module)),
                        p == path,
                        p,
                        text.count("\n", 0, m.end()) + 1,
                    )
                )
        if not matches:
            raise ValueError("definition missing")
        return max(matches)[2:]
