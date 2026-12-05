import pytest
from checkout import total
from pricing import discount_rate


def test_exact_threshold():
    assert discount_rate(100) == 0.10


def test_discount_and_shipping():
    assert total(200, 5) == pytest.approx(185)


def test_threshold_order():
    assert total(100, 5) == pytest.approx(95)


def test_below_threshold():
    assert total(99, 5) == 104


def test_invalid_amounts():
    with pytest.raises(ValueError):
        total(-1, 0)
    with pytest.raises(ValueError):
        total(100, -1)
