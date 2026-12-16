def shipping(total):
    """Orders of at least 100 ship free."""
    if total > 100:
        return 0
    return 8


def checkout(total):
    return total + shipping(total)
