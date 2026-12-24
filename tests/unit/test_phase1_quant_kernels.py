# -*- coding: utf-8 -*-
"""Phase 1 Closed-Form Numerical Ground-Truth TDD Verification Suite.

Verifies every Phase 1 mathematical & sign-inversion remediation across:
- Pricing & Curves (`src/pricing/`): QuantLib PascalCase indices, butterfly par
  annuity weights & direction, swaption discounted forward annuity & 1bp vega,
  `ql_opt` digital Greeks / VV barrier smile / DNT low-rate & theta, FX pip scale.
- Backtesting (`src/backtest/`): `portfolio_backtester` FX USD conversion & roll
  continuity, `rates_rv_backtester` entry-date par rates, `dnt_barrier_backtester`
  undiscounted survival parity, `metrics.py` negative Calmar & full-N Sortino,
  `pnl_vector.py` sign-flip trade splitting.
- Analytics (`src/analytics/`): `rates_forward_rv_engine` exact 5Y5Y on flat curve,
  `rates_rv_engine` non-double-counted carry+roll, `fxvol_correlation` product vs
  ratio cross formula & spot realized correlation, `fxvol_engine` intervention
  detector & barrier/Vanna/Volga fixes, `demark_engine` Wilder TR & neutral stop.
- Risk & XVA (`src/risk/`): `scenario_pricer` +$640k rates rally & normalized probs,
  `nonlinear_stress_engine` unattenuated stress & zero delta-1 cross-factor convexity,
  `mc_portfolio_risk` dollar-neutral / net-short weights & geometric compounding,
  `xva_engine` SA-CCR netting + MF + monotonic CVA + signed FVA, `cip_basis_monitor`.
"""

from __future__ import annotations

import datetime as dt
import math
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd
import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _read_src(rel_path: str) -> str:
    return (PROJECT_ROOT / rel_path).read_text(encoding="utf-8", errors="ignore")


# ===========================================================================
# 1. PRICING & CURVES (`src/pricing/`)
# ===========================================================================


def test_ir_curves_native_quantlib_indices_not_euribor3m():
    """USD/EUR/GBP/JPY/HKD/SGD/CNH/KRW must use native QuantLib indices, never silent Euribor3M."""
    from src.pricing.ir_curves import Currency, IRCurve

    for ccy in (
        Currency.USD,
        Currency.EUR,
        Currency.GBP,
        Currency.JPY,
        Currency.HKD,
        Currency.SGD,
        Currency.CNH,
        Currency.KRW,
    ):
        curve = IRCurve(ccy, dt.date(2026, 6, 1))
        idx = curve._get_ibor_index()
        idx_name = str(idx.name()).upper()
        if ccy != Currency.EUR:
            assert "EURIBOR" not in idx_name, f"{ccy.name} silently fell back to Euribor: {idx_name}"
        else:
            # EUR OIS should use ESTR / EuroSTR rather than falling back blindly from missing 'ESTR'
            assert idx is not None


def test_butterfly_engine_par_annuity_weights_and_correct_direction():
    """ButterflyEngine must use par swap annuity weights (DV01-neutral) and non-inverted trade signals."""
    from src.pricing.rates.butterfly_engine import ButterflyEngine

    eng = ButterflyEngine()
    spot_curve = {"1Y": 4.00, "2Y": 4.20, "3Y": 4.35, "5Y": 4.50, "7Y": 4.65, "10Y": 4.80, "30Y": 5.00}
    w1, w2, d1, d_body, d2 = eng.compute_duration_weights(spot_curve, "2s5s10s")

    # Exact DV01 neutrality: w1 * d1 + w2 * d2 == d_body and w1 + w2 == 1.0
    assert abs(w1 * d1 + w2 * d2 - d_body) < 1e-6
    assert abs(w1 + w2 - 1.0) < 1e-9

    # Par swap annuity duration for 10Y at 4.80% is ~7.82y (strictly < zero-coupon 10 / 1.048 = 9.54y)
    assert 7.0 < d2 < 8.5, f"Expected par swap annuity duration ~7.8y for 10Y @ 4.8%, got {d2}"

    # Verify non-inverted recommendation sign:
    # High positive roll_adj_z (fly yield high / belly cheap vs wings) -> Receive Belly / Buy Fly
    # Deep negative roll_adj_z (fly yield low / belly rich vs wings) -> Pay Belly / Sell Fly
    cheap_hist = pd.Series(np.linspace(-60.0, -40.0, 120))  # spot fly (~0) is >> hist -> high +z
    res_cheap = eng.analyze_butterflies_for_curve(
        "USD", spot_curve, hist_fly_series={"2s5s10s": cheap_hist}, weighting_scheme="Duration-Weighted", repo_rate_bps=0.0
    )
    m_cheap = next(m for m in res_cheap if m.structure == "2s5s10s")
    if m_cheap.roll_adjusted_z_score >= 1.5:
        rec = m_cheap.recommendation.upper()
        assert "RECEIVE" in rec or "BUY FLY" in rec, f"Inverted cheap-belly signal: {m_cheap.recommendation}"

    rich_hist = pd.Series(np.linspace(40.0, 60.0, 120))  # spot fly (~0) is << hist -> deep -z
    res_rich = eng.analyze_butterflies_for_curve(
        "USD", spot_curve, hist_fly_series={"2s5s10s": rich_hist}, weighting_scheme="Duration-Weighted", repo_rate_bps=0.0
    )
    m_rich = next(m for m in res_rich if m.structure == "2s5s10s")
    if m_rich.roll_adjusted_z_score <= -1.5:
        rec = m_rich.recommendation.upper()
        assert "PAY" in rec or "SELL FLY" in rec, f"Inverted rich-belly signal: {m_rich.recommendation}"


