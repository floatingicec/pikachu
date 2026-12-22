"""Unit tests for Implied SGD forward slices in Singapore Rates & SORA tab."""

from __future__ import annotations

import json
import math

import pandas as pd
import pytest

from src.pricing.rates.singapore_rates_engine import FORWARD_SLICES, SingaporeRatesEngine
from src.dash_app.tabs import singapore_rates_tab as tab


EXPECTED_SLICES = [label for _, _, label in FORWARD_SLICES]


@pytest.mark.parametrize("yield_mode", ["swaps", "implied_xccy", "bonds"])
def test_piecewise_comparison_returns_implied_sgd_across_all_slices(yield_mode: str) -> None:
    df = SingaporeRatesEngine.compute_piecewise_comparison(yield_mode=yield_mode)
    assert isinstance(df, pd.DataFrame)
    assert list(df["slice_label"]) == EXPECTED_SLICES
    assert "implied_sgd_yield_pct" in df.columns
    assert "implied_sgd_source" in df.columns

    for _, row in df.iterrows():
        imp = float(row["implied_sgd_yield_pct"])
        sora = float(row["sora_yield_pct"])
        bkt = float(row["basket_yield_pct"])
        basis = float(row["usd_sgd_xccy_basis_bps"])
        assert math.isfinite(imp) and 0.0 < imp < 15.0
        assert math.isfinite(sora) and 0.0 < sora < 15.0
        assert math.isfinite(bkt) and 0.0 < bkt < 15.0
        assert math.isfinite(basis)
        assert row["implied_sgd_source"] in {"FX Swap CIP", "SGD-OFFSHORE", "CIP Proxy"}

        if yield_mode == "swaps":
            expected_basis = round((imp - sora) * 100.0, 1)
            assert abs(basis - expected_basis) <= 0.2
        elif yield_mode == "implied_xccy":
            assert abs(sora - imp) <= 1e-3


def test_singapore_rates_tab_renders_implied_sgd_table_and_chart() -> None:
    (
        kpi_cards,
        _liq_banner,
        comp_rows,
        fig_fwd,
        fig_basis,
        _fig_comp,
        _comp_rows_2,
        _fig3,
        _fig4,
    ) = tab.update_singapore_rates_tab(None, "swaps", None, None)

    assert len(comp_rows) == len(EXPECTED_SLICES)
    for rec in comp_rows:
        assert "implied_sgd_yield_pct" in rec
        assert "implied_sgd_source" in rec
        assert rec["implied_sgd_yield_pct"] is not None
        assert math.isfinite(float(rec["implied_sgd_yield_pct"]))

    # Strict JSON safety (no NaN / Inf anywhere in rows or figures)
    json.dumps(comp_rows, allow_nan=False)
    json.dumps(fig_fwd.to_plotly_json(), allow_nan=False)
    json.dumps(fig_basis.to_plotly_json(), allow_nan=False)

    # Forward slices figure must contain SORA, Implied SGD, and Basket traces
    trace_names = [t.name for t in fig_fwd.data]
    assert "SORA Fwd Yield" in trace_names
    assert "Implied SGD Fwd" in trace_names
    assert "Basket Fwd Yield" in trace_names

    # KPI row includes 1y1y Implied SGD card and no 'nan' artifacts
    kpi_text = str(kpi_cards)
    assert "1y1y Implied SGD" in kpi_text
    assert "nan%" not in kpi_text.lower()
    assert "nan bps" not in kpi_text.lower()
