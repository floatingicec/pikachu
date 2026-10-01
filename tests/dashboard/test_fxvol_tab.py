import pandas as pd
import math

from src.dash_app.tabs.fxvol_tab import (
    _build_fx_rv_pack,
    _build_vol_cross_section_dataframe,
    _count_abs_zscore_above,
    _filter_fx_pairs_by_group,
    _fxvol_tab_labels,
    _select_fx_cross_section_pairs,
    _select_extreme_zscore_row,
    _summarize_vol_carry_history,
    garman_kohlhagen_price,
)


def test_select_extreme_zscore_row_returns_none_when_all_scores_missing():
    df = pd.DataFrame(
        {
            "Pair": ["USDCNH", "USDJPY"],
            "252d Z-score": [None, None],
        }
    )

    assert _select_extreme_zscore_row(df, "252d Z-score") is None


def test_select_extreme_zscore_row_uses_largest_absolute_score():
    df = pd.DataFrame(
        {
            "Pair": ["USDCNH", "USDJPY"],
            "252d Z-score": [1.2, -2.4],
        }
    )

    row = _select_extreme_zscore_row(df, "252d Z-score")

    assert row is not None
    assert row["Pair"] == "USDJPY"


def test_fxvol_tabs_keep_curve_structure_as_standalone_workflow_tab():
    labels = _fxvol_tab_labels()

    assert labels[0:4] == ["Vol Monitor", "RV Monitors", "Curve Structure", "Vol-Carry"]
    assert labels.index("Vol Cone") > labels.index("Macro Carry Model")


def test_count_abs_zscore_above_ignores_missing_scores():
    values = pd.Series([None, 2.1, -2.2, 1.5])

    assert _count_abs_zscore_above(values, 2.0) == 2


def test_filter_fx_pairs_by_group_supports_g10_em_and_asia_fx():
    pairs = ["EURUSD", "USDJPY", "USDCNH", "USDMXN", "USDSGD", "USDZAR"]

    assert _filter_fx_pairs_by_group(pairs, "All") == pairs
    assert _filter_fx_pairs_by_group(pairs, "G10") == ["EURUSD", "USDJPY"]
    assert _filter_fx_pairs_by_group(pairs, "EM") == ["USDCNH", "USDMXN", "USDSGD", "USDZAR"]
    assert _filter_fx_pairs_by_group(pairs, "Asia FX") == ["USDJPY", "USDCNH", "USDSGD"]


def test_select_fx_cross_section_pairs_uses_full_universe_for_group_radios():
    selected_pairs = ["EURUSD", "GBPUSD"]
    all_pairs = ["EURUSD", "GBPUSD", "USDCNH", "USDSGD"]

    assert _select_fx_cross_section_pairs(selected_pairs, all_pairs, "All") == selected_pairs
    assert _select_fx_cross_section_pairs(selected_pairs, all_pairs, "Asia FX") == ["USDCNH", "USDSGD"]


def test_build_vol_cross_section_dataframe_computes_scatter_metrics():
    idx = pd.date_range("2024-01-01", periods=4)
    imp = pd.DataFrame(
        {
            "EURUSD": [8.0, 9.0, 10.0, 11.0],
            "USDCNH": [6.0, 6.0, 6.0, 6.0],
        },
        index=idx,
    )
    hist = pd.DataFrame(
        {
            "EURUSD": [7.0, 8.0, 12.0, 13.2],
            "USDCNH": [5.0, 7.0, 5.0, 7.0],
        },
        index=idx,
    )

    result = _build_vol_cross_section_dataframe(imp, hist, ["EURUSD", "USDCNH"])

    eur = result[result["Pair"] == "EURUSD"].iloc[0]
    assert eur["Latest Implied Vol"] == 11.0
    assert eur["Latest Realized Vol"] == 13.2
    assert eur["Realized/Implied Ratio"] == 1.2
    assert eur["Performing Percent"] == 50.0
    assert eur["Implied Vol Z-Score"] > 1.0


def test_summarize_vol_carry_history_uses_latest_row_per_pair():
    df = pd.DataFrame(
        {
            "pair": ["EURUSD", "EURUSD", "USDJPY"],
            "carry_zscore": [0.1, 0.4, -0.2],
            "realized_vol": [0.05, 0.06, 0.07],
            "vol_carry_corr": [0.1, 0.35, -0.4],
        },
        index=pd.to_datetime(["2024-01-01", "2024-01-02", "2024-01-02"]),
    )

    summary = _summarize_vol_carry_history(df)

    assert list(summary["pair"]) == ["EURUSD", "USDJPY"]
    assert summary.loc[summary["pair"] == "EURUSD", "vol_carry_corr_signal"].iloc[0] == "Positive"
    assert summary.loc[summary["pair"] == "USDJPY", "vol_carry_corr_signal"].iloc[0] == "Negative"


