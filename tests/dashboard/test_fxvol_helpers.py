import pandas as pd
import pytest
from unittest.mock import patch, MagicMock
from src.dashboard.fxvol_helpers import format_dataframe


@pytest.fixture
def sample_df():
    return pd.DataFrame({
        "Pair":      ["EURUSD", "USDJPY", "GBPUSD"],
        "Z-score":   [0.5, 2.3, -1.8],
        "Sharpe":    [1.23, 0.87, 1.45],
        "IV_30d":    [0.062, 0.078, 0.071],
    })


class TestFormatDataframe:
    def test_returns_styler_when_specs_match(self, sample_df):
        result = format_dataframe(sample_df, {
            "Z-score": {"type": "number", "format": "%.2f"},
        })
        # Pandas Styler objects have a .to_html() method
        assert hasattr(result, "to_html")

    def test_returns_plain_df_when_no_specs_match(self, sample_df):
        result = format_dataframe(sample_df, {})  # empty specs
        assert isinstance(result, pd.DataFrame)

    def test_ignores_unknown_column_names(self, sample_df):
        result = format_dataframe(sample_df, {
            "Nonexistent": {"type": "number", "format": "%.2f"},
        })
        # Should return a Styler (since we constructed a config) but
        # the missing column doesn't crash anything
        assert hasattr(result, "to_html")

    def test_unknown_type_raises_value_error(self, sample_df):
        with pytest.raises(ValueError, match="Unknown column type"):
            format_dataframe(sample_df, {
                "Z-score": {"type": "banana", "format": "%.2f"},
            })