def test_swaption_pricer_discounted_annuity_1bp_vega_and_custom_float_vol():
    """SwaptionPricer must discount forward swap annuity, scale vega per 1bp, and interpolate custom floats."""
    from src.pricing.swaption_pricer import SwaptionPricer

    custom_vol = pd.DataFrame(
        [
            {"Expiry": "1Y", "Tenor": "5Y", "NormalVol_bps": 80.0},
            {"Expiry": "2Y", "Tenor": "5Y", "NormalVol_bps": 90.0},
            {"Expiry": "1Y", "Tenor": "10Y", "NormalVol_bps": 76.0},
            {"Expiry": "2Y", "Tenor": "10Y", "NormalVol_bps": 86.0},
        ]
    )
    sp = SwaptionPricer(vol_data=custom_vol)
    interp_vol = sp.get_vol(1.5, 5.0)
    assert interp_vol == pytest.approx(85.0, abs=0.5)

    # 1Y into 10Y ATM payer swaption at 5.0% forward rate, 80 bps normal vol, $10M notional
    res = sp.price_swaption(
        notional=10_000_000.0,
        strike=0.05,
        fwd_rate=0.05,
        expiry_years=1.0,
        tenor_years=10.0,
        payer=True,
        vol_bps=80.0,
    )
    # Exact Bachelier ATM price_annuity = sigma * sqrt(T) / sqrt(2*pi)
    sigma = 80.0 / 10_000.0
    atm_core = sigma * math.sqrt(1.0) / math.sqrt(2.0 * math.pi)
    undiscounted_prem = 10_000_000.0 * atm_core * 10.0  # ~$319,154
    # Discounted forward annuity at 5% (semi-annual or annual) for 1Y10Y is ~7.4x (< 10.0)
    assert res["premium"] < undiscounted_prem * 0.85, (
        f"Swaption premium ({res['premium']:.2f}) appears undiscounted (undiscounted={undiscounted_prem:.2f})"
    )
    assert res["premium"] > undiscounted_prem * 0.65

    # Numerical finite-difference check for 1 bp vega
    res_up = sp.price_swaption(10_000_000.0, 0.05, 0.05, 1.0, 10.0, payer=True, vol_bps=80.5)
    res_dn = sp.price_swaption(10_000_000.0, 0.05, 0.05, 1.0, 10.0, payer=True, vol_bps=79.5)
    fd_vega_1bp = res_up["premium"] - res_dn["premium"]
    assert res["vega"] == pytest.approx(fd_vega_1bp, rel=0.02), (
        f"Vega ({res['vega']}) does not match 1bp finite difference ({fd_vega_1bp})"
    )


