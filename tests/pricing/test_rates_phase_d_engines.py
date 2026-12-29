# -*- coding: utf-8 -*-
"""Wave 2 Phase D engines test suite.

Covers:
  * src.pricing.rates.irs_xva_engine
  * src.pricing.rates.bachelier_vol_cube
  * Live DB-only smoke check on USD-OIS (zero Bloomberg/Wind quota calls)
  * AST guard enforcing <= 50 lines per function/method in both new modules.
"""

from __future__ import annotations

import ast
import datetime as dt
import math
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import numpy as np
import pandas as pd
import pytest

from src.data.access.types import DataStatus
import src.pricing.rates.bachelier_vol_cube as bvc
import src.pricing.rates.irs_xva_engine as xva
from src.pricing.rates.bachelier_vol_cube import (
    STANDARD_EXPIRIES,
    STANDARD_TENORS,
    bachelier_swaption_price_and_greeks,
    build_bachelier_vol_cube,
)
from src.pricing.rates.irs_xva_engine import (
    HAZARD_RATE_FLOOR,
    compute_irs_xva_profile,
    compute_realized_normal_vol_from_history,
    load_irs_curve_inputs,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
NEW_MODULES = [
    REPO_ROOT / "src" / "pricing" / "rates" / "irs_xva_engine.py",
    REPO_ROOT / "src" / "pricing" / "rates" / "bachelier_vol_cube.py",
]

FLAT_CURVE = {"3M": 4.5, "6M": 4.5, "1Y": 4.5, "2Y": 4.5, "5Y": 4.5, "10Y": 4.5, "30Y": 4.5}


# ---------------------------------------------------------------------------
# 1. IRS XVA Engine
# ---------------------------------------------------------------------------


def test_irs_xva_humped_pfe_interior_peak_and_terminal_zero() -> None:
    res = compute_irs_xva_profile(
        notional=10_000_000.0,
        tenor_years=5.0,
        par_rate_pct=4.5,
        fixed_rate_pct=4.5,
        normal_vol_bps=75.0,
        cpty_cds_bps=120.0,
        own_cds_bps=60.0,
        funding_spread_bps=80.0,
        discount_curve=FLAT_CURVE,
        n_steps=20,
    )
    assert res["status"] == DataStatus.VALID.value
    assert res["initial_mtm_usd"] == pytest.approx(0.0, abs=1e-6)
    assert 0.0 < res["peak_pfe_tenor_years"] < 5.0
    assert res["peak_pfe_95"] > 0.0
    assert res["peak_pfe_99"] > res["peak_pfe_95"]
    assert res["ee"][-1] == pytest.approx(0.0, abs=1e-9)
    assert res["ene"][-1] == pytest.approx(0.0, abs=1e-9)
    assert res["pfe_95"][-1] == pytest.approx(0.0, abs=1e-9)
    assert res["pfe_99"][-1] == pytest.approx(0.0, abs=1e-9)
    assert res["annuity_profile"][-1] == pytest.approx(0.0, abs=1e-9)
    assert len(res["profile"]) == 20
    assert {"tenor_years", "annuity", "ee_usd", "ene_usd", "pfe_95_usd", "pfe_99_usd"} <= set(res["profile"][0].keys())


def test_irs_xva_bilateral_charges_sign_symmetry_and_bps_math() -> None:
    payer = compute_irs_xva_profile(
        notional=10_000_000.0,
        tenor_years=5.0,
        par_rate_pct=4.5,
        fixed_rate_pct=4.0,
        is_payer=True,
        normal_vol_bps=70.0,
        cpty_cds_bps=150.0,
        own_cds_bps=50.0,
        funding_spread_bps=60.0,
        discount_curve=FLAT_CURVE,
    )
    receiver = compute_irs_xva_profile(
        notional=10_000_000.0,
        tenor_years=5.0,
        par_rate_pct=4.5,
        fixed_rate_pct=4.0,
        is_payer=False,
        normal_vol_bps=70.0,
        cpty_cds_bps=150.0,
        own_cds_bps=50.0,
        funding_spread_bps=60.0,
        discount_curve=FLAT_CURVE,
    )
    assert payer["cva_usd"] > 0.0
    assert payer["dva_usd"] > 0.0
    assert payer["fva_usd"] > 0.0  # ITM payer => EE > ENE => funding cost
    assert receiver["fva_usd"] < 0.0  # OTM receiver => ENE > EE => funding benefit
    assert payer["initial_mtm_usd"] == pytest.approx(-receiver["initial_mtm_usd"], abs=1e-2)
    assert payer["epe_usd"] == pytest.approx(receiver["ene_usd"], rel=1e-6)
    assert payer["net_cva_usd"] == pytest.approx(payer["cva_usd"] - payer["dva_usd"], abs=0.02)
    assert payer["total_xva_usd"] == pytest.approx(payer["cva_usd"] - payer["dva_usd"] + payer["fva_usd"], abs=0.02)

    denom = abs(payer["notional"]) * payer["annuity_0"]
    assert payer["cva_bps"] == pytest.approx((payer["cva_usd"] / denom) * 10000.0, abs=0.01)
    assert payer["dva_bps"] == pytest.approx((payer["dva_usd"] / denom) * 10000.0, abs=0.01)
    assert payer["fva_bps"] == pytest.approx((payer["fva_usd"] / denom) * 10000.0, abs=0.01)
    assert payer["total_xva_bps"] == pytest.approx((payer["total_xva_usd"] / denom) * 10000.0, abs=0.01)


def test_irs_xva_csa_reduces_exposure_and_hazard_floor_enforced() -> None:
    uncoll = compute_irs_xva_profile(
        notional=10_000_000.0, tenor_years=5.0, par_rate_pct=4.5, fixed_rate_pct=3.8,
        normal_vol_bps=80.0, cpty_cds_bps=0.0, own_cds_bps=0.0,
        csa_threshold=None, discount_curve=FLAT_CURVE,
    )
    csa = compute_irs_xva_profile(
        notional=10_000_000.0, tenor_years=5.0, par_rate_pct=4.5, fixed_rate_pct=3.8,
        normal_vol_bps=80.0, cpty_cds_bps=0.0, own_cds_bps=0.0,
        csa_threshold=0.0, mpor_days=10, discount_curve=FLAT_CURVE,
    )
    assert uncoll["hazard_rate_cpty"] >= HAZARD_RATE_FLOOR
    assert uncoll["hazard_rate_own"] >= HAZARD_RATE_FLOOR
    assert csa["peak_pfe_95"] < uncoll["peak_pfe_95"]
    assert csa["epe_usd"] < uncoll["epe_usd"]
    assert csa["cva_usd"] < uncoll["cva_usd"]


def test_irs_xva_fail_closed_unavailable_when_curve_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        xva,
        "load_irs_curve_inputs",
        lambda *_a, **_kw: {"status": DataStatus.UNAVAILABLE.value, "curve_key": "MISSING", "error": "no data"},
    )
    res = compute_irs_xva_profile(curve_key="MISSING")
    assert res["status"] == DataStatus.UNAVAILABLE.value
    assert "error" in res

    res_no_vol = compute_irs_xva_profile(par_rate_pct=4.5, curve_key="MISSING")
    assert res_no_vol["status"] == DataStatus.UNAVAILABLE.value


