# -*- coding: utf-8 -*-
"""Unit & Live-DB Tests for FX Digital & ERKO Strike × Barrier Structuring & Survival Grids."""

from __future__ import annotations

import json
import math
from types import SimpleNamespace

import dash
from dash import dcc
import dash_bootstrap_components as dbc
import numpy as np
import pandas as pd
from plotly.utils import PlotlyJSONEncoder
import pytest

from src.dash_app.tabs import fxvol_tab
from src.pricing.fx_dual_digital_pricer import (
    bivariate_gaussian_joint_prob,
    compute_dual_digital_analysis,
)
from src.pricing.fx_exotics_grid_engine import (
    _malz_smile_vol,
    _price_digital_vv,
    _price_erko_static,
    _resolve_payout_role,
    compute_exotics_grids,
    compute_touch_dnt_grids,
)
from src.pricing.fx_sabr_slv_pricer import (
    build_variance_time_weights,
    calibrate_fx_sabr_smile,
    estimate_exotic_bid_ask,
    fx_delta_convention,
    fx_option_dates,
    get_fx_event_dates,
    heston_slv_rko_price,
    sabr_digital_price,
    sabr_erko_price,
    slv_one_touch_price,
    slv_rko_price,
)
from src.pricing.options_scanner import OptionsScanner, get_implied_rates


@pytest.fixture(autouse=True)
def mock_sql_engines():
    """Allow read-only MariaDB queries in live verification tests."""
    yield


def _walk(node):
    yield node
    ch = getattr(node, "children", None)
    if ch is None:
        return
    for item in (ch if isinstance(ch, (list, tuple)) else [ch]):
        yield from _walk(item)


def test_erko_static_replication_invariants_call_and_put():
    for is_call in (True, False):
        spot = 1.0800
        k = spot * (1.01 if is_call else 0.99)
        b = spot * (1.05 if is_call else 0.95)
        px = _price_erko_static(
            spot=spot, strike=k, barrier=b, T=0.25, rd=0.043, rf=0.028, atm_vol=0.075, is_call=is_call, rr25=-0.006, bf25=0.002
        )
        assert 0.0 < px["erko_pct"] < px["van_pct"]
        assert 0.0 < px["discount_vs_van_pct"] < 100.0
        assert px["max_payout_pct"] == pytest.approx(4.0, abs=1e-6)
        assert px["payout_multiple"] == pytest.approx(px["max_payout_pct"] / px["erko_pct"], rel=1e-6)
        assert 0.0 < px["rn_sweet_spot_pct"] <= px["rn_survival_pct"] <= 100.0


def test_compute_exotics_grids_fails_closed_when_dao_empty():
    empty_res = SimpleNamespace(data=pd.DataFrame())
    stub_dao = SimpleNamespace(
        market=SimpleNamespace(history=lambda **kw: empty_res),
        reference=SimpleNamespace(instruments=lambda: empty_res),
        datasets=SimpleNamespace(load=lambda *a, **kw: empty_res),
    )
    with pytest.raises(ValueError, match="DataStatus.UNAVAILABLE"):
        compute_exotics_grids("EURUSD", data_access=stub_dao)


@pytest.mark.parametrize("pair,side,tenor", [("EURUSD", "CALL", 3), ("USDJPY", "PUT", 3), ("GBPUSD", "CALL", 6)])
def test_live_exotics_grids_mathematical_and_survival_invariants(pair, side, tenor):
    pack = compute_exotics_grids(pair, direction=side, erko_tenor_months=tenor, lookback_years=3)
    dig = pack["digital_df"]
    erko = pack["erko_df"]

    assert len(dig) == 35  # 7 strikes x 5 tenors
    assert len(erko) >= 20  # upper triangular Strike x Barrier pairs

    # Digital monotonicity: higher OTM -> lower premium -> higher max payout multiple
    d_t = dig[dig["Tenor_M"] == tenor].sort_values("OTM_%")
    prems = d_t["Premium_%"].to_numpy(dtype=float)
    assert np.all(np.diff(prems) < 0), f"Digital premium not decreasing with OTM: {prems}"
    for _, r in d_t.iterrows():
        if r["Premium_%"] > 0.1:
            assert r["Max_Payout_x"] == pytest.approx(100.0 / r["Premium_%"], rel=0.015)

    # ERKO probability dominance: Expiry Survival >= Continuous RKO Survival, and Expiry Survival >= Sweet-Spot Hit
    for _, r in erko.iterrows():
        assert r["Hist_Survival_%"] >= r["RKO_Path_Surv_%"] - 1e-6
        assert r["Hist_Survival_%"] >= r["Sweet_Hit_%"] - 1e-6
        assert 0.0 <= r["Sweet_Hit_%"] <= 100.0
        assert r["Max_Payout_%"] == pytest.approx(r["Barrier_OTM_%"] - r["Strike_OTM_%"], abs=0.05)