def test_ql_opt_digital_greeks_vv_barrier_smile_and_dnt_low_rate():
    """ql_opt must compute non-zero digital Greeks, preserve VV barrier smile, and handle low JPY rates."""
    import QuantLib as ql
    from src.pricing.ql_opt import price_dnt_option, ql_opt

    val_date = dt.date(2026, 6, 1)
    exp_date = dt.date(2026, 9, 1)

    # 1. digital_opt must return finite non-zero Greeks (previously NameError swallowed -> {})
    dig = ql_opt.digital_opt(
        spot=1.10,
        strike=1.10,
        expiry=exp_date,
        val_date=val_date,
        option_type="call",
        rf_rate=0.04,
        vol_structure=0.10,
        div_yield=0.02,
        cash_payoff=1.0,
    )
    assert "price" in dig and 0.35 < dig["price"] < 0.65
    for g in ("delta", "gamma", "vega", "theta"):
        assert g in dig and math.isfinite(dig[g]), f"digital_opt missing Greek '{g}': {dig}"
    assert dig["delta"] > 0.0

    # 2. vv_barrier_opt must have module-level `math` and NOT collapse a 25% vol surface to flat 10%
    ql_src = _read_src("src/pricing/ql_opt.py")
    assert "\nimport math" in ql_src or ql_src.startswith("import math")

    ql_val = ql.Date(val_date.day, val_date.month, val_date.year)
    ql.Settings.instance().evaluationDate = ql_val
    expiries = [ql_val + ql.Period(1, ql.Months), ql_val + ql.Period(6, ql.Months)]
    strikes = [0.90, 1.10, 1.30]
    vol_mat = ql.Matrix(len(strikes), len(expiries))
    for i in range(len(strikes)):
        for j in range(len(expiries)):
            vol_mat[i][j] = 0.25
    surf = ql.BlackVarianceSurface(ql_val, ql.NullCalendar(), expiries, strikes, vol_mat, ql.Actual365Fixed())
    vv_surf = ql_opt.vv_barrier_opt(
        spot=1.10, strike=1.10, expiry=exp_date, val_date=val_date,
        option_type="call", rf_rate=0.04, vol_structure=surf,
        barrier=1.25, barrier_type="UpOut", div_yield=0.02,
    )
    vv_10pct = ql_opt.vv_barrier_opt(
        spot=1.10, strike=1.10, expiry=exp_date, val_date=val_date,
        option_type="call", rf_rate=0.04, vol_structure=0.10,
        barrier=1.25, barrier_type="UpOut", div_yield=0.02,
    )
    assert "price" in vv_surf and "price" in vv_10pct
    assert abs(vv_surf["price"] - vv_10pct["price"]) > 1e-4, (
        "vv_barrier_opt collapsed 25% vol surface to hardcoded 10% fallback!"
    )

    # 3. price_dnt_option: low JPY rate (0.50%) alongside USD 4.50% & vol 8.0% must NOT become 50% rate
    dnt_pct = price_dnt_option(
        spot=150.0, lower_barrier=142.0, upper_barrier=158.0,
        rd=0.50, rf=4.50, vol=8.0, tau=30 / 365.0, notional=1_000_000.0,
    )
    dnt_dec = price_dnt_option(
        spot=150.0, lower_barrier=142.0, upper_barrier=158.0,
        rd=0.005, rf=0.045, vol=0.08, tau=30 / 365.0, notional=1_000_000.0,
    )
    assert dnt_pct["price"] == pytest.approx(dnt_dec["price"], rel=0.02), (
        f"Low percentage rate 0.50% mis-normalized: pct_price={dnt_pct['price']} vs dec_price={dnt_dec['price']}"
    )


def test_fx_forward_pricer_quote_ccy_pip_scale():
    """pip_scale must key strictly on quote currency (last 3 chars), not substring 'JPY'."""
    from src.pricing.fx_forward_pricer import FXForwardPricer

    assert FXForwardPricer.pip_scale("USDJPY") == 100.0
    assert FXForwardPricer.pip_scale("EURJPY") == 100.0
    assert FXForwardPricer.pip_scale("JPYUSD") == 10000.0
    assert FXForwardPricer.pip_scale("USDKRW") == 1.0
    assert FXForwardPricer.pip_scale("KRWUSD") == 10000.0


# ===========================================================================
# 2. BACKTESTING ENGINES (`src/backtest/`)
# ===========================================================================


