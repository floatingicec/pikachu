import pandas as pd


def test_macro_score_normalization_maps_descriptive_factor_columns():
    from src.dash_app.tabs.macro_scoring_tab import standardize_df_scores

    source = pd.DataFrame(
        [{
            "country_code": "US",
            "bop_score": 45.0,
            "inflation_score": 50.0,
            "growth_score": 55.0,
            "financial_score": 60.0,
            "monetary_score": 65.0,
            "fiscal_score": 70.0,
            "tot_score": 75.0,
            "capital_flows_score": 80.0,
            "political_score": 85.0,
        }]
    )

    normalized = standardize_df_scores(source)

    assert {"Country", "CA", "CPI", "GROWTH", "FCI", "MON", "GFS", "TOT", "KA", "WGI"}.issubset(normalized.columns)
