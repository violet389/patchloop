import json

import pytest

from changes import Edit, Proposal, review
from contracts import Contract, locate, parse, synthesize
from feedback import assess, solve, validate
from feedback_report import check_ablation, verify_raw
from portfolio import freeze, risk, select


def checkout(root, files):
    for name, text in files.items():
        (root / name).write_text(text, encoding="utf8", newline="\n")
    return files


def test_empty_mapping_contract_across_inherited_hook(tmp_path):
    files = checkout(
        tmp_path,
        {
            "base.py": """class Base:
    def provide(self):
        raise NotImplementedError
    def consume(self):
        key, fields = self.provide()
        if fields:
            fields = dict(fields)
        return fields
""",
            "plugin.py": """from base import Base
class Plugin(Base):
    def provide(self):
        fields = {}
        return 'ok', fields
""",
        },
    )
    issue = "consume sees empty dict instead of None for fields"
    c = parse(issue)
    edits = synthesize(locate(files, issue, c), c, True)
    diff, _ = validate(tmp_path, edits, c)
    assert "if fields is not None:" in diff
    assert "return 'ok', fields or None" in diff
    assert not parse("consume sees empty dict").nullable


def test_cooperative_fix_that_neither_half_can_solve(tmp_path):
    files = checkout(
        tmp_path,
        {
            "front.py": "from core import label as _label\ndef label(data, ident):\n    return _label(data, ident)\n",
            "core.py": """def label(data, ident):
    return '<p key="{}">{}</p>'.format(ident, data)
""",
        },
    )

    def checks(changed):
        core = "if ident is None:" in changed.get("core.py", "")
        entry = "ident=None" in changed.get("front.py", "")
        return {"display": "pass" if core and entry else "mismatch", "previous": "pass"}

    diff, report = solve(
        tmp_path, files, "Make the ident argument of label optional", checks, None
    )
    assert diff.count("+++ b/") == 2
    assert set(report["selected"]["failures_if_omitted"]) == set(files)
    assert (
        check_ablation(diff, report["trials"])
        == report["selected"]["failures_if_omitted"]
    )
    with pytest.raises((ValueError, KeyError)):
        check_ablation(diff + "+unexpected\n", report["trials"])
    assert report["trials"][-1]["failing"] == []
    assert all((tmp_path / p).read_text() == src for p, src in files.items())


def test_summary_must_match_raw_harness(tmp_path):
    raw = {"resolved_ids": [], "unresolved_ids": ["case"], "submitted_ids": ["case"]}
    (tmp_path / "patchloop-repo.test.json").write_text(json.dumps(raw))
    summary = {"resolved": ["case"], "unresolved": [], "unscored": [], "run": "test"}
    (tmp_path / "official.json").write_text(json.dumps(summary))
    with pytest.raises(ValueError, match="raw harness"):
        verify_raw(tmp_path)


def test_optional_migration_is_narrow(tmp_path):
    old = "def show(x, suffix):\n    return x\n"
    checkout(tmp_path, {"a.py": old})

    def edit(sig):
        return Proposal("agent", (Edit("a.py", old, old.replace("x, suffix", sig)),))

    with pytest.raises(ValueError):
        review(tmp_path, edit("x, suffix=None"))
    for sig in (
        "x, suffix=False",
        "x=0, suffix=None",
        "y, suffix=None",
        "x, other=None",
    ):
        with pytest.raises(ValueError):
            review(tmp_path, edit(sig), optional_parameter=("show", "suffix"))
    review(tmp_path, edit("x, suffix=None"), optional_parameter=("show", "suffix"))


def test_alias_composition_preserves_fallback_and_rejects_partial(tmp_path):
    issue = (
        'Replace "addr" and "num" deprecated in favor of "host" and "port" respectively'
    )
    files = checkout(
        tmp_path,
        {
            "writer.py": "def write(o):\n    o['addr'] = 'x'\n    o['num'] = 1\n",
            "reader.py": """def read(o):
    address = o.get('addr', '')
    port = o.get('port', o.get('num', 0))
    return address, port
""",
        },
    )

    def checks(changed):
        reader = changed.get("reader.py", files["reader.py"])
        return {
            "legacy": "pass" if "'addr'" in reader else "fail",
            "new": "pass" if "'host'" in reader else "fail",
            "writer": "pass" if "writer.py" in changed else "fail",
        }

    diff, report = solve(tmp_path, files, issue, checks, None)
    assert "get('host', o.get(" in diff
    assert any(t.get("regressions") == ["legacy"] for t in report["trials"])
    c = parse(issue)
    edits = synthesize(locate(files, issue, c), c, True)
    w = next(e for e in edits if e.path == "writer.py")
    with pytest.raises(ValueError, match="incomplete"):
        validate(
            tmp_path, [Edit(w.path, w.before, w.after.replace("'port'", "'num'"))], c
        )


def test_repair_from_feedback_and_reject_padding(tmp_path):
    files = checkout(
        tmp_path,
        {
            "a.py": "def calculate(x):\n    return x\n",
            "b.py": "def calculate(y):\n    return y\n",
        },
    )
    prompts = []

    def mock(system, context, schema, limit, **kwargs):
        prompts.append(context)
        name = "x" if "Edit only a.py" in context else "y"
        add = 1 if kwargs["seed"] == 42 else 2
        return json.dumps(
            {"edits": [{"line": "2", "code": f"return {name} + {add}"}]}
        ), {}

    def check(changes):
        return {k: "pass" if "+ 2" in changes.get(k, "") else "wrong" for k in files}

    diff, report = solve(tmp_path, files, "calculate is wrong", check, mock)
    assert diff.count("+ 2") == 2 and len(prompts) == 4
    assert "failing" in prompts[-1] and report["selected"]["eligible"] == 1
    assert not solve(
        tmp_path,
        files,
        "calculate is wrong",
        lambda c: {"result": "pass" if "a.py" in c else "wrong"},
        mock,
    )[0]
    with pytest.raises(ValueError):
        assess({"ok": "pass"}, {})
    with pytest.raises(ValueError):
        validate(tmp_path, [], Contract())


def test_portfolio_ignores_verdict_files_and_checks_hash(tmp_path):
    from portfolio import digest

    sources = []
    for name, line in [("primary", "pass"), ("alternative", "return 1")]:
        folder = tmp_path / name / "frozen-predictions-0"
        diff = f"--- a/a.py\n+++ b/a.py\n@@ -1 +1 @@\n-return 0\n+{line}\n"
        row = {
            "id": "example",
            "base": "sha",
            "status": "applicable",
            "files": ["a.py"],
            "sha256": digest(diff.encode()),
        }
        freeze(
            folder,
            [row],
            [
                {
                    "instance_id": "example",
                    "model_name_or_path": "patchloop-repo",
                    "model_patch": diff,
                }
            ],
        )
        (folder / "official.json").write_bytes(b"malformed")
        sources.append((name, folder.parent))
    out = tmp_path / "out"
    assert select(sources, [("example", "sha")], 0, out)[0]["source"] == "alternative"
    assert risk("+pass") > risk("+return 1")
    (folder / "repo.jsonl").write_bytes(b"")
    with pytest.raises(ValueError, match="mismatched"):
        select(sources, [("example", "sha")], 0, out)