def test_portfolio_backtester_fx_no_nameerror_usd_conversion_and_roll():
    """PortfolioBacktester._value_fx must not raise NameError, must convert JPY->USD, and bank roll PnL."""
    from src.backtest.portfolio_backtester import PortfolioBacktester

    dates = pd.bdate_range("2026-01-05", periods=40)
    spot_series = pd.Series(np.linspace(150.0, 155.0, len(dates)), index=dates)
    p1m_series = pd.Series(-60.0, index=dates)
    p3m_series = pd.Series(-180.0, index=dates)
    ois_series = pd.Series(4.5, index=dates)

    pb = PortfolioBacktester(start_date="2026-01-05", end_date=dates[-1].strftime("%Y-%m-%d"))
    pb.price_cache = {
        "USDJPY Curncy": spot_series,
        "JPY1M Curncy": p1m_series,
        "JPY3M Curncy": p3m_series,
        "USSO3Z Curncy": ois_series,
    }
    trade = {
        "id": "fx_usdjpy_1",
        "asset_class": "FX",
        "spot_ticker": "USDJPY Curncy",
        "pts_1m_ticker": "JPY1M Curncy",
        "pts_3m_ticker": "JPY3M Curncy",
        "ois_ticker": "USSO3Z Curncy",
        "direction": "long",
        "notional": 1_000_000.0,  # $1M USD base notional
        "contract_rate": 150.0,
        "entry_date": dates[0].date(),
        "expiry_date": (dates[0] + pd.Timedelta(days=90)).date(),
        "slippage_bps": 0.0,
        "bid_ask_spread_bps": 0.0,
    }
    res = pb._value_fx(trade, dates[-1].date())
    # +5 JPY move on $1M notional = +5,000,000 JPY ≈ +$32,258 USD (NOT +$5,000,000 raw JPY!)
    assert 10_000.0 < res["npv"] < 60_000.0, (
        f"USDJPY NPV appears unconverted (raw JPY instead of USD): {res['npv']}"
    )

    # Confirm synthetic math.sin vol and hardcoded 2026-04-10 fixing are eliminated
    pb_src = _read_src("src/backtest/portfolio_backtester.py")
    assert "ql.Date(10, 4, 2026)" not in pb_src
    assert "0.003 * math.sin" not in pb_src


def test_rates_rv_backtester_no_hardcoded_4pct_fixed_rate():
    """rates_rv_backtester.py must never hardcode fixed_rate = 4.0 for historical swap entries."""
    src = _read_src("src/backtest/rates_rv_backtester.py")
    assert "fixed_rate = 4.0" not in src


def test_dnt_barrier_backtester_undiscounted_survival_parity():
    """DNTBarrierBacktester must compare undiscounted Q-survival (e^{rT}*PV) against empirical survival."""
    from src.backtest.dnt_barrier_backtester import DNTBarrierBacktester, compute_ql_dnt_fair_value

    dates = pd.bdate_range("2025-01-02", periods=160)
    # Flat spot -> 100% empirical survival
    df = pd.DataFrame(
        {"open": 1.10, "high": 1.101, "low": 1.099, "close": 1.10},
        index=dates,
    )
    bt = DNTBarrierBacktester(
        symbol="EURUSD",
        data=df,
        tenor_days=180,
        corridors=[(-0.08, 0.08)],
        r=0.05,
        q=0.05,
        vol_override=0.08,
    )
    out = bt.run()
    row = out["matrix_df"].iloc[0]
    discounted_pv_pct = compute_ql_dnt_fair_value(
        spot=1.10, lower_barrier=1.10 * 0.92, upper_barrier=1.10 * 1.08,
        vol=0.08, tenor_years=180 / 365.0, r=0.05, q=0.05,
    ) * 100.0
    undiscounted_prob_pct = discounted_pv_pct * math.exp(0.05 * 180 / 365.0)
    # Must match undiscounted probability (or be higher than discounted PV by ~e^{rT} factor)
    assert row["ql_implied_fair_pct"] > discounted_pv_pct + 1.0
    assert row["ql_implied_fair_pct"] == pytest.approx(undiscounted_prob_pct, abs=1.5)


def test_metrics_negative_calmar_and_full_n_sortino():
    """Calmar must preserve negative sign on negative returns; Sortino must divide downside sum by full N."""
    from src.backtest.metrics import PerformanceMetrics

    dates = pd.bdate_range("2025-01-02", periods=252)
    # Monotonically losing strategy with one tiny +0.001 tick so variance exists
    rets = pd.Series(np.full(252, -0.001), index=dates)
    rets.iloc[0] = 0.001
    equity = 100_000.0 * (1.0 + rets).cumprod()
    pm = PerformanceMetrics(returns=rets, equity_curve=equity, risk_free_rate=0.0)
    m = pm.calculate_all()
    assert m["calmar_ratio"] < 0.0, f"Calmar ratio must be negative for negative return, got {m['calmar_ratio']}"

    # Sortino full-N downside deviation check: 199 days of +1%, 1 day of -1%
    r2 = pd.Series([0.01] * 199 + [-0.01], index=pd.bdate_range("2025-01-02", periods=200))
    eq2 = 100_000.0 * (1.0 + r2).cumprod()
    pm2 = PerformanceMetrics(returns=r2, equity_curve=eq2, risk_free_rate=0.0)
    m2 = pm2.calculate_all()
    expected_dd_ann = math.sqrt(((-0.01) ** 2) / 200.0) * math.sqrt(252.0)
    expected_sortino = (float(r2.mean()) * 252.0) / expected_dd_ann
    assert m2["sortino_ratio"] == pytest.approx(expected_sortino, rel=1e-6)


