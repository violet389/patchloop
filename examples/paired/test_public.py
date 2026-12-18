import markup
import public


def test_omitted():
    assert public.render(42) == "<span>42</span>"


def test_explicit_none():
    assert markup.render(0, None) == "<span>0</span>"


def test_existing():
    assert public.render(10, "v1") == '<span data-tag="v1">10</span>'
    assert markup.render(1, "") == '<span data-tag="">1</span>'
