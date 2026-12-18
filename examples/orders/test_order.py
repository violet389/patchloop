from price import line_total
from stock import enough


def test_total():
    assert line_total(7, 3) == 21


def test_last_unit():
    assert enough(2, 2)


def test_not_enough():
    assert not enough(1, 2)