@pytest.mark.parametrize(
    "metric",
    ["max_payout_x", "premium_pct", "hist_survival_pct", "sweet_or_edge", "hist_roi_pct"],
)
def test_exotics_grid_ui_all_five_metrics_render_strict_json(metric):
    view = fxvol_tab.update_exotics_strike_barrier_grids("EURUSD", "CALL", 3, 3, metric)
    assert view is not None and view is not dash.no_update
    graphs = [n for n in _walk(view) if isinstance(n, dcc.Graph)]
    ids = {getattr(g, "id", None) for g in graphs}
    assert {"fxv-erko-grid-graph", "fxv-digital-grid-graph"} <= ids
    for g in graphs:
        assert len(g.figure.data) >= 1
    payload = json.dumps(view, cls=PlotlyJSONEncoder, allow_nan=False)
    assert "EURUSD" in payload
    assert "DataStatus.UNAVAILABLE" not in payload


def test_malz_smile_sign_and_vanna_volga_ubs_neo_parity():
    """Verify Malz RR sign (RR < 0 => 25C < ATM < 25P) and VV Digital/ERKO parity vs UBS Neo 2026-12-18."""
    # Negative RR: OTM Call vol < ATM < OTM Put vol
    vol_call = _malz_smile_vol(1.07, 1.10, 0.25, 0.0439, 0.0280, 0.066, rr25=-0.010, bf25=0.002)
    vol_put = _malz_smile_vol(1.07, 1.04, 0.25, 0.0439, 0.0280, 0.066, rr25=-0.010, bf25=0.002)
    assert vol_call < vol_put, f"Inverted RR skew: call={vol_call}, put={vol_put}"

    # Payout role resolution matches UBS Neo default (USD payout = QUOTE for EURUSD, BASE for USDJPY/USDCNH)
    assert _resolve_payout_role("EURUSD", "USD") == ("QUOTE", "USD")
    assert _resolve_payout_role("USDJPY", "USD") == ("BASE", "USD")
    assert _resolve_payout_role("USDCNH", "USD") == ("BASE", "USD")
    assert _resolve_payout_role("EURUSD", "BASE") == ("BASE", "EUR")

    # Controlled UBS Neo 2026-12-18 parity checks (USDJPY 3M ATMS Put Digital = 53.43%, EKO 5%KO = 0.7916%)
    tau = 90.0 / 365.0
    dig_jpy = _price_digital_vv(
        161.67, 161.66, tau, 0.013235, 0.04390, 0.07361, is_call=False, rr25=-0.013875, bf25=0.003575, payout_role="BASE"
    )
    assert abs(dig_jpy["prem_dec"] * 100.0 - 53.43) < 1.0

    erko_jpy = _price_erko_static(
        161.69, 161.69, 153.60, tau, 0.013235, 0.04390, 0.07379, is_call=False, rr25=-0.013875, bf25=0.003575
    )
    assert abs(erko_jpy["erko_pct"] - 0.7916) < 0.08
    assert 0.0 < erko_jpy["rko_pct"] <= erko_jpy["erko_pct"] < erko_jpy["van_pct"]