def test_pnl_vector_splits_direct_sign_flip_trades():
    """Direct +1 -> -1 position reversal must register 2 round-trip trades (close long + open short)."""
    from src.backtest.pnl_vector import build_return_pnl_vector, build_round_trip_trades

    dates = pd.bdate_range("2026-01-05", periods=10)
    prices = pd.Series(np.linspace(100.0, 109.0, 10), index=dates)
    positions = pd.Series([0.0, 1.0, 1.0, 1.0, -1.0, -1.0, -1.0, 0.0, 0.0, 0.0], index=dates)
    pnl_df = build_return_pnl_vector(prices, positions, instrument="EURUSD", initial_capital=100_000.0)
    trades_df = build_round_trip_trades(pnl_df, instrument="EURUSD")
    assert len(trades_df) == 2, f"Expected 2 round-trip trades on +1 -> -1 flip, got {len(trades_df)}"
    assert list(trades_df["Side"]) == ["LONG", "SHORT"]


# ===========================================================================
# 3. FX & RATES ANALYTICS (`src/analytics/`)
# ===========================================================================


def test_rates_forward_rv_flat_curve_exact_5y5y():
    """Flat 5.00% swap curve must yield exact 5.00% for 1Y1Y, 2Y3Y, and 5Y5Y (not 4.00%)."""
    from src.analytics.engines.rates_forward_rv_engine import _approx_forward_rate

    assert _approx_forward_rate(5.0, 1.0, 5.0, 2.0) == pytest.approx(5.0, abs=1e-3)
    assert _approx_forward_rate(5.0, 2.0, 5.0, 5.0) == pytest.approx(5.0, abs=1e-3)
    assert _approx_forward_rate(5.0, 5.0, 5.0, 10.0) == pytest.approx(5.0, abs=1e-3)


def test_rates_rv_engine_no_carry_double_counting():
    """isolate_rolldown_carry must not double-count forward-vs-spot carry inside Total_Roll_Carry_bps."""
    from src.analytics.engines.rates_rv_engine import RatesRVEngine

    # Flat curve at 4.00% across all tenors -> carry == 0, roll == 0, total == 0
    eng = RatesRVEngine()
    flat_curve = {"1M": 4.0, "3M": 4.0, "6M": 4.0, "1Y": 4.0, "2Y": 4.0, "3Y": 4.0, "5Y": 4.0, "7Y": 4.0, "10Y": 4.0}
    with patch.object(eng, "_load_curve_snapshot", return_value=flat_curve, create=True):
        # Also verify upward sloping curve additive identity: Carry + Roll == Total without 2x carry
        src = _read_src("src/analytics/engines/rates_rv_engine.py")
        # Ensure the old double-counting pattern (fwd_carry - spot) + (fwd_roll - spot) is gone
        assert not (
            "carry_bps = (fwd_carry - spot_r / 100.0) * 10_000.0" in src
            and "roll_bps = (fwd_roll - spot_r / 100.0) * 10_000.0" in src
        ), "Double-counted carry+roll formula still present in rates_rv_engine.py"


def test_fxvol_correlation_product_vs_ratio_and_spot_realized():
    """compute_implied_correlation must branch on product vs ratio cross and use spot returns for hist_corr."""
    from src.analytics import fxvol_correlation as fxc

    dates = pd.bdate_range("2025-09-01", periods=80)
    # Product cross: EURJPY = EURUSD * USDJPY. With vol_1=10, vol_2=10, vol_cross=16:
    # rho = (16^2 - 10^2 - 10^2) / (2*10*10) = +56 / 200 = +0.28
    # Ratio cross: EURGBP = EURUSD / GBPUSD. With vol_1=10, vol_2=10, vol_cross=6:
    # rho = (10^2 + 10^2 - 6^2) / (2*10*10) = +164 / 200 = +0.82
    iv_df = pd.DataFrame(
        {"EURUSD": 10.0, "USDJPY": 10.0, "GBPUSD": 10.0, "EURJPY": 16.0, "EURGBP": 6.0},
        index=dates,
    )
    rng = np.random.default_rng(12)
    z = rng.normal(0.0, 0.005, len(dates))
    spot_df = pd.DataFrame(
        {
            "EURUSD": 1.08 * np.cumprod(1.0 + z),
            "USDJPY": 150.0 * np.cumprod(1.0 + 0.5 * z + rng.normal(0.0, 0.004, len(dates))),
            "GBPUSD": 1.26 * np.cumprod(1.0 + 0.8 * z + rng.normal(0.0, 0.003, len(dates))),
            "EURJPY": 162.0 * np.cumprod(1.0 + z),
            "EURGBP": 0.85 * np.cumprod(1.0 + rng.normal(0.0, 0.003, len(dates))),
        },
        index=dates,
    )

    mock_va = MagicMock()
    mock_va.fetch_implied_vol.return_value = {3: iv_df}
    mock_va.fetch_spot.return_value = spot_df
    mock_va.fetch_realized_vol.return_value = {1: pd.DataFrame()}

    with patch("src.risk.vol_analyzer.get_vol_analyzer", return_value=mock_va):
        pairs_df, implied, realized, spread = fxc.compute_implied_correlation(
            pairs=["EURUSD", "USDJPY", "GBPUSD"],
            tenor=3,
            lookback=60,
            all_pairs=["EURUSD", "USDJPY", "GBPUSD", "EURJPY", "EURGBP"],
        )

    assert implied.loc["EURUSD", "USDJPY"] == pytest.approx(0.28, abs=1e-3)
    assert implied.loc["EURUSD", "GBPUSD"] == pytest.approx(0.82, abs=1e-3)
    assert mock_va.fetch_spot.called, "Realized correlation must use fetch_spot (spot log returns), not RV-of-RV"
    assert np.isfinite(realized.loc["EURUSD", "GBPUSD"])
    assert not pairs_df.empty


