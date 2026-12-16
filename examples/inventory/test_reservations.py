import pytest
from ledger import Ledger


def test_sell_last_units():
    warehouse = Ledger(10)
    assert warehouse.reserve("A", 6)
    assert warehouse.reserve("B", 4)
    assert not warehouse.reserve("C", 1)


def test_oversell():
    warehouse = Ledger(10)
    assert warehouse.reserve("A", 8)
    assert not warehouse.reserve("B", 4)
    assert "B" not in warehouse.holds


@pytest.mark.parametrize("quantity", [0, -1])
def test_invalid_amount(quantity):
    assert not Ledger(10).reserve("bad", quantity)


def test_release():
    warehouse = Ledger(10)
    warehouse.reserve("A", 8)
    assert warehouse.release("A") == 8
    assert warehouse.reserve("B", 9)


def test_replay():
    warehouse = Ledger(10)
    assert warehouse.reserve("A", 7)
    assert warehouse.reserve("A", 7)
    with pytest.raises(ValueError):
        warehouse.reserve("A", 2)
    assert warehouse.holds == {"A": 7}