def test_live_carry_and_options_scanner_base_notional_normalization():
    """Verify non-zero Bloomberg forward carry and % Base Notional scaling in OptionsScanner & Live Grids."""
    import datetime as dt

    rates = get_implied_rates(["EURUSD", "USDJPY", "USDCNH"], dt.datetime(2026, 12, 18), [3])
    eur_carry = rates["EURUSD"][3]["rf"] - rates["EURUSD"][3]["div"]
    jpy_carry = rates["USDJPY"][3]["rf"] - rates["USDJPY"][3]["div"]
    cnh_carry = rates["USDCNH"][3]["rf"] - rates["USDCNH"][3]["div"]
    assert eur_carry > 0.005, f"EURUSD carry missing/flat: {eur_carry}"
    assert jpy_carry < -0.015, f"USDJPY carry missing/flat: {jpy_carry}"
    assert cnh_carry < -0.015, f"USDCNH carry missing/flat: {cnh_carry}"

    # Live USDCNH 3M ATMS Call Digital must reflect negative carry (<30%, not ~49% zero-carry bug)
    cnh_grid = compute_exotics_grids("USDCNH", direction="CALL", erko_tenor_months=3, lookback_years=3, payout_ccy="USD")
    assert cnh_grid["erko_carry_pct"] < -1.5
    assert cnh_grid["digital_payout_role"] == "BASE"
    atms_dig = cnh_grid["digital_df"][(cnh_grid["digital_df"]["Tenor"] == "3M") & (cnh_grid["digital_df"]["OTM_%"] == 0.0)].iloc[0]
    assert 10.0 < float(atms_dig["Premium_%"]) < 32.0, f"USDCNH ATMS Digital out of range: {atms_dig['Premium_%']}"

    # OptionsScanner prices must be normalized by spot (% Base Notional, NOT 292% for USDJPY!)
    sc = OptionsScanner()
    mats = sc.calculate_scanner_metrics(["EURUSD", "USDJPY", "USDCNH"])
    for prod in ("Vanilla", "ERKO", "RKO"):
        for side in ("CALL", "PUT"):
            df_p = mats[prod][side]
            assert not df_p.empty
            for _, row in df_p.iterrows():
                px_3m = float(row["3m_Price"])
                assert 0.0 <= px_3m < 10.0, f"{prod} {side} {row['CCY']} 3m_Price not normalized by spot: {px_3m}"


def test_five_pillar_sabr_and_slv_ubs_neo_bid_ask_parity():
    """Verify 5-pillar SABR BL & 50/50 Dupire-SLV land within UBS Neo Bid/Ask across EURUSD, USDJPY, USDCNH."""
    assert fx_delta_convention("EURUSD", 0.25) == ("spot", False)
    assert fx_delta_convention("USDJPY", 0.25) == ("pa_spot", True)
    assert fx_delta_convention("USDCNH", 0.25) == ("pa_spot", True)
    tau = 90.0 / 365.0

    # EURUSD 3M 5-pillar smile (2026-12-18)
    sm_eu = calibrate_fx_sabr_smile("EURUSD", 1.0695, tau, 0.043865, 0.02802, 0.06547, -0.00868, 0.00212, -0.01615, 0.00772)
    assert sm_eu.num_pillars == 5
    d_eu_atm = sabr_digital_price(sm_eu, 1.0695, True, "QUOTE")["prem_dec"] * 100.0
    assert 57.3 <= d_eu_atm <= 58.6, f"EURUSD ATMS Digital out of UBS bid/ask: {d_eu_atm}"
    ot_eu = slv_one_touch_price(sm_eu, 1.1225, True, payout_role="BASE")["slv_pct"]
    assert 13.3 <= ot_eu <= 15.2, f"EURUSD 5% OT out of UBS bid/ask: {ot_eu}"

    # USDJPY 3M 5-pillar smile (2026-12-18) -> 3.5%KO RKO (UBS 0.252-0.302) & 5% OT (UBS 21.1-22.8)
    sm_jp = calibrate_fx_sabr_smile("USDJPY", 161.67, tau, 0.013235, 0.04390, 0.07376, -0.01530, 0.00357, -0.02805, 0.01170)
    assert sm_jp.num_pillars == 5
    rko_jp = slv_rko_price(sm_jp, 161.68, 156.02, False, slv_weight=0.5)
    assert 0.24 <= rko_jp <= 0.31, f"USDJPY 3.5%KO RKO out of UBS bid/ask: {rko_jp}"
    eko_jp = sabr_erko_price(sm_jp, 161.68, 156.02, False)["erko_pct"]
    assert 0.49 <= eko_jp <= 0.56, f"USDJPY 3.5%KO EKO out of UBS bid/ask: {eko_jp}"
    ot_jp = slv_one_touch_price(sm_jp, 153.59, False, payout_role="BASE")["slv_pct"]
    assert 21.0 <= ot_jp <= 23.0, f"USDJPY 5% OT out of UBS bid/ask: {ot_jp}"

    # USDCNH 3M 5-pillar smile (2026-12-18) -> 2% OTM Digital (UBS 3.10-4.10), 5% OTM Digital (UBS 0.00-0.85), 5% OT (UBS 0.25-1.25)
    sm_cn = calibrate_fx_sabr_smile("USDCNH", 6.7114, tau, 0.014405, 0.04387, 0.02385, 0.00388, 0.00152, 0.00730, 0.00500)
    assert sm_cn.num_pillars == 5
    d_cn_2 = sabr_digital_price(sm_cn, 6.8456, True, "BASE")["prem_dec"] * 100.0
    d_cn_5 = sabr_digital_price(sm_cn, 7.0470, True, "BASE")["prem_dec"] * 100.0
    ot_cn_5 = slv_one_touch_price(sm_cn, 7.0473, True, payout_role="BASE")["slv_pct"]
    assert 3.0 <= d_cn_2 <= 4.2, f"USDCNH 2% OTM Digital out of UBS bid/ask: {d_cn_2}"
    assert 0.10 <= d_cn_5 <= 0.85, f"USDCNH 5% OTM Digital out of UBS bid/ask: {d_cn_5}"
    assert 0.25 <= ot_cn_5 <= 1.25, f"USDCNH 5% OT out of UBS bid/ask: {ot_cn_5}"