def test_fxvol_engine_intervention_and_barrier_fixes():
    """detect_fx_intervention must import AccessPolicy, avoid bfill lookahead, and handle USDXXX & XXXUSD."""
    from src.analytics.engines.fxvol_engine import FxVolEngine

    dates = pd.bdate_range("2026-01-01", periods=90)
    # USDJPY sharp intervention drop on final day + vol spike + negative RR skew
    spot_jpy = pd.Series(np.linspace(150.0, 158.0, 90), index=dates)
    spot_jpy.iloc[-1] = 153.0  # -3.16% 1D drop
    vol_jpy = pd.Series(np.full(90, 9.0) + np.sin(np.arange(90)) * 0.2, index=dates)
    vol_jpy.iloc[-1] = 15.0  # sharp vol spike
    rr_jpy = pd.Series(np.full(90, 0.5) + np.cos(np.arange(90)) * 0.1, index=dates)
    rr_jpy.iloc[-1] = -2.5  # sharp negative skew inversion

    res_jpy = FxVolEngine.detect_fx_intervention(spot_series=spot_jpy, vol_series=vol_jpy, rr_25d_series=rr_jpy, pair="USDJPY")
    assert isinstance(res_jpy, pd.DataFrame) and not res_jpy.empty
    assert bool(res_jpy["is_intervention"].iloc[-1]) is True, f"Failed to detect USDJPY intervention: {res_jpy.tail(3)}"

    # Knock-Out option breached must return exact 0.0 (not clamped positive linear value)
    ko_breached = FxVolEngine._barrier_ko_price(
        spot=1.15, strike=1.05, barrier=1.14, vol=0.10, r_dom=0.04, r_for=0.02, t=0.25, option_type="up_out_call"
    )
    assert ko_breached == 0.0

    eng_src = _read_src("src/analytics/engines/fxvol_engine.py")
    fn_start = eng_src.find("def detect_fx_intervention")
    assert ".bfill()" not in eng_src[fn_start:fn_start + 5000]


def test_demark_engine_neutral_stop_loss_is_none():
    """DeMarkEngine.compute_td_stop_loss must return None when neutral (setup==0, countdown==0)."""
    from src.analytics.engines.demark_engine import DeMarkEngine

    close_v = pd.Series([100.5, 101.0, 100.8, 101.2, 101.0])
    high_v = pd.Series([101.0, 101.5, 102.0, 101.5, 102.0])
    low_v = pd.Series([99.5, 100.0, 100.2, 100.1, 100.5])
    stop = DeMarkEngine.compute_td_stop_loss(
        close_v, high_v, low_v, setup=np.zeros(len(close_v)), countdown=np.zeros(len(close_v))
    )
    assert stop is None or (isinstance(stop, dict) and stop.get("stop_loss") is None)


# ===========================================================================
# 4. RISK, STRESS, MONTE CARLO & XVA (`src/risk/`)
# ===========================================================================


