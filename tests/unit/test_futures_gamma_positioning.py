"""Unit & live-DAO tests for IBKR Futures Gamma (GEX) & Positioning Suite (ES1, NQ1, TY1, FV1, TU1)."""

from __future__ import annotations

import json
import math

import pytest

from src.dash_app.components.futures_gamma_positioning_view import (
    build_futures_gamma_positioning_layout,
    render_futures_gamma_positioning_view,
)
from src.data.access.providers.ibkr import (
    FUTURES_SPECS,
    black76_price_greeks,
    solve_black76_iv,
)
from src.risk.futures_gamma_positioning_engine import (
    MAJOR_FUTURES_ORDER,
    compute_all_markets_overview,
    compute_futures_gex_profile,
    compute_futures_positioning_detail,
)


def test_black76_iv_roundtrip_and_positive_gamma() -> None:
    F, K, T, r, sig = 106.25, 106.50, 0.15, 0.042, 0.055
    px_c, d_c, g_c = black76_price_greeks(F, K, T, r, sig, is_call=True)
    px_p, d_p, g_p = black76_price_greeks(F, K, T, r, sig, is_call=False)
    assert px_c > 0 and px_p > 0
    assert 0.0 < d_c < 1.0
    assert -1.0 < d_p < 0.0
    assert g_c == pytest.approx(g_p, rel=1e-6)
    assert g_c > 0.0

    iv_c = solve_black76_iv(px_c, F, K, T, r, is_call=True)
    iv_p = solve_black76_iv(px_p, F, K, T, r, is_call=False)
    assert iv_c == pytest.approx(sig, abs=1e-5)
    assert iv_p == pytest.approx(sig, abs=1e-5)


@pytest.mark.parametrize("mk", ["TY1", "FV1", "TU1"])
def test_live_treasury_gex_profiles_from_dao_are_valid_and_responsive_to_live_spot(mk: str) -> None:
    gex_base = compute_futures_gex_profile(mk)
    assert gex_base["status"] == "VALID", f"{mk}: {gex_base.get('reason')}"
    assert gex_base["oi_contracts"] >= 20
    assert gex_base["gross_pin_gex"] > 0.0
    assert gex_base["call_wall"] is not None
    assert gex_base["put_wall"] is not None
    assert len(gex_base["strike_profile"]) >= 8
    assert len(gex_base["spot_curve"]) == 41

    # Re-evaluating at a shifted live spot changes aggregate GEX smoothly
    spot_up = float(gex_base["spot"]) * 1.01
    gex_up = compute_futures_gex_profile(mk, live_spot=spot_up)
    assert gex_up["status"] == "VALID"
    assert gex_up["spot"] == pytest.approx(spot_up, rel=1e-4)
    assert gex_up["net_gex"] != gex_base["net_gex"]


def test_all_five_markets_overview_and_positioning_strict_json() -> None:
    rows = compute_all_markets_overview()
    assert [r["market_key"] for r in rows] == list(MAJOR_FUTURES_ORDER)
    for r in rows:
        assert r["spot"] is not None and r["spot"] > 0
        assert r["cot_z_3y"] is not None and math.isfinite(float(r["cot_z_3y"]))
        assert r["composite_position_score"] is not None
        assert -100.0 <= float(r["composite_position_score"]) <= 100.0

    # Strict Zero-Mock: markets without OI fail closed instead of fabricating GEX
    for mk in MAJOR_FUTURES_ORDER:
        pos = compute_futures_positioning_detail(mk)
        assert pos["status"] == "VALID"
        assert len(pos["cot_series"]) >= 20
        assert len(pos["price_series"]) >= 20


def test_futures_gamma_positioning_ui_renders_strict_json() -> None:
    layout = build_futures_gamma_positioning_layout()
    assert layout is not None

    for mk in ("TY1", "ES1"):
        kpis, rows, f_strike, f_curve, f_pos, badge = render_futures_gamma_positioning_view(mk)
        assert kpis is not None
        assert badge is not None
        assert len(rows) == 5
        json.dumps(rows, allow_nan=False)
        json.dumps(f_strike.to_plotly_json(), allow_nan=False)
        json.dumps(f_curve.to_plotly_json(), allow_nan=False)
        json.dumps(f_pos.to_plotly_json(), allow_nan=False)