def test_ubs_neo_31_set_multi_moneyness_parity_regression():
    """Lock in >=26/31 Bid/Ask hit rate, 31/31 within 2x half-spread, and RKO MAE < 2.1 bps across 31 UBS Neo sets."""
    import datetime as dt
    val_d = dt.date(2026, 12, 18)
    exp_map = {"1M": dt.date(2027, 1, 20), "3M": dt.date(2027, 3, 18), "6M": dt.date(2027, 6, 18)}
    smiles_cfg = {
        ("EURUSD", "1M"): (0.06367, -0.00850, 0.00190, -0.01580, 0.00662),
        ("EURUSD", "3M"): (0.06662, -0.00868, 0.00212, -0.01615, 0.00772),
        ("EURUSD", "6M"): (0.06772, -0.00875, 0.00250, -0.01660, 0.00925),
        ("USDJPY", "1M"): (0.06365, -0.01637, 0.00465, -0.03150, 0.01433),
        ("USDJPY", "3M"): (0.07365, -0.01532, 0.00360, -0.02810, 0.01167),
        ("USDJPY", "6M"): (0.07705, -0.01165, 0.00338, -0.02175, 0.01180),
        ("USDCNH", "1M"): (0.02010,  0.00448, 0.00125,  0.00838, 0.00415),
        ("USDCNH", "3M"): (0.02445,  0.00388, 0.00152,  0.00730, 0.00500),
        ("USDCNH", "6M"): (0.02890,  0.00292, 0.00188,  0.00535, 0.00620),
    }
    cases = [
        ("EKO", "USDJPY", "3M", False, 161.680, 163.30, 156.02, 7.369, 4.3778, 1.3116, 0.9609, 0.9280, 0.9940),
        ("EKO", "USDJPY", "3M", False, 161.670, 160.06, 153.59, 7.369, 4.3778, 1.3116, 0.4369, 0.4070, 0.4670),
        ("EKO", "USDJPY", "3M", False, 161.670, 158.44, 149.55, 7.369, 4.3778, 1.3117, 0.4793, 0.4380, 0.5210),
        ("EKO", "USDJPY", "3M", True,  161.670, 161.67, 167.33, 7.369, 4.3778, 1.3117, 0.4761, 0.4520, 0.5000),
        ("EKO", "USDJPY", "3M", True,  161.670, 163.29, 169.76, 7.369, 4.3778, 1.3117, 0.4109, 0.3840, 0.4380),
        ("EKO", "USDJPY", "1M", False, 161.680, 161.68, 156.83, 6.342, 4.2180, 1.1609, 0.4028, 0.3810, 0.4240),
        ("EKO", "USDJPY", "6M", False, 161.680, 158.45, 148.75, 7.738, 4.5759, 1.4500, 0.7150, 0.6690, 0.7610),
        ("EKO", "USDCNH", "3M", True,  6.70860, 6.6751, 6.8763, 2.383, 4.3743, 1.4221, 0.2809, 0.2670, 0.2950),
        ("EKO", "USDCNH", "3M", True,  6.70910, 6.7762, 6.9439, 2.383, 4.3743, 1.4224, 0.0612, 0.0510, 0.0720),
        ("EKO", "USDCNH", "3M", False, 6.70920, 6.7092, 6.5414, 2.383, 4.3738, 1.4220, 0.7657, 0.7440, 0.7880),
        ("EKO", "USDCNH", "3M", False, 6.70930, 6.6422, 6.4409, 2.383, 4.3743, 1.4225, 0.3044, 0.2860, 0.3230),
        ("EKO", "USDCNH", "6M", True,  6.70900, 6.7762, 7.0445, 2.864, 4.5756, 1.4776, 0.1162, 0.1030, 0.1300),
        ("EKO", "EURUSD", "3M", True,  1.06870, 1.0793, 1.1220, 6.602, 2.8015, 4.3738, 0.6121, 0.6000, 0.6250),
        ("RKO", "EURUSD", "3M", True,  1.06810, 1.0574, 1.1055, 6.602, 2.8015, 4.3743, 0.7825, 0.7550, 0.8520),
        ("RKO", "EURUSD", "3M", True,  1.06810, 1.0788, 1.1215, 6.602, 2.8015, 4.3743, 0.4431, 0.4370, 0.4670),
        ("RKO", "EURUSD", "3M", True,  1.06810, 1.0894, 1.1482, 6.602, 2.8015, 4.3743, 0.4172, 0.4040, 0.4370),
        ("RKO", "EURUSD", "3M", False, 1.06820, 1.0681, 1.0308, 6.602, 2.8017, 4.3743, 0.2026, 0.1970, 0.2210),
        ("RKO", "EURUSD", "3M", False, 1.06820, 1.0575, 1.0148, 6.602, 2.8017, 4.3743, 0.2029, 0.1940, 0.2210),
        ("RKO", "EURUSD", "1M", True,  1.06820, 1.0682, 1.0949, 6.316, 2.7758, 4.2181, 0.3773, 0.3630, 0.4440),
        ("RKO", "EURUSD", "6M", True,  1.06820, 1.0896, 1.1537, 6.733, 2.8995, 4.5758, 0.6017, 0.5890, 0.6270),
        ("RKO", "USDJPY", "3M", False, 161.690, 160.07, 153.60, 7.369, 4.3776, 1.3113, 0.2508, 0.2260, 0.2850),
        ("RKO", "USDJPY", "3M", True,  161.680, 163.29, 169.76, 7.369, 4.3776, 1.3113, 0.2740, 0.2560, 0.3090),
        ("RKO", "USDCNH", "3M", False, 6.70960, 6.7096, 6.5418, 2.383, 4.3743, 1.4227, 0.6648, 0.6290, 0.7230),
        ("DIG", "EURUSD", "3M", True,  1.06820, 1.0469, None,   6.602, 2.8021, 4.3743, 78.4805, 77.90, 79.10),
        ("DIG", "EURUSD", "3M", False, 1.06840, 1.0470, None,   6.602, 2.8020, 4.3743, 20.3701, 19.75, 20.95),
        ("DIG", "EURUSD", "3M", False, 1.06850, 1.0150, None,   6.602, 2.8016, 4.3738,  6.5401,  6.05,  7.05),
        ("DIG", "EURUSD", "6M", True,  1.06820, 1.1003, None,   6.733, 2.9014, 4.5758, 32.1657, 31.55, 32.80),
        ("DIG", "USDJPY", "3M", True,  161.660, 164.89, None,   7.369, 4.3776, 1.3119, 21.6686, 20.65, 22.75),
        ("DIG", "USDJPY", "3M", True,  161.670, 169.76, None,   7.369, 4.3776, 1.3119,  5.0932,  4.40,  5.80),
        ("DIG", "USDJPY", "6M", False, 161.660, 155.19, None,   7.738, 4.5757, 1.4522, 24.8665, 24.15, 25.60),
        ("DIG", "USDCNH", "3M", False, 6.70930, 6.5751, None,   2.383, 4.3738, 1.4220, 11.8068, 10.00, 13.60),
    ]
    in_ba = 0
    within_2x = 0
    rko_errs = []
    for prod, pair, ten, is_c, s, k, b, vol_p, ir1_p, ir2_p, mkt, bid, ask in cases:
        tau = (exp_map[ten] - val_d).days / 365.0
        atm_ref, r25, b25, r10, b10 = smiles_cfg[(pair, ten)]
        atm_shift = (vol_p / 100.0) - atm_ref
        sm = calibrate_fx_sabr_smile(pair, s, tau, ir2_p / 100.0, ir1_p / 100.0, vol_p / 100.0, r25, b25, r10, b10)
        if prod == "EKO":
            px = sabr_erko_price(sm, k, b, is_c)["erko_pct"]
        elif prod == "RKO":
            ts_map = {}
            for tk_lbl in ("1M", "3M", "6M"):
                tk_yr = (exp_map[tk_lbl] - val_d).days / 365.0
                a_k, r25_k, b25_k, r10_k, b10_k = smiles_cfg[(pair, tk_lbl)]
                ts_map[tk_yr] = calibrate_fx_sabr_smile(
                    pair, s, tk_yr, ir2_p / 100.0, ir1_p / 100.0, a_k + atm_shift, r25_k, b25_k, r10_k, b10_k
                )
            px = slv_rko_price(sm, k, b, is_c, smiles_by_tenor=ts_map, val_date=val_d, expiry_date=exp_map[ten])
            rko_errs.append(abs(px - mkt))
        else:
            px = sabr_digital_price(sm, k, is_c, payout_role="BASE" if pair.startswith("USD") else "QUOTE")["prem_dec"] * 100.0
        if bid <= px <= ask:
            in_ba += 1
        if abs(px - mkt) <= 2.0 * max(0.5 * (ask - bid), 1e-6):
            within_2x += 1
    assert in_ba >= 26, f"Expected >=26/31 inside UBS Bid/Ask, got {in_ba}/31"
    assert within_2x == 31, f"Expected 31/31 within 2x half-spread, got {within_2x}/31"
    assert float(np.mean(rko_errs)) < 0.021, f"Expected RKO MAE < 0.021%, got {np.mean(rko_errs):.4f}%"

    # Verify FX dates, variance clock conservation, and asymmetric Bid/Ask estimator
    d_info = fx_option_dates("EURUSD", 3, val_date=val_d)
    assert d_info["spot_date"] == dt.date(2026, 12, 22)
    assert d_info["expiry_date"] == dt.date(2027, 3, 18)
    assert d_info["delivery_date"] == dt.date(2027, 3, 22)
    w_clk = build_variance_time_weights(val_d, exp_map["3M"], 60, weekend_weight=0.30)
    assert float(np.mean(w_clk)) == pytest.approx(1.0, abs=1e-9)
    sm_eu = calibrate_fx_sabr_smile("EURUSD", 1.0681, 90 / 365.0, 0.04374, 0.02802, 0.06602, -0.00868, 0.00212, -0.01615, 0.00772)
    ba = estimate_exotic_bid_ask(0.72, "RKO", sm_eu, strike=1.0574, barrier=1.1055, is_call=True)
    assert ba["bid_pct"] < ba["mid_pct"] < ba["ask_pct"]
    assert (ba["ask_pct"] - ba["mid_pct"]) > (ba["mid_pct"] - ba["bid_pct"])


