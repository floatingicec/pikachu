"""Unit & live smoke tests for PBOC Parity Predictor DAO defaults and bfix_tab wiring."""

from __future__ import annotations

import json
import math
import subprocess
import sys
import time
from types import SimpleNamespace

import pandas as pd
from plotly.utils import PlotlyJSONEncoder
import pytest

from src.dash_app.tabs import bfix_tab
from src.pricing.bfix_engine import load_pboc_parity_defaults


def _make_stub_dao(rows: list[dict]):
    df = pd.DataFrame(rows) if rows else pd.DataFrame(columns=["trade_date", "symbol", "close_price"])

    class _Market:
        def history(self, symbols=None, start=None, end=None, fields=None, **kwargs):
            if df.empty:
                out = df.copy()
            else:
                sym_set = set(symbols or ())
                out = df[df["symbol"].isin(sym_set)].copy() if sym_set else df.copy()
            return SimpleNamespace(data=out, status=SimpleNamespace(value="VALID" if not out.empty else "UNAVAILABLE"))

    return SimpleNamespace(market=_Market())


def test_cfets_basket_quote_convention_sign_math():
    """USD strengthening (EUR/USD down, USD/JPY up) must raise cfets_stable above prev_mid; USD weakening lowers it."""
    # USD strengthening by 1%: EUR/USD drops 1% (1.10 -> 1.089), USD/JPY rises 1% (150.0 -> 151.5)
    # Include FCCNYFIX Index with a distinct survey price to prove real mid strictly uses CNYMUSD Index.
    rows_strong_usd = [
        {"trade_date": "2026-12-10", "symbol": "CNY F043 Curncy", "close_price": 6.6950},
        {"trade_date": "2026-12-10", "symbol": "CNYMUSD Index", "close_price": 6.6900},
        {"trade_date": "2026-12-10", "symbol": "FCCNYFIX Index", "close_price": 6.7200},
        {"trade_date": "2026-12-11", "symbol": "CNYMUSD Index", "close_price": 6.7050},
        {"trade_date": "2026-12-11", "symbol": "FCCNYFIX Index", "close_price": 6.7300},
        {"trade_date": "2026-12-11", "symbol": "EUR F043 Curncy", "close_price": 1.1000},
        {"trade_date": "2026-12-11", "symbol": "EUR F193 Curncy", "close_price": 1.0890},
        {"trade_date": "2026-12-11", "symbol": "JPY F043 Curncy", "close_price": 150.00},
        {"trade_date": "2026-12-11", "symbol": "JPY F193 Curncy", "close_price": 151.50},
    ]
    res_up = load_pboc_parity_defaults(target_date="2026-12-11", data_access=_make_stub_dao(rows_strong_usd))
    assert res_up["status"] in {"VALID", "DEGRADED"}
    assert res_up["prev_close"] == pytest.approx(6.6950)
    assert res_up["prev_mid"] == pytest.approx(6.6900)
    assert res_up["target_parity"] == pytest.approx(6.7050)
    assert res_up["survey_mid"] == pytest.approx(6.7300)
    assert "CNYMUSD Index" in res_up["sources"]["prev_mid"]
    assert "CNYMUSD Index" in res_up["sources"]["target_parity"]
    assert res_up["cfets_stable"] > res_up["prev_mid"]
    assert res_up["basket_move_bps"] > 0.0

    # USD weakening by 1%: EUR/USD rises 1% (1.10 -> 1.111), USD/JPY drops 1% (150.0 -> 148.5)
    rows_weak_usd = [
        {"trade_date": "2026-12-10", "symbol": "CNY F043 Curncy", "close_price": 6.6950},
        {"trade_date": "2026-12-10", "symbol": "CNYMUSD Index", "close_price": 6.6900},
        {"trade_date": "2026-12-11", "symbol": "CNYMUSD Index", "close_price": 6.6750},
        {"trade_date": "2026-12-11", "symbol": "EUR F043 Curncy", "close_price": 1.1000},
        {"trade_date": "2026-12-11", "symbol": "EUR F193 Curncy", "close_price": 1.1110},
        {"trade_date": "2026-12-11", "symbol": "JPY F043 Curncy", "close_price": 150.00},
        {"trade_date": "2026-12-11", "symbol": "JPY F193 Curncy", "close_price": 148.50},
    ]
    res_dn = load_pboc_parity_defaults(target_date="2026-12-11", data_access=_make_stub_dao(rows_weak_usd))
    assert res_dn["status"] in {"VALID", "DEGRADED"}
    assert res_dn["cfets_stable"] < res_dn["prev_mid"]
    assert res_dn["basket_move_bps"] < 0.0


