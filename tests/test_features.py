import pytest

from changes import Edit, Proposal, review
from features import features


def test_required_field_guard(tmp_path):
    src = "class Tag:\n    def __init__(self, label):\n        self.label = label\n"
    (tmp_path / "tag.py").write_bytes(src.encode())
    (proposal,) = features("tag.py", src, "Raise error when tag label contains a slash")
    _, changes = review(tmp_path, proposal)
    ns = {}
    exec(changes["tag.py"], ns)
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
    exec(changes["reader.py"], ns)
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
