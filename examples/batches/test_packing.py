from packing import full_boxes


def test_incomplete_box():
    assert full_boxes(3, 5) == 0


def test_exact_multiple():
    assert full_boxes(15, 5) == 3


def test_partial_remainder():
    assert full_boxes(17, 5) == 3


def test_empty():
    assert full_boxes(0, 5) == 0