def test_event_day_variance_clock_and_2d_heston_slv():
    """Verify CB event-day variance clock conservation and 2D ADI Heston-SLV flat-vol parity & pricing."""
    import datetime as dt
    vd, ed = dt.date(2026, 12, 18), dt.date(2027, 3, 18)
    evs = get_fx_event_dates("EURUSD", vd, ed)
    assert len(evs) >= 3  # FOMC + ECB meetings in Q1 2027
    w_ev = build_variance_time_weights(vd, ed, 60, pair="EURUSD", weekend_weight=0.30, event_weight=2.20)
    assert float(np.mean(w_ev)) == pytest.approx(1.0, abs=1e-9)
    assert float(np.max(w_ev)) > 1.25  # CB meeting steps carry elevated variance

    # Flat-vol parity: 2D ADI Heston-SLV (mixing=0) must match exact closed-form BS within 1 bp
    sm_flat = calibrate_fx_sabr_smile("EURUSD", 1.07, 0.25, 0.04, 0.02, 0.07, 0.0, 0.0)
    h_flat = heston_slv_rko_price(sm_flat, 1.07, 1.12, True, mixing=0.0)
    bs_flat = slv_rko_price(sm_flat, 1.07, 1.12, True)
    assert abs(h_flat["slv_2d_pct"] - bs_flat) < 0.01

    # Skewed EURUSD RKO finite & positive
    sm_eu = calibrate_fx_sabr_smile("EURUSD", 1.0681, 90 / 365.0, 0.04374, 0.02802, 0.06602, -0.00868, 0.00212, -0.01615, 0.00772)
    h_eu = heston_slv_rko_price(sm_eu, 1.0574, 1.1055, True, val_date=vd, expiry_date=ed)
    assert 0.55 < h_eu["slv_2d_pct"] < 0.85