class _FakeFxRvEngine:
    def __init__(self):
        self.calls = []

    def compute_forward_vol_grid(self, pair, start_months, tenor_months, lookback):
        self.calls.append(("grid", pair, tuple(start_months), tuple(tenor_months), lookback))
        return pd.DataFrame({"1M": [1.0]}, index=["Spot"])

    def compute_fva_history(self, pair, start_months, tenor_months, comparison_months, lookback):
        self.calls.append(("fva", pair, start_months, tenor_months, comparison_months, lookback))
        return {"history": pd.DataFrame({"date": ["2024-01-01"], "6m3m FVA": [1.0]}), "current_percentile": 42.0}

    def compute_term_structure_cross_section(self, pairs, lookback_years):
        self.calls.append(("term", tuple(pairs), lookback_years))
        return pd.DataFrame({"Pair": list(pairs)})

    def compute_smile_percentile_heatmap(self, pairs, tenor, lookback_years):
        self.calls.append(("smile", tuple(pairs), tenor, lookback_years))
        return pd.DataFrame({"Pair": list(pairs), "DN": [50.0 for _ in pairs]})

    def compute_butterfly_percentiles(self, pairs, lookback_years):
        self.calls.append(("butterfly", tuple(pairs), lookback_years))
        return pd.DataFrame({"Pair": list(pairs)})

    def compute_skew_dislocation_summary(self, pairs, tenor, lookback_years):
        self.calls.append(("skew", tuple(pairs), tenor, lookback_years))
        return pd.DataFrame({"Pair": list(pairs), "10P/DN Ratio": [1.1 for _ in pairs]})

    def compute_vol_swap_payoff_profile(self, strike_vol, realized_min, realized_max, leverage, knockout_vol):
        self.calls.append(("payoff", strike_vol, realized_min, realized_max, leverage, knockout_vol))
        return pd.DataFrame({"Realized Vol": [strike_vol], "Vol Payoff": [0.0]})


def test_build_fx_rv_pack_runs_all_monitors_in_one_call():
    engine = _FakeFxRvEngine()

    result = _build_fx_rv_pack(
        engine,
        pairs=["USDCNH", "EURUSD"],
        selected_pair="USDCNH",
        lookback=252,
        lookback_years=5,
        grid_starts=[0, 1],
        grid_tenors=[1, 3],
        fva_start=6,
        fva_window=3,
        fva_compare=3,
        smile_tenor="1Y",
        skew_tenor="1Y",
        payoff_strike=7.1,
        payoff_ko=11.0,
        payoff_leverage=1.0,
    )

    assert set(result) == {"grid", "fva", "term", "smile", "butterfly", "skew", "payoff"}
    assert [call[0] for call in engine.calls] == ["grid", "fva", "term", "smile", "butterfly", "skew", "payoff"]


def test_garman_kohlhagen_expiry_payoffs():
    # T = 0 (at expiry payoff check)
    assert garman_kohlhagen_price(105.0, 100.0, 0.1, 0.05, 0.02, 0.0, 'call') == 5.0
    assert garman_kohlhagen_price(95.0, 100.0, 0.1, 0.05, 0.02, 0.0, 'put') == 5.0
    assert garman_kohlhagen_price(105.0, 100.0, 0.1, 0.05, 0.02, 0.0, 'digital_call') == 100.0
    assert garman_kohlhagen_price(95.0, 100.0, 0.1, 0.05, 0.02, 0.0, 'digital_put') == 100.0


def test_garman_kohlhagen_premium_valuation():
    # T > 0 active option premium check
    call_prem = garman_kohlhagen_price(1.0, 1.0, 0.10, 0.05, 0.03, 1.0, 'call')
    put_prem = garman_kohlhagen_price(1.0, 1.0, 0.10, 0.05, 0.03, 1.0, 'put')
    dig_call_prem = garman_kohlhagen_price(1.0, 1.0, 0.10, 0.05, 0.03, 1.0, 'digital_call')
    dig_put_prem = garman_kohlhagen_price(1.0, 1.0, 0.10, 0.05, 0.03, 1.0, 'digital_put')

    assert call_prem > 0.0
    assert put_prem > 0.0
    assert 0.0 < dig_call_prem < 100.0
    assert 0.0 < dig_put_prem < 100.0
    
    # Put-Call parity check (expressed in spot terms)
    # Call - Put = Spot * exp(-r_f * t) - Strike * exp(-r_d * t)
    expected_diff = 1.0 * math.exp(-0.03) - 1.0 * math.exp(-0.05)
    assert abs((call_prem - put_prem) - expected_diff) < 1e-7