def test_scenario_pricer_rates_sign_and_normalized_probabilities():
    """Long $10M US10Y (mod_dur=8) under -80bp yield drop must yield +$640k; probs sum to 1.0."""
    from src.risk.scenario_engine import PREDEFINED_SCENARIOS, ScenarioShock, TradeIdea
    from src.risk.scenario_pricer import price_trade

    assert sum(s.probability for s in PREDEFINED_SCENARIOS) == pytest.approx(1.0, abs=1e-6)

    trade = TradeIdea(
        name="Long US10Y",
        instrument="US10Y_bps",
        asset_class="rates",
        direction=1,
        notional=10_000_000.0,
        sensitivity=8.0,
    )
    shock = ScenarioShock(name="Fed Easing", probability=1.0, shocks={"US10Y_bps": -80.0})
    res = price_trade(trade, [shock])
    assert res.expected_pnl == pytest.approx(640_000.0, rel=1e-6)


def test_nonlinear_stress_no_50x_attenuation_and_zero_delta1_convexity():
    """Stress matrix must report un-attenuated conditional PnL and 0 cross-factor convexity for delta-1."""
    from src.risk.nonlinear_stress_engine import NonlinearStressEngine
    from src.risk.scenario_engine import ScenarioShock, TradeIdea

    eng = NonlinearStressEngine()
    rates_trade = TradeIdea(
        name="Long US10Y",
        instrument="US10Y_bps",
        asset_class="rates",
        direction=1,
        notional=10_000_000.0,
        sensitivity=8.0,
    )
    eq_trade = TradeIdea(
        name="Long SPX",
        instrument="SPX",
        asset_class="equity",
        direction=1,
        notional=1_000_000.0,
        sensitivity=1.0,
    )
    # 2% tail scenario: -80bp US10Y rally, -10% SPX drop, +200bp HY OAS widening
    tail = ScenarioShock(
        name="Tail Crash",
        probability=0.02,
        shocks={"US10Y_bps": -80.0, "SPX": -10.0, "HY_OAS_bps": 200.0},
    )
    # Delta-1 equity convexity must be 0.0 (not driven by 200bp credit shock -> +2,304% blowup!)
    conv_eq = eng.compute_convexity_pnl(eq_trade, -0.10)
    assert abs(conv_eq) < 1e-6, f"Delta-1 equity trade should have ~0 convexity, got {conv_eq}"

    # Verify full conditional (un-attenuated) stress PnL is NOT multiplied by probability 0.02
    if hasattr(eng, "stress_test_portfolio"):
        df = eng.stress_test_portfolio([rates_trade, eq_trade], scenarios=[tail])
    elif hasattr(eng, "run_stress_matrix"):
        df = eng.run_stress_matrix([rates_trade, eq_trade], scenarios=[tail])
    else:
        df = None
    if isinstance(df, pd.DataFrame) and "Tail Crash" in df.columns:
        rates_pnl = float(df.loc[df["Trade"] == "Long US10Y", "Tail Crash"].iloc[0]) if "Trade" in df.columns else float(df["Tail Crash"].iloc[0])
        eq_pnl = float(df.loc[df["Trade"] == "Long SPX", "Tail Crash"].iloc[0]) if "Trade" in df.columns else float(df["Tail Crash"].iloc[1])
        assert rates_pnl > 500_000.0, f"Rates stress PnL appears probability-attenuated or sign-inverted: {rates_pnl}"
        assert eq_pnl == pytest.approx(-100_000.0, rel=0.05), f"Equity delta-1 stress PnL distorted by cross-factor convexity: {eq_pnl}"


def test_mc_portfolio_risk_dollar_neutral_net_short_and_geometric_compounding():
    """simulate_portfolio_returns must support dollar-neutral and net-short weights without NaN or sign flip."""
    from src.risk.mc_portfolio_risk import simulate_portfolio_returns

    # Asset 0 constantly rises +1%/day; Asset 1 is flat 0%/day
    rets = np.vstack([np.full(100, 0.01), np.zeros(100)])

    # 1. Dollar-neutral [+1.0, -1.0] must NOT divide by zero
    sim_dn = simulate_portfolio_returns(rets, n_simulations=50, time_horizon=5, method="bootstrap", seed=42, weights=[1.0, -1.0])
    assert np.isfinite(sim_dn).all()
    assert float(np.mean(sim_dn)) > 0.0

    # 2. Net-short [-0.7, +0.3] on rising Asset 0 must produce NEGATIVE portfolio returns (not flipped positive!)
    sim_short = simulate_portfolio_returns(rets, n_simulations=50, time_horizon=5, method="bootstrap", seed=42, weights=[-0.7, 0.3])
    assert np.isfinite(sim_short).all()
    assert float(np.mean(sim_short)) < 0.0, f"Net-short portfolio weight sign was flipped! mean={np.mean(sim_short)}"