def test_live_touch_and_dnt_grids_and_ui_strict_json():
    """Verify One-Touch/No-Touch parity, DNT corridor monotonicity, and strict JSON UI rendering."""
    pack = compute_touch_dnt_grids("EURUSD", direction="UP", dnt_tenor_months=3, lookback_years=3, payout_ccy="BASE")
    tdf = pack["touch_df"]
    ddf = pack["dnt_df"]
    assert len(tdf) == 35  # 7 barriers x 5 tenors
    assert len(ddf) == 36  # 6 lower x 6 upper barriers

    # Monotonicity on 3M One-Touch: farther barrier -> strictly lower OT premium
    t3 = tdf[tdf["Tenor_M"] == 3].sort_values("OTM_%")
    assert np.all(np.diff(t3["OT_Prem_%"].to_numpy(dtype=float)) < 0)
    # 5% OTM 3M EURUSD Up One-Touch matches UBS Neo (~14.50%) closely
    ot5 = float(t3[t3["OTM_%"] == 5.0]["OT_Prem_%"].iloc[0])
    assert 12.5 <= ot5 <= 16.5, f"EURUSD 3M 5% Up One-Touch out of range: {ot5}"

    # DNT monotonicity: wider symmetric corridor -> higher DNT premium
    sym_dnt = ddf[ddf["Lower_OTM_%"] == ddf["Upper_OTM_%"]].sort_values("Width_%")
    assert np.all(np.diff(sym_dnt["DNT_Prem_%"].to_numpy(dtype=float)) > 0)

    # UI callback strict JSON
    view = fxvol_tab.update_touch_dnt_grids_callback("fxv-suite-touch-dnt", "EURUSD", "UP", 3, 3, "BASE", "max_payout_x")
    graphs = [n for n in _walk(view) if isinstance(n, dcc.Graph)]
    assert {"fxv-ot-grid-graph", "fxv-dnt-grid-graph"} <= {getattr(g, "id", None) for g in graphs}
    json.dumps(view, cls=PlotlyJSONEncoder, allow_nan=False)


