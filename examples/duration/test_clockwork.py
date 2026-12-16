from clockwork import complete_intervals


def test_partial():
    assert complete_intervals(65, 30) == 2


def test_exact():
    assert complete_intervals(90, 30) == 3


def test_empty():
    assert complete_intervals(0, 30) == 0
