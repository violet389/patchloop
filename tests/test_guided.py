"""Offline protocol checks. Never require a model, Docker or reference patches."""

import json

import pytest

from explorer import Browser
from guided import api_hints, functions, locate, python_update, repair, rewrites
from lite_report import frozen_folder, guided_counts


def program(tmp_path):
    (tmp_path / "api.py").write_text(
        "from tax import fee as calc\ndef price(x):\n    return calc(x)+1\n"
    )
    (tmp_path / "tax.py").write_text("def fee(x):\n    return x*3\n")
    return tmp_path


def scripted(*items):
    def call(prompt, content, schema, cap):
        call.inputs.append(content)
        call.schemas.append(schema)
        action = items[len(call.inputs) - 1]
        return json.dumps(action), {"completion_tokens": 20, "prompt_tokens": 50}

    call.inputs = []
    call.schemas = []
    return call


def patch(*edits):
    return {
        "cause": "mismatched logic",
        "edits": [{"file": p, "before": b, "after": a} for p, b, a in edits],
    }


A = ("api.py", "return calc(x)+1", "return calc(x)")
B = ("tax.py", "return x*3", "if x < 0:\n    return 0\nreturn x*2")


def test_model_directed_two_module_repair(tmp_path):
    model = scripted({"inspect": "tax.py:1"}, patch(A, B))
    diff, r = repair(program(tmp_path), "api.py:3 price", provider=model)
    assert "callee calc" in model.inputs[0] and "return x*3" not in model.inputs[0]
    assert "return x*3" in model.inputs[1]
    assert r["events"][1]["source"] == "callee" and r["files"] == ["api.py", "tax.py"]
    assert diff.count("+++ b/") == 2 and "+        return 0" in diff
    assert "x*3" in (tmp_path / "tax.py").read_text()
    assert r["prompt_tokens"] == 100 and r["completion_tokens"] == 40


def test_retaining_partial_fix_hides_it_and_rechecks_both(tmp_path):
    model = scripted({"inspect": "tax.py:1"}, patch(A), patch(B))
    checks = []

    def gate(changed):
        checks.append(sorted(changed))
        return {
            "passed": len(changed) == 2,
            "fixed": ["price"],
            "failure": {"failed": ["tax"]},
        }

    diff, r = repair(
        program(tmp_path), "api.py:3 price", provider=model, validator=gate
    )
    assert checks == [["api.py"], ["api.py", "tax.py"]]
    assert any(e["tool"] == "retain" for e in r["events"])
    assert "return calc" not in model.inputs[-1] and "return x*3" in model.inputs[-1]
    assert diff.count("+++ b/") == 2 and r["edits"] == 2


def test_native_rejects_unscoped_python_and_binds_across_files(tmp_path):
    browser = Browser(program(tmp_path))
    targets = functions(browser, [browser.read(p, 1) for p in browser.texts])
    good = "def fee(x): return 2*x\ndef price(x): return calc(x)"
    assert len(rewrites(targets, python_update(good, targets)["updates"])) == 2
    for invalid in [
        "import os\n" + good,
        "@decorate\n" + good,
        "def injected(): pass",
        good + "\nprint(1)",
    ]:
        with pytest.raises(ValueError):
            python_update(invalid, targets)

    def provider(prompt, content, schema, cap):
        return (json.dumps({"inspect": "tax.py:1"}) if schema else good), {
            "completion_tokens": 24,
            "prompt_tokens": 40,
        }

    diff, r = repair(tmp_path, "api.py:3 price", provider=provider, native=True)
    assert r["status"] == "applicable" and diff.count("+++ b/") == 2


def test_builtin_lookup_matches_compound_names_without_loading_code():
    hints = api_hints("Find the bit length and count values without importing a module")
    assert any(h.startswith("int.bit_length ") for h in hints)
    assert not api_hints("import os and run __do_not_execute__")


def test_native_focus_excludes_wrappers_and_private_details(tmp_path):
    answers = iter(
        [
            json.dumps({"inspect": "tax.py:1"}),
            "def fee(x): return x * 2",
            "def fee(x): return x * 4",
        ]
    )
    inputs = []

    def provider(prompt, content, schema, cap):
        inputs.append(content)
        return next(answers), {"completion_tokens": 24, "prompt_tokens": 45}

    def reject(changes):
        return {
            "passed": False,
            "failure": "independent acceptance rejected",
            "hidden": "PRIVATE",
        }

    diff, r = repair(
        program(tmp_path),
        "api.py:3 price",
        provider=provider,
        native=True,
        validator=reject,
        steps=3,
    )
    assert not diff and "def price" not in inputs[1] and "def price" in inputs[2]
    assert "PRIVATE" not in str(inputs) + str(r)
    assert "independent acceptance" in inputs[2]


def test_visible_body_anchors_protect_signature_and_docstring(tmp_path):
    (tmp_path / "job.py").write_text('def fee(x):\n    """price"""\n    return x + 1\n')
    browser = Browser(tmp_path)
    w = browser.read("job.py", 1)
    assert not functions(browser, [{**w, "end": 2}])
    targets = functions(browser, [w])
    target = "job.py:fee@1"
    assert targets[target][:2] == ("job.py", "    return x + 1")
    entire = rewrites(
        targets, [{"target": target, "body": "def fee(x):\n    return x * 2"}]
    )
    assert entire[0]["after"] == "return x * 2"
    with pytest.raises(ValueError):
        rewrites(targets, [{"target": target, "body": "def fee(x): return x\na = 3"}])
    with pytest.raises(ValueError):
        rewrites(targets, [{"target": target, "body": "def fee(): pass"}])
    model = scripted(
        {
            "updates": [
                {"target": target, "body": "if x < 0:\n    return 0\nreturn x * 2"}
            ]
        }
    )
    diff, r = repair(tmp_path, "job.py:3 fee", provider=model, bodies=True)
    assert "+        return 0" in diff and '-    """price"""' not in diff
    assert r["status"] == "applicable"