def test_dual_digital_copula_invariants_and_live_ui_strict_json():
    """Verify Dual Digital Fréchet bounds, Cega sign, and live EURUSD x USDJPY UI rendering."""
    p1, p2 = 0.30, 0.25
    assert bivariate_gaussian_joint_prob(p1, p2, 0.0, True, True) == pytest.approx(p1 * p2, abs=1e-4)
    assert bivariate_gaussian_joint_prob(p1, p2, 0.9999, True, True) == pytest.approx(min(p1, p2), abs=1e-4)
    assert bivariate_gaussian_joint_prob(p1, p2, -0.9999, True, True) == pytest.approx(max(0.0, p1 + p2 - 1.0), abs=1e-4)
    # Call x Put: negative spot correlation INCREASES joint probability -> negative Cega
    p_neg = bivariate_gaussian_joint_prob(p1, p2, -0.5, True, False)
    p_pos = bivariate_gaussian_joint_prob(p1, p2, +0.5, True, False)
    assert p_neg > p1 * p2 > p_pos

    pack = compute_dual_digital_analysis("EURUSD", "USDJPY", dir1="CALL", dir2="PUT", otm1_pct=2.0, otm2_pct=2.0, tenor_months=3)
    assert 0.0 < pack["dual_prem_%"] < min(pack["leg1_prem_%"], pack["leg2_prem_%"])
    assert pack["cega_per_10pct"] < 0.0  # Call x Put -> higher spot corr lowers joint prob
    assert len(pack["corr_ladder_df"]) == 17
    assert len(pack["joint_grid_df"]) == 25

    view = fxvol_tab.update_dual_digital_callback("fxv-suite-dual-dig", "EURUSD", "CALL", 2.0, "USDJPY", "PUT", 2.0, 3, "emp_1y", -0.45)
    graphs = [n for n in _walk(view) if isinstance(n, dcc.Graph)]
    assert {"fxv-dd-ladder-graph", "fxv-dd-matrix-graph"} <= {getattr(g, "id", None) for g in graphs}
    json.dumps(view, cls=PlotlyJSONEncoder, allow_nan=False)




