"""Tree-sitter definitions, Python AST validation, stack frames and optional dense ranking."""

from pathlib import Path
from dataclasses import asdict
import ast
import hashlib
import re

from engine import Span

BASE = "https://huggingface.co/Xenova/bge-small-zh-v1.5/resolve/75c43b069aac4d136ba6bc1122f995fedcfd2781/"
FILES = {
    "tokenizer.json": "48cea5d44424912a6fd1ea647bf4fe50b55ab8b1e5879c3275f80e339e8fae26",
    "onnx/model_quantized.onnx": "15b717c382bcb518ba457b93ea6850ede7f4f1cd8937454aa06972366cd19bcc",
}


def verify(name, data):
    if hashlib.sha256(data).hexdigest() != FILES[name]:
        raise ValueError("checksum mismatch")
    return data


class Encoder:
    def __init__(self, folder):
        from tokenizers import Tokenizer
        import onnxruntime as ort

        def read(k):
            return verify(k, (Path(folder) / Path(k).name).read_bytes())

        self.tok = Tokenizer.from_str(read("tokenizer.json").decode())
        self.tok.no_truncation()
        self.tok.no_padding()
        self.batch = Tokenizer.from_str(self.tok.to_str())
        self.batch.enable_truncation(max_length=160)
        self.batch.enable_padding()
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        self.model = ort.InferenceSession(
            read("onnx/model_quantized.onnx"),
            options,
            providers=["CPUExecutionProvider"],
        )

    def count(self, text):
        return len(self.tok.encode(text, add_special_tokens=False).ids)

    def encode(self, texts):
        import numpy as np

        parts = []
        for i in range(0, len(texts), 16):
            batch = self.batch.encode_batch(texts[i : i + 16])
            inputs = {
                k: np.asarray([getattr(t, attr) for t in batch], dtype=np.int64)
                for k, attr in [
                    ("input_ids", "ids"),
                    ("token_type_ids", "type_ids"),
                    ("attention_mask", "attention_mask"),
                ]
            }
            matrix = self.model.run(["last_hidden_state"], inputs)[0][:, 0, :]
            parts.append(
                matrix / np.maximum(np.linalg.norm(matrix, axis=1, keepdims=True), 1e-9)
            )
        return np.concatenate(parts)


def symbols(root):
    from tree_sitter import Language, Parser
    import tree_sitter_python

    parser = Parser(Language(tree_sitter_python.language()))
    for file in sorted(root.rglob("*.py")):
        rel = file.relative_to(root)
        if (
            file.is_symlink()
            or not file.resolve().is_relative_to(root.resolve())
            or any(
                p.startswith(".") or p in ("test", "tests", "venv", "build")
                for p in rel.parts
            )
            or file.name.startswith(("test", "conftest"))
            or file.name.endswith("_test.py")
            or file.stat().st_size > 1000000
        ):
            continue
        try:
            source = file.read_text(encoding="utf8")
            tree = ast.parse(source)
        except (UnicodeError, SyntaxError, RecursionError):
            continue
        rows = source.splitlines(keepends=True)
        todo = [parser.parse(source.encode()).root_node]
        valid = set()
        while todo:
            node = todo.pop()
            if node.type == "function_definition" and not node.has_error:
                valid.add(node.start_point.row + 1)
            todo.extend(node.named_children)
        for node in ast.walk(tree):
            if (
                not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                or node.lineno not in valid
            ):
                continue
            code = "".join(rows[node.lineno - 1 : node.end_lineno])
            if len(code) > 6000:
                continue
            args = [c.func for c in ast.walk(node) if isinstance(c, ast.Call)]
            names = {f.id for f in args if isinstance(f, ast.Name)}
            names.update(
                f.attr
                for f in args
                if isinstance(f, ast.Attribute)
                and isinstance(f.value, ast.Name)
                and f.value.id in ("self", "cls")
            )
            yield (
                Span(rel.as_posix(), node.name, node.lineno - 1, node.end_lineno, code),
                names,
            )


def words(text):
    return set(re.findall("[a-zA-Z][a-zA-Z0-9]+", text.lower()))


class Index:
    def __init__(self, root, encoder):
        self.encoder = encoder
        rows = list(symbols(root))
        self.spans = [s for s, _ in rows]
        self.costs = [encoder.count(s.path + "\n" + s.code) for s in self.spans]
        self.keys = [words(s.name + " " + s.path + " " + s.code) for s in self.spans]
        self.vectors = None
        names = {}
        for i, s in enumerate(self.spans):
            names.setdefault(s.name, []).append(i)
        self.edges = {
            (i, names[k][0])
            for i, (_, calls) in enumerate(rows)
            for k in calls
            if len(names.get(k, [])) == 1 and names[k][0] != i
        }

    def select(self, signal, budget, symbol=None, hybrid=True):
        terms = words(signal)
        frames = re.findall(
            r'([\w./-]+\.py)(?::|", line )(\d+)', signal.replace("\\", "/")
        )
        if hybrid and self.spans:
            if self.vectors is None:
                self.vectors = self.encoder.encode(
                    [
                        s.path + " " + s.name.replace("_", " ") + " " + s.code[:750]
                        for s in self.spans
                    ]
                )
            sims = self.vectors @ self.encoder.encode([signal[:1000]])[0]
        else:
            sims = [0] * len(self.spans)

        def score(i):
            s = self.spans[i]
            stack = any(
                (path == s.path or path.endswith("/" + s.path))
                and s.start < int(line) <= s.stop
                for path, line in frames
            )
            return (
                100 * (symbol == s.name)
                + 40 * (stack and hybrid)
                + 8 * (s.name in signal)
                + len(self.keys[i] & terms) / max(len(self.keys[i]), 1) ** 0.5
                + 8 * float(sims[i])
            )

        ordered = sorted(range(len(self.spans)), key=score, reverse=True)
        if hybrid:
            roots = ordered[:2]
            near = [
                j if i in roots else i
                for i, j in sorted(self.edges)
                if i in roots or j in roots
            ]
            ordered = list(dict.fromkeys(roots + near + ordered))
        chosen = {}
        used = 0
        for i in ordered:
            if used + self.costs[i] <= budget:
                chosen[i] = len(chosen)
                used += self.costs[i]
            if len(chosen) == 5:
                break
        return {
            "locations": [asdict(self.spans[i]) for i in chosen],
            "links": [
                [chosen[a], chosen[b]]
                for a, b in sorted(self.edges)
                if a in chosen and b in chosen
            ],
            "context_report": {
                "mode": "hybrid" if hybrid else "lexical",
                "symbols": len(self.spans),
                "budget": budget,
                "tokens": used,
                "edges": len(self.edges),
                "frames": len(frames),
            },
        }


if __name__ == "__main__":
    import argparse
    import urllib.request

    p = argparse.ArgumentParser()
    p.add_argument("folder", type=Path)
    path = p.parse_args().folder
    path.mkdir(parents=True, exist_ok=True)
    for k in FILES:
        with urllib.request.urlopen(BASE + k, timeout=180) as response:
            (path / Path(k).name).write_bytes(verify(k, response.read()))