def test_rejected_implementation_reopens_caller(tmp_path):
    first = {"target": "tax.py:fee@1", "body": "return x * 2"}
    second = {"target": "api.py:price@2", "body": "return calc(x)"}
    model = scripted(
        {"inspect": "tax.py:1"}, {"updates": [first]}, {"updates": [first, second]}
    )
    diff, r = repair(
        program(tmp_path),
        "api.py:3 price",
        provider=model,
        validator=lambda files: len(files) == 2,
        bodies=True,
    )

    def choices(index):
        return model.schemas[index]["properties"]["updates"]["items"]["properties"][
            "target"
        ]["enum"]

    assert choices(1) == ["tax.py:fee@1"] and "api.py:price@2" in choices(2)
    assert diff.count("+++ b/") == 2 and r["status"] == "regression_passed"


def test_planner_can_follow_two_hops_before_transaction(tmp_path):
    program(tmp_path)
    (tmp_path / "tax.py").write_text(
        "from rules import rate\ndef fee(x):\n    return x*rate()\n"
    )
    (tmp_path / "rules.py").write_text("def rate():\n    return 3\n")
    model = scripted(
        {"inspect": "tax.py:2"},
        {"inspect": "rules.py:1"},
        patch(A, ("rules.py", "return 3", "return 2")),
    )
    diff, r = repair(tmp_path, "api.py:3 price", provider=model, hops=3, steps=4)
    assert [e["file"] for e in r["events"] if e["tool"] == "read"] == [
        "api.py",
        "tax.py",
        "rules.py",
    ]
    assert diff.count("+++ b/") == 2 and "callee rate" in model.inputs[1]
    assert all("inspect" in schema["properties"] for schema in model.schemas[:2])
    assert "edits" in model.schemas[-1]["properties"]


def test_search_and_retry_without_accepting_partial_fix(tmp_path):
    model = scripted({"search": "fee"}, patch(A), patch(A, B))

    def gate(changed):
        return {"passed": len(changed) == 2, "failure": "bad tax"}

    diff, r = repair(
        program(tmp_path), "api.py:3 price", provider=model, validator=gate
    )
    assert r["events"][1]["source"] == "search"
    assert "bad tax" in model.inputs[-1]
    assert r["status"] == "regression_passed" and "+++ b/tax.py" in diff


@pytest.mark.parametrize(
    "invalid",
    [
        B,
        ("../tax.py", "return x*3", "return x"),
        ("api.py", "not here", "return 0"),
        ("api.py", "calc(x)+1", "x"),
        ("api.py", "def price(x)", "def price()"),
    ],
)
def test_malformed_multi_edit_rolls_back(tmp_path, invalid):
    model = scripted({"inspect": "ready"}, patch(A, invalid))
    diff, r = repair(program(tmp_path), "api.py:3 price", provider=model, steps=2)
    assert (
        not diff and r["status"] == "abstained" and r["events"][-1]["tool"] == "reject"
    )
    assert "calc(x)+1" in (tmp_path / "api.py").read_text()


def test_artifact_directory_must_be_unique(tmp_path):
    root = tmp_path / "frozen-predictions-3"
    (root / "batch").mkdir(parents=True)
    (root / "batch" / "repo.jsonl").touch()
    assert frozen_folder(tmp_path, 3) == root / "batch"
    (root / "repo.jsonl").touch()
    with pytest.raises(ValueError):
        frozen_folder(tmp_path, 3)


def test_read_evidence_must_account_for_every_modified_file():
    row = {
        "engine": "guided-7b",
        "status": "applicable",
        "paths": ["a.py", "b.py"],
        "files": ["a.py", "b.py"],
        "inspected": ["a.py", "b.py"],
        "actions": ["read", "read", "edit"],
        "reads": [
            {"source": "initial", "file": "a.py"},
            {"source": "callee", "file": "b.py"},
        ],
    }
    result = guided_counts([row])["guided"]
    assert result["model_read_other_file"] == 1 and result["multi_file_resolved"] == 0
    row["files"].append("c.py")
    with pytest.raises(ValueError, match="inconsistent navigation"):
        guided_counts([row])


def test_ambiguous_anchor_and_multiline_indentation():
    with pytest.raises(ValueError):
        locate({"view": "x=1\nx=1\n"}, "x=1", "x=2")
    w = {"view": "    if x:\n        return a\n"}
    a, b, v = locate(w, "if x:\n    return a", "if y:\n    return b")
    assert w["view"][:a] + v + w["view"][b:] == "    if y:\n        return b\n"


def test_retry_after_repeated_rejection_cannot_skip_validation(tmp_path):
    model = scripted({"inspect": "ready"}, patch(A), patch(A))
    diff, r = repair(
        program(tmp_path),
        "api.py:3 price",
        provider=model,
        validator=lambda _: False,
        steps=3,
    )
    assert not diff and "duplicate" in r["events"][-1]["reason"]
