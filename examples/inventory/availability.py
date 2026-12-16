def can_reserve(on_hand, reserved, quantity):
    """Only positive quantities up to the remaining stock can be reserved."""
    available = on_hand - reserved
    return 0 < quantity < available
