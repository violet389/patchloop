def invoice(setup, seats, unit_price):
    """Charge the setup fee once, plus a per-seat license."""
    return setup + seats + unit_price
