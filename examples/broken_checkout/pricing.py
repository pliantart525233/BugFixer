def discount_rate(subtotal: float) -> float:
    """Return the volume discount fraction for a nonnegative subtotal."""
    if subtotal < 0:
        raise ValueError('Subtotal must be nonnegative')
    return 0.10 if subtotal > 100 else 0.0
