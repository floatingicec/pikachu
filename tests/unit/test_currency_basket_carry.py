# -*- coding: utf-8 -*-
"""Unit & live DAO verification tests for CurrencyBasketEngine forward points & CIP carry."""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pandas as pd
import plotly.utils
import pytest

from src.analytics.engines.currency_basket_engine import CurrencyBasketEngine

_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def mock_sql_engines():
    """Allow genuine read-only MariaDB queries in live currency basket verification."""
    yield


def test_cip_carry_sign_exact_math():
    """Long Basket (Long Anchor / Short Peers): F > S means negative carry; F < S means positive carry."""
    spot_usd = {"USD": 1.0, "CNY": 1.0 / 7.0, "EUR": 1.10}
    w_norm = pd.Series({"USD": 1.0})

    # Anchor (CNY) lower-yielding than USD: USDCNH 3M fwd pts = -500 pips (-0.05) -> F_CNH = 6.95
    # USD-per-CNY forward (1/6.95) > spot (1/7.00) -> basket F > 100 -> negative carry!
    fwd_low_yield = {"USD": 1.0, "CNY": 1.0 / 6.95}
    pt_neg = CurrencyBasketEngine._compute_tenor_basket_point(
        "CNY", ["USD"], w_norm, spot_usd, fwd_low_yield, "3M", 91,
    )
    assert pt_neg is not None
    assert pt_neg["forward_level"] > 100.0
    assert pt_neg["forward_points_pips"] > 0.0
    assert pt_neg["implied_carry_pa"] < -2.0

    # Anchor higher-yielding than USD: USDCNH 3M fwd pts = +500 pips (+0.05) -> F_CNH = 7.05
    # USD-per-CNY forward (1/7.05) < spot (1/7.00) -> basket F < 100 -> positive carry!
    fwd_high_yield = {"USD": 1.0, "CNY": 1.0 / 7.05}
    pt_pos = CurrencyBasketEngine._compute_tenor_basket_point(
        "CNY", ["USD"], w_norm, spot_usd, fwd_high_yield, "3M", 91,
    )
    assert pt_pos is not None
    assert pt_pos["forward_level"] < 100.0
    assert pt_pos["forward_points_pips"] < 0.0
    assert pt_pos["implied_carry_pa"] > 2.0


def test_live_basket_forward_curves_match_market_cip():
    curves = CurrencyBasketEngine.fetch_all_basket_forward_curves(
        ("CFETS", "SGD", "THB", "TWD"),
        tenors=("1M", "3M", "6M", "12M"),
    )
    assert set(curves.keys()) == {"CFETS", "SGD", "THB", "TWD"}

    ratios_12m_to_1m = []
    for bk, payload in curves.items():
        assert payload["source"] == "DAO_LIVE_FX_FWD"
        assert payload["as_of_date"] >= "2026-12-18", f"Stale as_of for {bk}: {payload['as_of_date']}"
        by_t = {r["tenor"]: r for r in payload["curve"]}
        assert set(by_t.keys()) == {"1M", "3M", "6M", "12M"}
        c1 = by_t["1M"]["implied_carry_pa"]
        c12 = by_t["12M"]["implied_carry_pa"]
        if abs(c1) > 1e-6:
            ratios_12m_to_1m.append(round(c12 / c1, 3))

    # Synthetic fx_forwards previously forced identical decay ratio (~0.79) across all 4 baskets
    assert len(set(ratios_12m_to_1m)) >= 2, f"Suspiciously identical carry decay ratios: {ratios_12m_to_1m}"

    cfets_3m = {r["tenor"]: r for r in curves["CFETS"]["curve"]}["3M"]
    assert cfets_3m["forward_level"] > 100.2
    assert cfets_3m["forward_points_pips"] > 0.0
    assert -4.0 < cfets_3m["implied_carry_pa"] < -1.5

    sgd_3m = {r["tenor"]: r for r in curves["SGD"]["curve"]}["3M"]
    assert sgd_3m["forward_level"] > 100.1
    assert sgd_3m["forward_points_pips"] > 0.0
    assert -3.0 < sgd_3m["implied_carry_pa"] < -0.8


def test_cfets_tab_forward_summary_renders_live_rows_and_metadata():
    from src.dash_app.tabs import cfets_tab

    _, _, _, rows, _ = cfets_tab.update_currency_baskets(
        1, 180, ["CFETS", "SGD", "THB", "TWD"],
        None, None, None, None,
        ["1M", "3M", "6M", "12M"], "CFETS", None,
    )
    assert len(rows) == 16
    payload = json.dumps(rows, cls=plotly.utils.PlotlyJSONEncoder, allow_nan=False)
    assert "2026-07-24" not in payload
    assert "DAO_LIVE_FX_FWD" in payload
    for r in rows:
        assert r["As-Of"] >= "2026-12-18"
        assert r["Source"] == "DAO_LIVE_FX_FWD"


def test_new_currency_basket_methods_under_50_lines():
    path = _ROOT / "src" / "analytics" / "engines" / "currency_basket_engine.py"
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    targets = {
        "_latest_finite_value",
        "_build_live_forward_snapshot",
        "_compute_tenor_basket_point",
        "_assemble_basket_curve",
        "fetch_all_basket_forward_curves",
        "fetch_basket_forward_curve",
    }
    too_long = []
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name in targets:
            span = (node.end_lineno or node.lineno) - node.lineno + 1
            if span > 50:
                too_long.append(f"{node.name} ({span}L)")
    assert not too_long, f"Functions > 50 lines: {too_long}"
