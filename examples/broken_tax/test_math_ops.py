from math_ops import total_with_tax


def test_total_with_tax():
    assert total_with_tax(100.0, 0.10) == 110.0


def test_zero_tax():
    assert total_with_tax(30.0, 0.0) == 30.0
