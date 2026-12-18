import pytest

from changes import Edit, Proposal, review
from features import features


def test_required_field_guard(tmp_path):
    src = "class Tag:\n    def __init__(self, label):\n        self.label = label\n"
    (tmp_path / "tag.py").write_bytes(src.encode())
    (proposal,) = features("tag.py", src, "Raise error when tag label contains a slash")
    _, changes = review(tmp_path, proposal)
    ns = {}
    exec(changes["tag.py"], ns)  # noqa: S102 - literal test fixture above only
    assert ns["Tag"]("hello").label == "hello"
    with pytest.raises(ValueError):
        ns["Tag"]("a/b")


def test_binary_reader_keeps_existing_defaults(tmp_path):
    src = (
        "def load_config(\n    path,\n    silent=False,\n):\n"
        "    with open(path) as f:\n        return f.read()\n"
    )
    (tmp_path / "reader.py").write_bytes(src.encode())
    (proposal,) = features(
        "reader.py", src, "Add file mode to load_config for binary data"
    )
    _, changes = review(tmp_path, proposal)
    ns = {}
    exec(changes["reader.py"], ns)  # noqa: S102 - literal test fixture above only
    path = tmp_path / "data"
    path.write_bytes(b"abc")
    assert ns["load_config"](path, True) == "abc"
    assert ns["load_config"](path, text=False) == b"abc"
    assert ns["load_config"](path, mode="b") == b"abc"
    with pytest.raises(ValueError):
        ns["load_config"](path, mode="w")
    with pytest.raises(ValueError):
        review(
            tmp_path,
            Proposal(
                "binary-reader", (Edit("reader.py", "silent=False", "silent=True"),)
            ),
        )

    assert path.read_bytes() == b"abc"


@pytest.mark.parametrize(
    "host,domain,heading",
    [(True, "example.org", "Host"), (False, "a", "Subdomain"), (False, "", "")],
)
def test_table_only_adds_dimension_when_present(tmp_path, host, domain, heading):
    from types import SimpleNamespace

    src = """def show():
    rules = list(current_app.url_map.iter_rules())
    rule_methods = ["GET"] * len(rules)
    headers = ("Endpoint", "Methods", "Rule")
    for rule in rules:
        click.echo(rule.rule.rstrip())
"""
    (tmp_path / "commands.py").write_bytes(src.encode())
    (proposal,) = features("commands.py", src, "List routes and domains")
    _, changes = review(tmp_path, proposal)
    record = SimpleNamespace(
        host=domain if host else "",
        subdomain="" if host else domain,
        endpoint="index",
        rule="/",
    )
    url_map = SimpleNamespace(host_matching=host, iter_rules=lambda: [record])
    lines = []
    ns = {
        "current_app": SimpleNamespace(url_map=url_map),
        "click": SimpleNamespace(echo=lines.append),
    }
    exec(changes["commands.py"], ns)  # noqa: S102 - literal test fixture above only
    ns["show"]()
    assert lines[0].split() == ["Endpoint", "Methods"] + (
        [heading] if heading else []
    ) + ["Rule"]
    assert lines[2].split() == ["index", "GET"] + ([domain] if domain else []) + ["/"]
