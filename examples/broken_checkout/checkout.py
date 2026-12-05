from pricing import discount_rate


def total(subtotal: float, shipping: float) -> float:
    """Calculate the discounted merchandise subtotal plus shipping."""
    if shipping < 0:
        raise ValueError('Shipping must be nonnegative')
    return subtotal + subtotal * discount_rate(subtotal) + shipping