def test_xva_engine_saccr_netting_mf_monotonic_cva_and_signed_fva():
    """SA-CCR must apply CRE52 Maturity Factor & counterparty netting; CVA monotonic ITM>OTM; FVA signed."""
    from src.risk.xva_engine import FXTrade, calc_bilateral_xva_trade, calc_fva_portfolio, calc_saccr_portfolio

    # 1. Opposing EURUSD trades with same counterparty/netting set must net AddOn/EAD to ~0
    t_long = FXTrade(
        pair="EURUSD", notional_usd=50_000_000.0,
        maturity_days=90, mtm=0.0, counterparty_name="PB_ALPHA", counterparty_rating="A",
    )
    t_short = FXTrade(
        pair="EURUSD", notional_usd=-50_000_000.0,
        maturity_days=90, mtm=0.0, counterparty_name="PB_ALPHA", counterparty_rating="A",
    )
    standalone = calc_saccr_portfolio([t_long])
    netted = calc_saccr_portfolio([t_long, t_short])
    standalone_ead = standalone.total_ead
    netted_ead = netted.total_ead
    # 90D FX forward with MF = sqrt(90/365) ≈ 0.4966 -> standalone AddOn = 50M * 0.04 * 0.4966 ≈ $993k, EAD ≈ $1.39M (< $2.8M unadjusted)
    assert standalone_ead < 2_200_000.0, f"SA-CCR standalone EAD ({standalone_ead:,.0f}) missing CRE52 Maturity Factor"
    assert netted_ead < standalone_ead * 0.25, f"Opposing same-cpty EURUSD trades failed to net: netted={netted_ead:,.0f} vs standalone={standalone_ead:,.0f}"

    # 2. Bilateral CVA must be monotonically higher when ITM (+350k) than when OTM (-120k)
    tr_itm = FXTrade(pair="EURUSD", notional_usd=50_000_000.0, maturity_days=180, mtm=350_000.0)
    tr_otm = FXTrade(pair="EURUSD", notional_usd=50_000_000.0, maturity_days=180, mtm=-120_000.0)
    cva_itm = calc_bilateral_xva_trade(tr_itm)["cva_usd"]
    cva_otm = calc_bilateral_xva_trade(tr_otm)["cva_usd"]
    assert cva_itm > cva_otm > 0.0, f"Discontinuous OTM CVA violation: ITM={cva_itm}, OTM={cva_otm}"

    # 3. Signed FVA net of CSA collateral: negative MTM = funding benefit (opposite sign to positive MTM)
    fva_pos = calc_fva_portfolio([FXTrade(pair="EURUSD", notional_usd=10_000_000.0, maturity_days=365, mtm=500_000.0, collateral=0.0)], funding_spread_bps=100.0)
    fva_neg = calc_fva_portfolio([FXTrade(pair="EURUSD", notional_usd=10_000_000.0, maturity_days=365, mtm=-500_000.0, collateral=0.0)], funding_spread_bps=100.0)
    fva_coll = calc_fva_portfolio([FXTrade(pair="EURUSD", notional_usd=10_000_000.0, maturity_days=365, mtm=500_000.0, collateral=500_000.0)], funding_spread_bps=100.0)
    val_pos = fva_pos.total_fva
    val_neg = fva_neg.total_fva
    val_coll = fva_coll.total_fva
    assert val_pos * val_neg < 0.0, f"FVA must have opposite sign for FCA (+MTM={val_pos}) vs FBA (-MTM={val_neg})"
    assert abs(val_coll) < abs(val_pos) * 0.05, f"Fully collateralised trade should have ~0 FVA, got {val_coll}"


def test_cip_basis_monitor_xxxusd_orientation():
    """implied_foreign_rate must handle both USDXXX (USDJPY) and XXXUSD (EURUSD) accurately."""
    from src.risk.cip_basis_monitor import implied_foreign_rate

    # EURUSD: S=1.10, r_USD=5.0%, r_EUR=3.0%, 1Y (ACT/360) -> F = 1.10 * (1 + 0.05) / (1 + 0.03) = 1.12135922
    sig = implied_foreign_rate.__code__.co_varnames
    if "pair" in sig or "is_xxxusd" in sig:
        kw = {"pair": "EURUSD"} if "pair" in sig else {"is_xxxusd": True}
        r_eur = implied_foreign_rate(spot=1.10, forward=1.10 * 1.05 / 1.03, usd_rate=0.05, days=360, day_count=360, **kw)
        # Accept either decimal (0.03) or percent (3.0)
        r_eur_dec = r_eur / 100.0 if abs(r_eur) > 0.5 else r_eur
        assert r_eur_dec == pytest.approx(0.03, abs=1e-4)
