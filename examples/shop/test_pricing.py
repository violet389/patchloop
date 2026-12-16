from pricing import checkout, shipping


def test_below():
    assert shipping(99) == 8


def test_threshold():
    assert checkout(100) == 100


def test_above():
    assert checkout(120) == 120
