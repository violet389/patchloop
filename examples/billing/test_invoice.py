from billing import invoice


def test_two_seats():
    assert invoice(5, 2, 5) == 15
