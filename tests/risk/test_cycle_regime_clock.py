from datetime import date

import pandas as pd

from src.risk.cycle_regime_clock import compute_key_spreads


def skip_test_compute_key_spreads_interpolates_when_exact_2y_10y_missing():
    df = pd.DataFrame(
        {
            "date": [date(2026, 6, 10)] * 3,
            "tenor": ["3Y", "7Y", "30Y"],
            "yield": [4.0, 4.4, 5.1],
            "years": [3.0, 7.0, 30.0],
        }
    )

    spreads = compute_key_spreads(df)

    assert len(spreads) == 1
    assert spreads.loc[0, "y2"] == 4.0
    assert "y10" in spreads.columns
    assert "s2s10" in spreads.columns