def test_empty_dao_fails_closed_zero_mock(monkeypatch):
    """Empty DAO must return status='UNAVAILABLE' and None inputs (never hardcoded 7.2000)."""
    empty_res = load_pboc_parity_defaults(target_date="2026-12-11", data_access=_make_stub_dao([]))
    assert empty_res["status"] == "UNAVAILABLE"
    for field in ("prev_close", "prev_mid", "cfets_stable", "target_parity"):
        assert empty_res[field] is None

    monkeypatch.setattr(bfix_tab, "load_pboc_parity_defaults", lambda target_date=None: empty_res)
    pc, pm, cf, tp, prov = bfix_tab.populate_parity_dao_defaults(None, None, "2026-12-11")
    assert (pc, pm, cf, tp) == (None, None, None, None)
    prov_json = json.dumps(prov, cls=PlotlyJSONEncoder, allow_nan=False)
    assert "DataStatus.UNAVAILABLE" in prov_json
    assert "7.2000" not in prov_json

    pred = bfix_tab.run_parity_prediction(None, "OPEN", pc, pm, cf, 1.0, 1.0, 1.0, tp)
    assert pred[:4] == ("---", "---", "---", "---")


def test_bfix_tab_layout_fast_and_zero_hardcoded_defaults(monkeypatch):
    """bfix_tab.layout() must execute < 100ms, contain zero hardcoded 7.2000/7.1500/7.1600/7.1850, and serialize strictly."""
    monkeypatch.setattr(bfix_tab, "get_latest_bfix_date", lambda: "2026-12-11")
    t0 = time.perf_counter()
    lay = bfix_tab.layout()
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert elapsed_ms < 100.0, f"bfix_tab.layout() took {elapsed_ms:.1f} ms (>= 100 ms)"

    payload = json.dumps(lay, cls=PlotlyJSONEncoder, allow_nan=False)
    for forbidden in ("7.2000", "7.1500", "7.1600", "7.1850"):
        assert forbidden not in payload, f"Hardcoded default {forbidden} still present in bfix_tab.layout()"
    assert "bfix-dao-provenance" in payload
    assert "bfix-load-defaults-btn" in payload


def test_live_mariadb_bfix_dao_defaults_and_parity_smoke():
    """Live end-to-end smoke check in a clean process against MariaDB DAO + bfix_tab callbacks."""
    code = r"""
import json, math, time
from plotly.utils import PlotlyJSONEncoder
from src.pricing.bfix_engine import load_pboc_parity_defaults
from src.dash_app.tabs import bfix_tab

t0 = time.perf_counter()
lay = bfix_tab.layout()
lay_ms = (time.perf_counter() - t0) * 1000.0
assert lay_ms < 200.0, f"layout took {lay_ms:.1f}ms"
lay_json = json.dumps(lay, cls=PlotlyJSONEncoder, allow_nan=False)
for forbidden in ("7.2000", "7.1500", "7.1600", "7.1850"):
    assert forbidden not in lay_json, forbidden

defaults = load_pboc_parity_defaults()
assert defaults["status"] == "VALID", defaults
assert defaults["as_of_date"] >= "2026-12-11", defaults
assert float(defaults["basket_coverage"]) >= 0.9, defaults
for field in ("prev_close", "prev_mid", "cfets_stable", "target_parity"):
    val = float(defaults[field])
    assert math.isfinite(val) and 5.0 < val < 8.5, (field, val)
    assert not math.isclose(val, 7.2000, abs_tol=1e-4)

pc, pm, cf, tp, prov = bfix_tab.populate_parity_dao_defaults(None, None, None)
assert pc == defaults["prev_close"] and pm == defaults["prev_mid"]
assert cf == defaults["cfets_stable"] and tp == defaults["target_parity"]
prov_json = json.dumps(prov, cls=PlotlyJSONEncoder, allow_nan=False)
assert "DAO Defaults" in prov_json and defaults["as_of_date"] in prov_json

parity_s, mkt_s, bsk_s, ccf_s, note_s = bfix_tab.run_parity_prediction(
    None, "OPEN", pc, pm, cf, 1.0, 1.0, 1.0, tp
)
assert float(parity_s) > 5.0 and "bps" in mkt_s and "bps" in bsk_s and "bps" in ccf_s
print("LIVE_BFIX_OK=" + json.dumps({
    "layout_ms": round(lay_ms, 2),
    "as_of_date": defaults["as_of_date"],
    "prev_close": pc,
    "prev_mid": pm,
    "cfets_stable": cf,
    "target_parity": tp,
    "basket_move_bps": defaults["basket_move_bps"],
    "basket_coverage": defaults["basket_coverage"],
    "predicted_parity": parity_s,
    "market_factor": mkt_s,
    "basket_factor": bsk_s,
    "implied_ccf": ccf_s,
    "status": defaults["status"],
}))
"""
    proc = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert proc.returncode == 0, f"Live BFIX DAO smoke failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    assert "LIVE_BFIX_OK=" in proc.stdout
