def total_with_tax(price: float, tax_rate: float) -> float:
    """Calculate the price after applying a tax rate such as 0.10."""
    return price - price * tax_rate  # Intentional bug
