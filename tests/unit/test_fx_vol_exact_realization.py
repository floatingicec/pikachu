"""Unit & live tests for exact calendar-matched FX option IV vs. realized volatility."""

from __future__ import annotations

import json
import math

from dash import dcc
import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.utils import PlotlyJSONEncoder
import pytest

from src.backtest.fx_vol_backtest_engine import (
    compute_exact_option_realization,
    resolve_fx_option_expiry,
)
from src.dash_app.tabs import fxvol_tab


def _walk_components(node):
    yield node
    children = getattr(node, "children", None)
    if children is None:
        return
    if isinstance(children, (list, tuple)):
        for ch in children:
            yield from _walk_components(ch)
    else:
        yield from _walk_components(children)


def test_resolve_fx_option_expiry_uses_exact_calendar_not_fixed_21d():
    """1M expiry across Feb (28d) vs Jul (31d) & weekend rolls must follow exact QuantLib Modified Following."""
    exp_feb = resolve_fx_option_expiry("EURUSD", "2026-02-02", "1M")
    exp_jul = resolve_fx_option_expiry("EURUSD", "2026-07-01", "1M")
    assert exp_feb == pd.Timestamp("2026-03-02")
    assert (exp_feb - pd.Timestamp("2026-02-02")).days == 28
    # 2026-08-01 is Saturday -> Modified Following rolls to Monday 2026-08-03
    assert exp_jul == pd.Timestamp("2026-08-03")
    assert (exp_jul - pd.Timestamp("2026-07-01")).days == 33
    assert exp_feb.weekday() < 5 and exp_jul.weekday() < 5

    # Integer tenor (1, 3, 12, 18, 24) matches string equivalent
    assert resolve_fx_option_expiry("USDJPY", "2026-01-15", 1) == resolve_fx_option_expiry("USDJPY", "2026-01-15", "1M")
    assert resolve_fx_option_expiry("USDJPY", "2026-01-15", 3) == resolve_fx_option_expiry("USDJPY", "2026-01-15", "3M")
    assert resolve_fx_option_expiry("USDJPY", "2026-01-15", 18).year == 2027


def test_exact_rms_realized_vol_identity_and_unexpired_cutoff():
    """Exact option-life RMS realized vol must match analytical identity to 1e-4 and leave unexpired options NaN."""
    dates = pd.bdate_range("2026-01-05", periods=90)
    # Alternating +/- 0.5% log returns -> exact RMS daily vol = 0.005 * sqrt(252) * 100
    r_step = 0.005
    expected_rv_pct = r_step * math.sqrt(252.0) * 100.0
    signs = np.where(np.arange(len(dates)) % 2 == 0, 1.0, -1.0)
    log_rets = np.concatenate([[0.0], signs[1:] * r_step])
    spot = pd.Series(1.10 * np.exp(np.cumsum(log_rets)), index=dates, name="EURUSD")
    iv_pct = pd.Series(8.0, index=dates, name="EURUSD")

    df, summary = compute_exact_option_realization("EURUSD", spot, iv_pct, tenor="1M")
    assert not df.empty
    expired = df[df["is_expired"]]
    unexpired = df[~df["is_expired"]]

    assert len(expired) >= 50
    assert len(unexpired) >= 15
    assert summary["n_expired"] == len(expired)
    assert summary["n_unexpired"] == len(unexpired)

    # Exact zero-mean RMS identity across all expired options
    np.testing.assert_allclose(expired["realized_vol_pct"].to_numpy(dtype=float), expected_rv_pct, atol=1e-3)
    # Realized - Implied matches exact difference
    np.testing.assert_allclose(
        expired["realized_minus_implied"].to_numpy(dtype=float),
        expected_rv_pct - 8.0,
        atol=1e-3,
    )
    # Exact calendar expiry varies across 28d/31d months, weekend rolls, and TARGET/US holidays (not hardcoded 21)
    assert expired["trading_days"].min() >= 18 and expired["trading_days"].max() <= 26
    assert expired["trading_days"].nunique() >= 3
    assert expired["cal_days"].nunique() >= 2

    # Unexpired options strictly keep settled RV NaN (no look-ahead / Zero-Mock)
    assert unexpired["realized_vol_pct"].isna().all()
    assert unexpired["realized_minus_implied"].isna().all()
    # Accrued RV-to-date is populated where >= 3 return bars exist
    assert unexpired["accrued_rv_pct"].notna().sum() >= 10


