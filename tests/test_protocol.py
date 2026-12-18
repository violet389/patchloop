from autonomous import executable
from explorer import Browser
from protocol import action_schema, render


def test_grammar_restricts_file_and_line_ids():
    payload = {
        "files": {0: "one.py", 1: "two.py"},
        "windows": {1: "31|try:\n32|    copy()"},
        "issue": "copy",
        "observation": "read",
        "steps_left": 1,
    }
    schema = action_schema(payload)
    assert "31|try:\n32|    copy()" in render(payload)
    options = schema["oneOf"]
    assert len(options) == 2
    choices = options[0]["properties"]["edits"]["items"]["oneOf"]
    assert len(choices) == 1
    props = choices[0]["properties"]
    assert props["file"]["const"] == 1
    assert props["start"]["enum"] == props["end"]["enum"] == [31, 32]


def test_documentation_only_edits_and_long_docstrings(tmp_path):
    src = (
        'def distance():\n    """Meaning\n'
        + "    detail\n" * 25
        + '    """\n    return 1\n'
    )
    (tmp_path / "point.py").write_bytes(src.encode())
    browser = Browser(tmp_path)
    assert browser.implementation("point.py", 3) == 29
    assert executable(src) == executable(src.replace("Meaning", "Explanation"))
    assert executable(src) != executable(src.replace("return 1", "return 2"))
