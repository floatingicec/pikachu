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
class TestStyledMetricRow:
    @patch("streamlit.metric")
    @patch("streamlit.columns")
    def test_creates_one_metric_per_tuple(self, mock_columns, mock_metric):
        from src.dashboard.fxvol_helpers import styled_metric_row
        mock_columns.return_value = [MagicMock() for _ in range(4)]
        metrics = [
            ("Label 1", "100", "+5%", [1, 2, 3, 4]),
            ("Label 2", "200", None, None),
            ("Label 3", "300", None, None),
            ("Label 4", "400", None, None),
        ]
        styled_metric_row(metrics, columns=4)
        assert mock_metric.call_count == 4

    @patch("streamlit.metric")
    @patch("streamlit.columns")
    def test_sparkline_passed_as_chart_data(self, mock_columns, mock_metric):
        from src.dashboard.fxvol_helpers import styled_metric_row
        mock_columns.return_value = [MagicMock()]
        series = [10, 12, 15, 18]
        styled_metric_row([("Label", "100", None, series)], columns=1)
        # First positional arg is the column context, second is the label, third is value
        call_kwargs = mock_metric.call_args.kwargs
        assert call_kwargs.get("chart_data") == series
        assert call_kwargs.get("chart_type") == "line"

    @patch("streamlit.metric")
    @patch("streamlit.columns")
    def test_no_sparkline_when_series_none(self, mock_columns, mock_metric):
        from src.dashboard.fxvol_helpers import styled_metric_row
        mock_columns.return_value = [MagicMock()]
        styled_metric_row([("Label", "100", None, None)], columns=1)
        call_kwargs = mock_metric.call_args.kwargs
        assert call_kwargs.get("chart_data") is None

class TestRenderPanel:
    @patch("streamlit.exception")
    @patch("streamlit.error")
    @patch("streamlit.status")
    def test_calls_render_fn_on_success(self, mock_status, mock_error, mock_exception):
        from src.dashboard.fxvol_helpers import render_panel
        import pandas as pd

        ctx = MagicMock()
        ctx.__enter__ = MagicMock(return_value=ctx)
        ctx.__exit__ = MagicMock(return_value=False)
        mock_status.return_value = ctx

        df = pd.DataFrame({"x": [1, 2]})
        render_fn = MagicMock()

        def compute():
            return df, None

        render_panel("Test", compute, render_fn)
        render_fn.assert_called_once_with(df)

    @patch("streamlit.exception")
    @patch("streamlit.error")
    @patch("streamlit.warning")
    @patch("streamlit.status")
    def test_shows_warning_on_empty_result(
        self, mock_status, mock_warning, mock_error, mock_exception
    ):
        from src.dashboard.fxvol_helpers import render_panel
        ctx = MagicMock()
        ctx.__enter__ = MagicMock(return_value=ctx)
        ctx.__exit__ = MagicMock(return_value=False)
        mock_status.return_value = ctx

        render_fn = MagicMock()

        def compute():
            return None, "no data"

        render_panel("Test", compute, render_fn)
        mock_warning.assert_called_once_with("no data")
        render_fn.assert_not_called()

    @patch("streamlit.exception")
    @patch("streamlit.error")
    @patch("streamlit.status")
    def test_shows_exception_on_compute_error(
        self, mock_status, mock_error, mock_exception
    ):
        from src.dashboard.fxvol_helpers import render_panel
        ctx = MagicMock()
        ctx.__enter__ = MagicMock(return_value=ctx)
        ctx.__exit__ = MagicMock(return_value=False)
        mock_status.return_value = ctx

        render_fn = MagicMock()

        def compute():
            raise ValueError("boom")

        render_panel("Test", compute, render_fn)
        mock_error.assert_called_once()
        mock_exception.assert_called_once()
        render_fn.assert_not_called()