def test_realized_normal_vol_filters_stale_gaps() -> None:
    base = dt.date(2026, 5, 1)
    rows = []
    rate = 4.50
    for i in range(25):
        step = 0.02 if i % 2 == 0 else -0.02  # +/- 2 bps daily move
        rate += step
        rows.append({"as_of_date": base + dt.timedelta(days=i), "tenor_rates": {"5Y": rate}})
    # Inject a 150-day stale gap with a huge +200 bps jump that must be excluded
    rows.append({"as_of_date": base + dt.timedelta(days=175), "tenor_rates": {"5Y": rate + 2.00}})
    df = pd.DataFrame(rows)
    vol_bps, n_obs = compute_realized_normal_vol_from_history(df, 5.0, window=60, max_gap_days=10)
    assert n_obs == 24
    assert vol_bps is not None
    assert vol_bps == pytest.approx(2.0 * math.sqrt(252.0), rel=0.05)


# ---------------------------------------------------------------------------
# 2. Bachelier Vol Cube Engine
# ---------------------------------------------------------------------------


def test_bachelier_pricing_parity_straddle_and_greeks() -> None:
    payer = bachelier_swaption_price_and_greeks(4.60, 4.35, 1.0, 10.0, 80.0, notional=10_000_000.0, is_payer=True)
    rec = bachelier_swaption_price_and_greeks(4.60, 4.35, 1.0, 10.0, 80.0, notional=10_000_000.0, is_payer=False)
    parity_lhs = payer["price_usd"] - rec["price_usd"]
    parity_rhs = 10_000_000.0 * payer["annuity"] * ((4.60 - 4.35) / 100.0)
    assert parity_lhs == pytest.approx(parity_rhs, abs=1.0)
    assert payer["vega_per_bp_usd"] > 0.0
    assert payer["theta_per_day_usd"] < 0.0
    assert payer["delta"] == pytest.approx(1.0 + rec["delta"], abs=1e-5)

    atm = bachelier_swaption_price_and_greeks(4.50, 4.50, 2.0, 5.0, 75.0, notional=10_000_000.0, is_payer=True)
    expected_exp_be = math.sqrt(2.0 / math.pi) * 75.0 * math.sqrt(2.0)
    assert atm["expiry_breakeven_bps"] == pytest.approx(expected_exp_be, abs=0.05)
    assert atm["daily_breakeven_bps"] == pytest.approx(75.0 / math.sqrt(252.0), abs=0.05)
    assert atm["atm_straddle_usd"] == pytest.approx(2.0 * atm["price_usd"], abs=1.0)


