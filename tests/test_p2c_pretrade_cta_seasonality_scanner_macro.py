"""P2-C regression and remediation verification tests."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import dash
import dash_bootstrap_components as dbc
import numpy as np
import pandas as pd
import plotly.graph_objects as go
import pytest

from src.data.access.types import DataResult, DataStatus


def _res(data, status=DataStatus.VALID) -> DataResult:
    return DataResult(
        data=data,
        status=status,
        source="test_p2c",
        retrieved_at=datetime.now(timezone.utc),
    )


# ---------------------------------------------------------------------------
# 1. P2-B Polishes: India NDF paise->outright, dark curve, CFETS contrast
# ---------------------------------------------------------------------------


def test_india_ndf_paise_normalization_and_dark_curve():
    from src.pricing.rates.interbank_liquidity_engine import InterbankLiquidityEngine
    from src.dash_app.tabs import india_rates_tab

    # Live DB / engine check if DB reachable (skip gracefully in isolated unit runs)
    summary = InterbankLiquidityEngine.get_india_liquidity_summary()
    if summary and summary.get("ndf_curve"):
        for pt in summary["ndf_curve"]:
            spot = float(pt.get("spot") or 0.0)
            out = float(pt.get("ndf_outright") or 0.0)
            ann = abs(float(pt.get("ann_prem_pct") or 0.0))
            if spot > 50.0:
                assert spot * 0.85 <= out <= spot * 1.15, f"NDF outright out of range: {pt}"
                assert ann < 25.0, f"Implied annualized funding % unrealistic: {pt}"

    # Figure uses plotly_dark template
    fig = india_rates_tab._build_curve_figure(
        [
            {"tenor": "1M", "rate_pct": 6.45},
            {"tenor": "12M", "rate_pct": 6.60},
        ]
    )
    assert isinstance(fig, go.Figure)
    assert fig.layout.template is not None
    assert 'template="plotly_dark"' in __import__("inspect").getsource(india_rates_tab._build_curve_figure)


def test_cfets_left_card_uses_light_text_contrast():
    import inspect
    from src.dash_app.tabs import cfets_tab

    src = inspect.getsource(cfets_tab)
    assert "#f8fafc" in src and "#cbd5e1" in src


# ---------------------------------------------------------------------------
# 2. /cta: Yield proxy, vol floor, position caps, multi-speed, zero mock
# ---------------------------------------------------------------------------


def test_cta_signals_yield_proxy_vol_floor_and_no_sine_fallback(monkeypatch):
    from src.risk import cta_momentum_engine as cta

    assert "USGG10YR Index" in cta.CTA_UNIVERSE["Rates"]
    assert "USGG2YR Index" in cta.CTA_UNIVERSE["Rates"]
    assert "US10Y Curncy" not in cta.CTA_UNIVERSE["Rates"]

    # Flat/low-vol peg to trigger 4% vol floor and [-3, 3] cap
    dates = pd.bdate_range("2025-01-01", periods=320)
    peg = 7.15 + np.sin(np.linspace(0, 6, 320)) * 0.002  # tiny vol (~0.5% ann)
    df_peg = pd.DataFrame({"trade_date": dates, "symbol": "USDCNH Curncy", "close_price": peg})
    sig_peg = cta.calculate_cta_signals(df_peg, target_vol=0.15, is_yield=False)
    assert not sig_peg.empty
    assert (sig_peg["realized_vol"].dropna() < 0.01).all()
    assert (sig_peg["position"].dropna().abs() <= 3.0).all()
    # Check 4% vol floor caps implied leverage at <= target_vol / 0.04 * |signal|
    tail_pos = sig_peg.dropna(subset=["position", "signal"]).iloc[-20:]
    assert (tail_pos["position"].abs() <= tail_pos["signal"].abs() * (0.15 / 0.04) + 1e-6).all()

    # Rising yield should push duration-adjusted bond signal negative
    y_up = np.linspace(3.5, 5.2, 320)
    df_y = pd.DataFrame({"trade_date": dates, "symbol": "USGG10YR Index", "close_price": y_up})
    sig_y = cta.calculate_cta_signals(df_y, target_vol=0.15, is_yield=True)
    assert not sig_y.empty
    assert sig_y.iloc[-1]["signal"] < 0
    assert {"fast_sig", "med_sig", "slow_sig"}.issubset(sig_y.columns)

    # Zero-mock: unavailable DAO returns empty prices (no sine fallback)
    class _EmptyMarket:
        def history(self, **kwargs):
            return _res(pd.DataFrame(), DataStatus.UNAVAILABLE)

    class _EmptyDAO:
        market = _EmptyMarket()

    monkeypatch.setattr(cta, "dao", _EmptyDAO(), raising=False)
    empty_df = cta.fetch_cta_prices(["USGG10YR Index"], lookback_days=300)
    assert empty_df.empty


# ---------------------------------------------------------------------------
# 3. /seasonality: 10Y lookback, Sortino on winning windows, monthly heatmap
# ---------------------------------------------------------------------------


def test_seasonality_sortino_nonzero_and_monthly_heatmap():
    from src.strategies.seasonality_scanner import SeasonalityScanner, _compute_window_metrics

    scanner = SeasonalityScanner()
    assert scanner.lookback_years == 10

    # All-positive window returns previously gave Sortino == 0.0 due to empty negative tail;
    # target-0 semi-deviation should yield positive Sortino or finite large Sortino.
    all_pos = pd.Series([0.012, 0.025, 0.018, 0.031, 0.009, 0.022, 0.015])
    metrics_pos = _compute_window_metrics(all_pos)
    assert metrics_pos["sortino"] > 0.0

    mixed = pd.Series([0.02, 0.03, -0.005, 0.025, -0.002, 0.018])
    metrics_mix = _compute_window_metrics(mixed)
    assert metrics_mix["sortino"] > metrics_mix["sharpe"]

    # Monthly heatmap uses prefetched/historical data cleanly
    dates = pd.bdate_range("2020-01-01", periods=1000)
    hist_df = pd.DataFrame(
        {"close_price": 100.0 * np.cumprod(1.0 + np.random.default_rng(7).normal(0.0002, 0.005, 1000))},
        index=dates,
    )
    with patch.object(scanner, "get_historical_data", return_value=hist_df):
        hm = scanner.get_monthly_heatmap_data(["SPX Index"])
    assert not hm.empty
    assert hm.shape[0] <= 12


# ---------------------------------------------------------------------------
# 4. /pretrade: COT stats/disambiguation, Gamma fallback, EventPlaybook, Auto-load
# ---------------------------------------------------------------------------


def test_positioning_disambiguation_wow_and_gamma_fallback():
    from src.risk.positioning_engine import COT_TICKERS, PositioningEngine

    info = COT_TICKERS["JPY"]
    dates = pd.bdate_range("2026-09-01", periods=35)
    # Build net_contracts series: mostly around -80,000 short, then short-covering jump to -25,000
    # Repeated daily (weekly Tuesday prints held constant for 5 days, with final unchanged days)
    weekly_vals = [-85_000.0] * 10 + [-82_000.0] * 10 + [-79_000.0] * 10 + [-25_000.0] * 5
    frame = pd.concat(
        [
            pd.DataFrame({"trade_date": dates, "symbol": info["net_long"], "close_price": weekly_vals}),
            pd.DataFrame({"trade_date": dates, "symbol": info["oi"], "close_price": [400_000.0] * 35}),
            pd.DataFrame(
                {
                    "trade_date": dates,
                    "symbol": f"{info['ccy_pair']} Curncy",
                    "close_price": np.linspace(148.0, 159.0, 35),
                }
            ),
        ],
        ignore_index=True,
    )

    class _Market:
        def history(self, **kwargs):
            syms = set(kwargs.get("symbols") or ())
            sub = frame[frame["symbol"].isin(syms)]
            return _res(sub) if not sub.empty else _res(pd.DataFrame(), DataStatus.UNAVAILABLE)

    class _Datasets:
        def load(self, dataset_id, *, filters):
            return _res(None, DataStatus.UNAVAILABLE)

    class _DAO:
        market = _Market()
        datasets = _Datasets()

    engine = PositioningEngine(data_access=_DAO())
    snaps = engine.get_fx_positioning(["JPY"])
    assert len(snaps) == 1
    snap = snaps[0]
    assert snap.signal.startswith("SHORT COVERING")
    assert snap.weekly_change == pytest.approx(54_000.0)  # -25,000 minus -79,000 distinct print!
    assert snap.mean_3y < 0
    assert snap.percentile_3y > 80.0

    # Gamma fallback works cleanly even when positioning.gamma.history is unavailable
    gam = engine.get_gamma_exposure(["JPY"], lookback_days=120)
    assert len(gam) == 1
    assert gam[0].open_interest == pytest.approx(400_000.0)
    assert gam[0].spot_price == pytest.approx(159.0)


def test_event_playbook_canonical_macro_trailing3_proxy_and_pairs():
    from src.strategies.event_playbook import DEFAULT_REACTION_ASSETS, EventPlaybook

    assert DEFAULT_REACTION_ASSETS["EURUSD"] == "EURUSD Curncy"
    assert DEFAULT_REACTION_ASSETS["USDCNH"] == "USDCNH Curncy"

    dates_macro = pd.date_range("2025-01-31", periods=8, freq="ME")
    macro_rows = pd.DataFrame(
        [
            {"indicator_code": "CN_CORE_CPI_YOY", "report_date": dt.date(), "metric_value": val}
            for dt, val in zip(dates_macro, [0.5, 0.6, 0.7, 0.6, 0.8, 0.9, 1.0, 0.7])
        ]
    )

    class _Datasets:
        def load(self, dataset_id, *, filters):
            if dataset_id == "macro.event_releases.history":
                return _res(None, DataStatus.UNAVAILABLE)
            if dataset_id == "macro.indicators.history":
                return _res(macro_rows)
            return _res(None, DataStatus.UNAVAILABLE)

    class _Market:
        def history(self, **kwargs):
            return _res(pd.DataFrame(), DataStatus.UNAVAILABLE)

    class _DAO:
        datasets = _Datasets()
        market = _Market()

    pb = EventPlaybook(data_access=_DAO())
    rels = pb.get_releases("CN CPI YoY", lookback_years=3)
    assert len(rels) == 7  # 8 observations minus first without prior survey
    assert pb.last_release_source.get("CN CPI YoY") == "canonical_macro_trailing3_proxy"
    # Second observation should use only first obs (0.5) as causal survey
    assert rels[0].survey == pytest.approx(0.5)
    # 5th observation (val=0.8 at idx=4) uses median of [0.6, 0.7, 0.6] = 0.6
    assert rels[3].survey == pytest.approx(0.6)


def test_pretrade_callbacks_autoload_on_initial_render():
    from src.dash_app.tabs import pikachu_pretrade_tabs as ppt

    ppt._PRETRADE_AUTOLOAD_CACHE.clear()
    pos_df = pd.DataFrame(
        {
            "Currency": ["EUR"],
            "Pair": ["EURUSD"],
            "Report Date": ["2026-11-17"],
            "Net Contracts": [-142710.0],
            "Net % OI": [-16.5],
            "3Y Mean": [36108.0],
            "3Y %ile": [2.0],
            "Z-Score (1Y)": [-1.61],
            "Z-Score (3Y)": [-2.34],
            "WoW Change": [-6314.0],
            "Signal": ["EXTREME SHORT"],
            "Squeeze Risk": ["HIGH"],
        }
    )
    gam_df = pd.DataFrame(
        {
            "Currency": ["EUR"],
            "Spot": [1.0935],
            "ATM Vol (%)": [5.84],
            "Open Interest": [866032],
            "Gamma Proxy": [17473.0],
            "Gamma Z-Score": [-0.53],
            "Pin Risk": ["LOW"],
        }
    )
    ep_df = pd.DataFrame(
        {
            "Asset": ["USDJPY"],
            "Move Unit": ["%"],
            "N Events": [55],
            "Beats": [16],
            "Misses": [24],
            "In-Line": [15],
            "Avg Ret Beat (T+1)": [-0.05],
            "Avg Ret Miss (T+1)": [-0.03],
            "Avg Ret Beat (T+5)": [-0.03],
            "Avg Ret Miss (T+5)": [0.34],
            "Win Rate (Beat)": ["69%"],
            "Win Rate (Miss)": ["46%"],
            "Best Horizon": ["T+10"],
            "Recommendation": ["Pre-position LONG USDJPY"],
        }
    )

    mock_pos = MagicMock()
    mock_pos.get_positioning_heatmap.return_value = pos_df
    mock_pos.get_gamma_dataframe.return_value = gam_df

    mock_pb = MagicMock()
    mock_pb.get_playbook_summary.return_value = ep_df
    mock_pb.last_release_source = {"CN CPI YoY": "canonical_macro_trailing3_proxy"}

    with patch.object(ppt, "get_positioning_engine", return_value=mock_pos), patch.object(
        ppt, "get_event_playbook", return_value=mock_pb
    ):
        r1 = ppt.fetch_pos_heatmap(None, ["EUR"])
        r2 = ppt.fetch_pos_gamma(None, ["EUR"])
        r3 = ppt.fetch_ep_summary(None, "CN CPI YoY", ["USDJPY"], 5)

    assert r1 is not dash.no_update and isinstance(r1, dash.html.Div)
    assert r2 is not dash.no_update and "Canonical Fallback Proxy" in str(r2)
    assert r3 is not dash.no_update and "Trailing 3-Release Median" in str(r3)


# ---------------------------------------------------------------------------
# 5. /trade-scanner: Universe bucketing & risk-sized scanner callback
# ---------------------------------------------------------------------------


def test_trade_scanner_filters_and_risk_sizing():
    from src.dash_app.tabs import trade_scanner_tab as tst

    assert tst._pair_bucket("EURUSD") == "G10 FX"
    assert tst._pair_bucket("USDCNH") == "EM FX"
    assert tst._pair_bucket("USGG10YR") == "Rates"

    scorecard = pd.DataFrame(
        [
            {
                "Asset": "EURUSD",
                "Class": "G10 FX",
                "Signal": "SHORT",
                "Combined Score": -2.1,
                "20D Vol": "7.5%",
                "Spot / Yield": "1.0935",
                "As-Of": "2026-11-27",
            },
            {
                "Asset": "USDCNH",
                "Class": "EM FX",
                "Signal": "LONG",
                "Combined Score": 1.6,
                "20D Vol": "4.2%",
                "Spot / Yield": "7.2450",
                "As-Of": "2026-11-27",
            },
            {
                "Asset": "AUDUSD",
                "Class": "G10 FX",
                "Signal": "NEUTRAL",
                "Combined Score": 0.1,
                "20D Vol": "8.0%",
                "Spot / Yield": "0.6648",
                "As-Of": "2026-11-27",
            },
        ]
    )
    with patch.object(tst, "build_live_rates_fx_scorecard", return_value=(scorecard, "2026-11-27")):
        # Empty carries/signals dataset
        class _EmptyDS:
            def load(self, *args, **kwargs):
                return _res(pd.DataFrame(), DataStatus.UNAVAILABLE)

        class _MockDAO:
            datasets = _EmptyDS()

        with patch.object(tst, "unified_dao", _MockDAO()):
            out = tst.compute_trade_scanner(1, "G10 FX", 1.0, 200.0)
    assert isinstance(out, dash.html.Div)
    rendered = str(out)
    assert "EURUSD" in rendered
    assert "AUDUSD" not in rendered
    assert "200" in rendered


# ---------------------------------------------------------------------------
# 6. /macro-surprise: Real US DAO inputs, units, cache, China CPI-PPI & filters
# ---------------------------------------------------------------------------


def test_macro_surprise_zero_mock_units_cache_dislocation_and_filters(monkeypatch):
    from src.risk import macro_surprise_monitor as msm
    from src.analytics.engines.macro_surprise_engine import MacroSurpriseEngine
    from src.dash_app.tabs import macro_surprise_tab as mst

    # 1. Zero hardcoded mock US NFP/CPI when market store is unavailable
    msm._SURPRISE_MARKET_CACHE.clear()

    class _UnavailableMarket:
        def history(self, **kwargs):
            return _res(pd.DataFrame(), DataStatus.UNAVAILABLE)

    class _UnavailableDAO:
        market = _UnavailableMarket()

    monkeypatch.setattr(msm, "unified_dao", _UnavailableDAO(), raising=False)
    us_empty = msm.fetch_us_macro_momentum()
    assert us_empty.empty
    monkeypatch.undo()
    msm._SURPRISE_MARKET_CACHE.clear()

    # 2. Units, change_fmt, tier, tier_weight, and 120s cache single-pass
    MacroSurpriseEngine.clear_cache()
    calls = {"cn": 0}
    sample_cn = pd.DataFrame(
        [
            {
                "component": "Chinese Macro",
                "sub_component": "Core CPI (ex Food & Energy YoY%)",
                "current_value": 0.6,
                "prior_value": 0.7,
                "monthly_change": -0.1,
                "unit": "pp",
                "change_fmt": "-0.10 pp",
                "z_score": -0.4,
                "z_change_1m": -0.1,
                "z_change_3m": -0.2,
                "as_of_date": "2026-05-31",
                "signal": "Neutral",
            },
            {
                "component": "Chinese Macro",
                "sub_component": "Industrial Input Prices (PPIRM YoY%)",
                "current_value": 5.2,
                "prior_value": 4.8,
                "monthly_change": 0.4,
                "unit": "pp",
                "change_fmt": "+0.40 pp",
                "z_score": 1.1,
                "z_change_1m": 0.2,
                "z_change_3m": 0.4,
                "as_of_date": "2026-05-31",
                "signal": "Positive",
            },
        ]
    )
    sample_us = pd.DataFrame(
        [
            {
                "component": "US Macro",
                "sub_component": "US 2Y Policy Yield (Fed Expectations)",
                "current_value": 4.1,
                "prior_value": 4.2,
                "monthly_change": -0.1,
                "unit": "pp",
                "change_fmt": "-0.10 pp",
                "z_score": -0.5,
                "z_change_1m": -0.1,
                "z_change_3m": -0.2,
                "as_of_date": "2026-11-27",
                "signal": "Negative",
            }
        ]
    )

    def _cn_stub():
        calls["cn"] += 1
        return sample_cn

    with patch("src.analytics.engines.macro_surprise_engine.fetch_chinese_macro_momentum", side_effect=_cn_stub), \
         patch("src.analytics.engines.macro_surprise_engine.fetch_breakeven_momentum", return_value=pd.DataFrame()), \
         patch("src.analytics.engines.macro_surprise_engine.fetch_yield_curve_momentum", return_value=pd.DataFrame()), \
         patch("src.analytics.engines.macro_surprise_engine.fetch_fx_sentiment_momentum", return_value=pd.DataFrame()), \
         patch("src.analytics.engines.macro_surprise_engine.fetch_us_macro_momentum", return_value=sample_us), \
         patch("src.analytics.engines.macro_surprise_engine.fetch_vol_financial_conditions_momentum", return_value=pd.DataFrame()), \
         patch("src.analytics.engines.macro_surprise_engine.fetch_commodity_cyclical_momentum", return_value=pd.DataFrame()):
        b1 = MacroSurpriseEngine.fetch_all_data()
        b2 = MacroSurpriseEngine.fetch_all_data()  # cached hit!

    assert calls["cn"] == 1  # single-pass + 120s TTL cache verified
    comp, det, cn, *_ = b2
    assert not comp.empty and not det.empty
    assert {"unit", "change_fmt", "tier", "tier_weight"}.issubset(det.columns)
    assert det["tier"].notna().all() and det["tier_weight"].notna().all()

    # 3. China CPI vs PPIRM Dislocation Monitor calculation & staleness warning
    disloc = msm.compute_china_cpi_ppi_dislocation(cn)
    assert disloc["available"] is True
    assert disloc["spread_pp"] == pytest.approx(-4.6)
    assert disloc["is_stale"] is True

    # 4. Tab filter signature preserves 5-tuple contract and applies filters
    with patch.object(mst, "fetch_macro_surprise_inputs", return_value=_res(pd.DataFrame([{"country": "US"}]))), \
         patch.object(MacroSurpriseEngine, "fetch_all_data", return_value=b1):
        status_msg, gauge_div, table_div, fig, details_table = mst.update_macro_surprise(1, "US Macro", "Soft Data")
    assert isinstance(fig, go.Figure)
    assert len(fig.data) == 1 and list(fig.data[0].x) == ["US 2Y Policy Yield (Fed Expectations)"]
    assert "Dislocation Monitor" in str(table_div)
    MacroSurpriseEngine.clear_cache()
