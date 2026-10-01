import pytest
from src.analytics.curves.tenor_utils import _tenor_to_years, _tenor_sort_key


def test_tenor_to_years_standard():
    assert _tenor_to_years("1Y") == 1.0
    assert _tenor_to_years("6M") == 0.5
    assert _tenor_to_years("3M") == 0.25
    assert _tenor_to_years("2Y") == 2.0
    assert _tenor_to_years("10Y") == 10.0


def test_tenor_to_years_short_end():
    assert _tenor_to_years("O/N") == pytest.approx(1 / 365.0)
    assert _tenor_to_years("1W") == pytest.approx(7 / 365.0)


def test_tenor_sort_key():
    tenors = ["10Y", "1M", "3M", "1Y", "2Y", "O/N"]
    sorted_tenors = sorted(tenors, key=_tenor_sort_key)
    assert sorted_tenors == ["O/N", "1M", "3M", "1Y", "2Y", "10Y"]
