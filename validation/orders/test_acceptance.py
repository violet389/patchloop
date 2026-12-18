from price import line_total
from stock import enough


def test_checkout_boundary():
    assert enough(12, 12) and line_total(3, 12) == 36
    assert enough(5, 4)
    assert not enough(5, 6)
    assert line_total(9, 0) == 0
