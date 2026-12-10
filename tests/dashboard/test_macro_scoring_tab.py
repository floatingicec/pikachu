from datetime import datetime, timezone
from unittest.mock import MagicMock

import pandas as pd

from src.dash_app.tabs import macro_scoring_tab as mod
from src.data.access import DataResult, DataStatus


def test_macro_scoring_tab_fails_closed_when_dao_unavailable(monkeypatch):
    """Verify macro scoring tab fails closed with DataStatus.UNAVAILABLE on DAO error."""
    mock_dao = MagicMock()
    mock_dao.datasets.load.side_effect = RuntimeError("DAO unavailable")
    monkeypatch.setattr(mod, "dao", mock_dao)

    alert, data_dict = mod.fetch_macro_scores(n_clicks=1)

    assert data_dict is None
    assert "DataStatus.UNAVAILABLE" in str(alert)
    assert "DAO unavailable" in str(alert)


def test_macro_scoring_tab_standardization_with_valid_dao(monkeypatch):
    """Verify fetch_macro_scores standardizes descriptive score columns in [0, 100]."""
    sample = pd.DataFrame(
        [
            {
                "country_code": "US",
                "report_date": "2026-12-07",
                "composite_score": 62.5,
                "overall_sentiment": "bullish",
                "bop_score": 40.0,
                "inflation_score": 50.0,
                "growth_score": 70.0,
                "financial_score": 65.0,
                "monetary_score": 55.0,
                "fiscal_score": 45.0,
                "tot_score": 52.0,
                "capital_flows_score": 68.0,
                "political_score": 60.0,
            },
            {
                "country_code": "SG",
                "report_date": "2026-12-07",
                "composite_score": 78.0,
                "overall_sentiment": "bullish",
                "bop_score": 90.0,
                "inflation_score": 50.0,
                "growth_score": 66.0,
                "financial_score": 74.0,
                "monetary_score": 60.0,
                "fiscal_score": 82.0,
                "tot_score": 64.0,
                "capital_flows_score": 80.0,
                "political_score": 84.0,
            },
        ]
    )
    mock_dao = MagicMock()
    mock_dao.datasets.load.return_value = DataResult(
        data=sample,
        status=DataStatus.VALID,
        source="test",
        retrieved_at=datetime.now(timezone.utc),
    )
    monkeypatch.setattr(mod, "dao", mock_dao)

    alert, data_dict = mod.fetch_macro_scores(n_clicks=1)

    assert "loaded successfully" in str(alert).lower()
    assert data_dict is not None and len(data_dict) == 2
    df = pd.DataFrame(data_dict)
    assert {"Country", "Composite Score", "GROWTH", "CPI", "CA", "WGI"}.issubset(df.columns)
    scores = df["Composite Score"].to_numpy(dtype=float)
    assert (scores >= 0.0).all() and (scores <= 100.0).all()
