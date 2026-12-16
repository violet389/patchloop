from cart import amount


def test_total():
    assert amount(2, 5) == 10


def test_empty():
    assert amount(0, 5) == 0