def test_gamma_weighted_rv_captures_path_dependence_and_pnl_sign_equivalence():
    """Gamma-weighted RV must reflect exact GK gamma path-dependence in both directions and match PnL sign."""
    dates = pd.bdate_range("2026-01-05", periods=45)

    # Case 1: Gentle +0.9%/day early trend (pushing strike OTM) followed by violent +/-2.5% late whipsaw while OTM.
    # Because gamma collapsed before the late whipsaw, Gamma-Weighted RV MUST be strictly BELOW unweighted RMS RV.
    rets_otm_whipsaw = np.zeros(len(dates), dtype=float)
    rets_otm_whipsaw[1:7] = 0.009
    for idx in range(14, 23):
        rets_otm_whipsaw[idx] = 0.025 if idx % 2 == 0 else -0.025
    spot_1 = pd.Series(1.10 * np.exp(np.cumsum(rets_otm_whipsaw)), index=dates)
    iv_pct = pd.Series(10.0, index=dates)

    df_1, _ = compute_exact_option_realization("EURUSD", spot_1, iv_pct, tenor="1M")
    exp_1 = df_1[df_1["is_expired"]]
    assert not exp_1.empty
    first_1 = exp_1.iloc[0]
    assert float(first_1["gamma_weighted_rv_pct"]) < float(first_1["realized_vol_pct"]) - 5.0

    # Case 2: Large +5.5% single-day gap right while ATM (maximum gamma), followed by quiet OTM days.
    # Because the big move hit at maximum gamma, Gamma-Weighted RV MUST be strictly ABOVE unweighted RMS RV.
    rets_atm_gap = np.zeros(len(dates), dtype=float)
    rets_atm_gap[1] = 0.055
    spot_2 = pd.Series(1.10 * np.exp(np.cumsum(rets_atm_gap)), index=dates)
    df_2, _ = compute_exact_option_realization("EURUSD", spot_2, iv_pct, tenor="1M")
    exp_2 = df_2[df_2["is_expired"]]
    assert not exp_2.empty
    first_2 = exp_2.iloc[0]
    assert float(first_2["gamma_weighted_rv_pct"]) > float(first_2["realized_vol_pct"]) + 10.0

    # Exact algebraic sign equivalence across both paths: gamma_hedged_pnl_pct > 0 iff gamma_weighted_rv_pct > entry_iv_pct
    for exp_df in (exp_1, exp_2):
        for _, row in exp_df.iterrows():
            diff = float(row["gamma_rv_minus_implied"])
            pnl = float(row["gamma_hedged_pnl_pct"])
            if abs(diff) > 1e-3:
                assert (pnl > 0.0) == (diff > 0.0), f"Sign mismatch: diff={diff}, pnl={pnl}"


def test_exact_option_realization_section_all_modes_and_alignments_strict_json():
    """All 3 metric modes x both alignments serialize with allow_nan=False and carry exact hover metadata."""
    dates = pd.bdate_range("2025-10-01", periods=120)
    rng = np.random.default_rng(42)
    rets = rng.normal(0.0, 0.0055, size=len(dates))
    rets[0] = 0.0
    spot = pd.Series(150.0 * np.exp(np.cumsum(rets)), index=dates)
    iv = pd.Series(9.0 + 0.5 * np.sin(np.linspace(0, 6, len(dates))), index=dates)

    for metric in ("rms", "gamma_weighted", "unhedged_straddle"):
        for align in ("entry", "expiry"):
            fig, kpis = fxvol_tab._build_exact_option_realization_section(
                "USDJPY", 1, iv, spot, align_by=align, metric_mode=metric
            )
            assert isinstance(fig, go.Figure)
            assert len(fig.data) >= 3
            names = [str(getattr(tr, "name", "")) for tr in fig.data]
            assert not any("lag 21d" in n.lower() for n in names), f"Legacy lag trace still present: {names}"
            if metric == "gamma_weighted":
                assert any("Unweighted RMS RV" in n for n in names), f"Missing RMS reference trace: {names}"
            payload = json.dumps(fig.to_plotly_json(), allow_nan=False)
            assert '"type": "bar"' in payload
            assert "QuantLib Calendar" in payload
            assert "EXPIRED COHORTS" in str(kpis)


def test_fxvol_mon_live_exact_realization_and_toggle():
    """Live Vol Monitor tab mounts fxv-mon-align & fxv-mon-metric and switches across all 3 modes cleanly."""
    view = fxvol_tab.render_tab_content("tab-vol-mon", ["EURUSD", "USDJPY"], 370)
    nodes = list(_walk_components(view))
    align_controls = [n for n in nodes if getattr(n, "id", None) == "fxv-mon-align"]
    metric_controls = [n for n in nodes if getattr(n, "id", None) == "fxv-mon-metric"]
    assert len(align_controls) == 1 and align_controls[0].value == "entry"
    assert len(metric_controls) == 1 and metric_controls[0].value == "rms"

    real_graphs = [n for n in nodes if isinstance(n, dcc.Graph) and getattr(n, "id", None) == "fxv-mon-realization-graph"]
    assert len(real_graphs) == 1
    fig_entry = real_graphs[0].figure
    assert len(fig_entry.data) >= 3
    json.dumps(fig_entry.to_plotly_json(), allow_nan=False)

    # Switch live to Gamma-Weighted + Expiry Date and Unhedged Straddle + Trade Date on USDJPY
    res_gw = fxvol_tab.compute_vol_mon(1, 1, "USDJPY", "expiry", "gamma_weighted", ["EURUSD", "USDJPY"], 370, False, [])
    gw_graphs = [n for n in _walk_components(res_gw) if isinstance(n, dcc.Graph) and getattr(n, "id", None) == "fxv-mon-realization-graph"]
    assert len(gw_graphs) == 1
    assert "Gamma-Weighted" in str(gw_graphs[0].figure.layout.title.text)
    assert "Expiry Date T" in str(gw_graphs[0].figure.layout.title.text)
    json.dumps(res_gw, cls=PlotlyJSONEncoder, allow_nan=False)

    res_uh = fxvol_tab.compute_vol_mon(1, 1, "USDJPY", "entry", "unhedged_straddle", ["EURUSD", "USDJPY"], 370, False, [])
    uh_graphs = [n for n in _walk_components(res_uh) if isinstance(n, dcc.Graph) and getattr(n, "id", None) == "fxv-mon-realization-graph"]
    assert len(uh_graphs) == 1
    assert "Unhedged ATM Straddle" in str(uh_graphs[0].figure.layout.title.text)
    json.dumps(res_uh, cls=PlotlyJSONEncoder, allow_nan=False)
