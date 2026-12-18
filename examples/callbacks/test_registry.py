from registry import Registry


def test_single():
    registry = Registry()
    registry.register(abs)
    assert registry.hooks == [abs]


def test_batch():
    registry = Registry()
    registry.register([abs, None, str])
    assert registry.hooks == [abs, str]