def test_vol_cube_honest_degraded_provenance_and_sabr_rmse(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_dates = [dt.date(2026, 7, 15) - dt.timedelta(days=i) for i in range(40)]
    monkeypatch.setattr(
        bvc,
        "_load_live_curve_snapshot",
        lambda _k: (fake_dates, np.array([0.25, 2.0, 5.0, 10.0, 30.0]), np.array([4.3, 4.6, 4.45, 4.5, 4.63]), None),
    )
    monkeypatch.setattr(bvc, "_load_dao_vol_cube", lambda: None)
    monkeypatch.setattr(bvc, "_fetch_move_regime_db_only", lambda: {"available": False, "source": "DB_ONLY"})

    # 1. Explicit desk quote calibration => DEGRADED
    desk = build_bachelier_vol_cube(
        curve_key="USD-OIS", selected_expiry="1Y", selected_tenor="10Y",
        atm_vol_override_bps=82.5, rr_25_bps=-1.5, bf_25_bps=4.0,
    )
    assert desk["status"] == DataStatus.DEGRADED.value
    assert desk["cube_source"] == "DESK_QUOTE_CALIBRATION"
    assert desk["atm_vol_matrix_bps"]["1Y"]["10Y"] == pytest.approx(82.5, abs=0.01)
    assert desk["sabr_params"]["rmse_bps"] < 0.5
    assert "smile_records" in desk["smile_analytics"]
    assert len(desk["smile_analytics"]["smile_records"]) > 0

    # 2. Realized vol proxy => DEGRADED
    hist_rows = [
        {"as_of_date": d, "tenor_rates": {t: 4.5 + 0.015 * ((idx % 3) - 1) for t in ("2Y", "5Y", "10Y", "30Y")}}
        for idx, d in enumerate(reversed(fake_dates))
    ]
    monkeypatch.setattr(bvc, "_fetch_gap_safe_history", lambda *_a, **_kw: pd.DataFrame(hist_rows))
    proxy = build_bachelier_vol_cube(curve_key="USD-OIS", selected_expiry="1Y", selected_tenor="10Y")
    assert proxy["status"] == DataStatus.DEGRADED.value
    assert proxy["cube_source"] == "REALIZED_NORMAL_VOL_PROXY"
    assert proxy["sabr_params"]["rmse_bps"] < 0.5

    # 3. Valid live DAO market cube => VALID
    rows = [{"Expiry": e, "Tenor": t, "NormalVol_bps": 75.0} for e in STANDARD_EXPIRIES for t in STANDARD_TENORS]
    monkeypatch.setattr(bvc, "_load_dao_vol_cube", lambda: pd.DataFrame(rows))
    live = build_bachelier_vol_cube(curve_key="USD-OIS")
    assert live["status"] == DataStatus.VALID.value
    assert live["cube_source"] == "DAO_MARKET_VOL_CUBE"


def test_vol_cube_unavailable_when_curve_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bvc, "_load_live_curve_snapshot", lambda _k: (None, None, None, "curve missing"))
    res = build_bachelier_vol_cube(curve_key="NO-SUCH-CURVE")
    assert res["status"] == DataStatus.UNAVAILABLE.value
    assert res["cube_source"] == "UNAVAILABLE"


# ---------------------------------------------------------------------------
# 3. Live DB-only smoke test (USD-OIS; zero Bloomberg/Wind calls)
# ---------------------------------------------------------------------------


def test_live_db_smoke_usd_ois() -> None:
    inputs = load_irs_curve_inputs("USD-OIS", tenor_years=5.0)
    if inputs["status"] == DataStatus.UNAVAILABLE.value:
        pytest.skip(f"USD-OIS curve unavailable in local DB: {inputs.get('error')}")
    assert inputs["par_rate_pct"] > 0.0
    assert inputs["realized_normal_vol_bps"] is not None
    assert 10.0 < inputs["realized_normal_vol_bps"] < 250.0

    xva_res = compute_irs_xva_profile(curve_key="USD-OIS", tenor_years=5.0, notional=10_000_000.0)
    assert xva_res["status"] == DataStatus.VALID.value
    assert 0.0 < xva_res["peak_pfe_tenor_years"] < 5.0
    assert xva_res["ee"][-1] == pytest.approx(0.0, abs=1e-9)

    cube = build_bachelier_vol_cube(curve_key="USD-OIS", selected_expiry="1Y", selected_tenor="10Y")
    assert cube["status"] in {DataStatus.VALID.value, DataStatus.DEGRADED.value}
    assert cube["sabr_params"]["rmse_bps"] < 0.5
    assert cube["move_regime"].get("source") == "DB_ONLY"


# ---------------------------------------------------------------------------
# 4. AST length guard (<= 50 lines per function/method)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("module_path", NEW_MODULES, ids=lambda p: p.name)
def test_all_functions_within_50_lines(module_path: Path) -> None:
    assert module_path.exists(), f"Missing module: {module_path}"
    tree = ast.parse(module_path.read_text(encoding="utf-8"), filename=str(module_path))
    offenders = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            length = (node.end_lineno or node.lineno) - node.lineno + 1
            if length > 50:
                offenders.append(f"{node.name}: {length} lines (L{node.lineno}-L{node.end_lineno})")
    assert not offenders, f"Functions exceeding 50 lines in {module_path.name}: {offenders}"
