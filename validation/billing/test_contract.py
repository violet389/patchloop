import pytest
from billing import invoice


@pytest.mark.parametrize(
    "setup,seats,price,total",
    [(7, 0, 3, 7), (10, 3, 4, 22), (0, 5, 9, 45), (7, 1, 3, 10), (6, 3, 0, 6)],
)
def test_fee(setup, seats, price, total):
    assert invoice(setup, seats, price) == total
