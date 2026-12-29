# -*- coding: utf-8 -*-
"""TDD tests for Unified Capability Registry, 2-step Copilot/MCP orchestration, and zero-mock engines."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from langchain_core.utils.function_calling import convert_to_openai_tool
import numpy as np
import pandas as pd
import pytest


def test_no_direct_bloomberg_or_streamlit_imports():
    """Capability registry modules and llm_tools must remain strictly DAO-first with zero Streamlit."""
    forbidden = (
        "api_bloomberg",
        "import blpapi",
        "from blpapi",
        "import xbbg",
        "from xbbg",
        "import streamlit",
        "from streamlit",
    )
    targets = list(Path("src/core/capabilities").glob("*.py")) + [Path("src/core/llm_tools.py")]
    assert Path("src/core/capabilities/registry.py").exists(), "Capability registry module not created yet"
    for path in targets:
        text = path.read_text(encoding="utf-8")
        for token in forbidden:
            assert token not in text, f"Forbidden token {token!r} found in {path}"


def test_capability_catalog_integrity():
    """Registry exposes >= 30 unique read-only capabilities across all 9 domains with valid schemas."""
    from src.core.capabilities import get_capability_registry

    reg = get_capability_registry()
    specs = reg.list_all()
    assert len(specs) >= 30
    ids = [s.capability_id for s in specs]
    assert len(ids) == len(set(ids))
    expected_domains = {
        "fx", "vol", "rates", "macro", "risk", "portfolio", "backtest", "signals", "agents"
    }
    assert expected_domains.issubset({s.domain for s in specs})
    for spec in specs:
        assert spec.read_only is True
        assert isinstance(spec.parameters, dict)
        assert spec.parameters.get("type") == "object"
        assert isinstance(spec.parameters.get("properties"), dict)
        assert callable(spec.handler)


def test_capability_discovery_ranking():
    """Keyword and domain searches rank the expected engines cleanly."""
    from src.core.capabilities import get_capability_registry

    reg = get_capability_registry()

    dnt_ids = [s.capability_id for s in reg.search("dnt barrier", limit=6)]
    assert "vol.dnt_pricer" in dnt_ids
    assert "backtest.dnt_barrier" in dnt_ids

    taylor_ids = [s.capability_id for s in reg.search("taylor rule", limit=5)]
    assert taylor_ids[0] == "macro.taylor_rule"

    rates_hits = reg.search("", domain="rates", limit=20)
    assert rates_hits and all(s.domain == "rates" for s in rates_hits)

    xva_ids = [s.capability_id for s in reg.search("xva", limit=5)]
    assert "risk.xva_profile" in xva_ids

    swap_ids = [s.capability_id for s in reg.search("swap", limit=6)]
    assert "rates.price_swap" in swap_ids


def test_capability_validation_and_unknown_id():
    """Registry validates inputs via Pydantic, supports JSON-string params, and suggests matches."""
    from src.core.capabilities import get_capability_registry

    reg = get_capability_registry()

    missing = reg.invoke("unknown.thing", {})
    assert "DataStatus.UNAVAILABLE" in missing or "Unknown capability" in missing
    assert "discover_capabilities" in missing

    bad_type = reg.invoke(
        "rates.bond_asw",
        {"bond_price": "not-a-number", "coupon": 0.04, "maturity_years": 5.0, "swap_rate": 0.042},
    )
    assert "Invalid parameters" in bad_type or "Validation" in bad_type

    json_str_out = reg.invoke(
        "rates.bond_asw",
        json.dumps({"bond_price": 98.5, "coupon": 0.04, "maturity_years": 5.0, "swap_rate": 0.042}),
    )
    assert "13.2" in json_str_out or "ASW" in json_str_out


def test_deterministic_engines_live_zero_mock():
    """All 8 deterministic engines execute live with zero mocks and return real analytics."""
    from src.core.capabilities import get_capability_registry

    reg = get_capability_registry()

    # 1. FX forward CIP
    cip = reg.invoke(
        "fx.forward_cip",
        {"pair": "USDJPY", "spot": 150.0, "r_base": 0.0025, "r_quote": 0.045, "tenor_years": 0.25},
    )
    assert "151.59" in cip
    assert "Points" in cip

    # 2. DNT pricer
    dnt = reg.invoke(
        "vol.dnt_pricer",
        {
            "spot": 1.10,
            "lower_barrier": 1.07,
            "upper_barrier": 1.13,
            "rd": 0.04,
            "rf": 0.03,
            "vol": 0.08,
            "tau": 0.25,
        },
    )
    assert "Price" in dnt or "price" in dnt
    assert "Survival" in dnt or "survival" in dnt

    # 3. Garman-Kohlhagen smile calibration
    smile = reg.invoke(
        "vol.gk_smile",
        {
            "spot": 1.10,
            "expiry_days": 90,
            "rf_rate": 0.04,
            "div_yield": 0.03,
            "atm_vol": 0.08,
            "rr25": -0.005,
            "bf25": 0.002,
        },
    )
    assert "k_25p" in smile or "25P" in smile
    assert "k_25c" in smile or "25C" in smile

    # 4. Vanilla IRS swap pricer
    swap = reg.invoke(
        "rates.price_swap",
        {"notional": 10_000_000.0, "fixed_rate": 0.04, "maturity_years": 5, "currency": "USD"},
    )
    assert "DV01" in swap or "dv01" in swap
    assert "NPV" in swap or "npv" in swap

    # 5. Swaption pricer (explicit vol_bps bypasses missing DAO vol cube)
    swaption = reg.invoke(
        "rates.price_swaption",
        {
            "notional": 10_000_000.0,
            "strike": 0.04,
            "fwd_rate": 0.04,
            "expiry_years": 1.0,
            "tenor_years": 5.0,
            "vol_bps": 85.0,
            "currency": "USD",
        },
    )
    assert "Premium" in swaption or "premium" in swaption
    assert "Vega" in swaption or "vega" in swaption

    # 6. Bond asset swap spread
    asw = reg.invoke(
        "rates.bond_asw",
        {"bond_price": 98.5, "coupon": 0.04, "maturity_years": 5.0, "swap_rate": 0.042},
    )
    assert "13.25" in asw or "13.2" in asw

    # 7. XVA profile
    xva = reg.invoke("risk.xva_profile", {"notional": 10_000_000.0, "maturity_years": 5.0})
    assert "CVA" in xva or "cva" in xva
    assert "PFE" in xva or "pfe" in xva

    # 8. Scenario stress test
    stress = reg.invoke(
        "risk.scenario_stress",
        {
            "name": "Long USDJPY",
            "instrument": "USDJPY",
            "asset_class": "fx",
            "direction": 1.0,
            "notional": 10_000_000.0,
        },
    )
    assert "Global Recession" in stress
    assert "Expected P&L" in stress or "expected_pnl" in stress


def test_build_scenario_tool_uses_predefined_scenarios_no_streamlit():
    """Legacy build_scenario tool works headless without Streamlit using PREDEFINED_SCENARIOS."""
    from src.core.llm_tools import get_registry

    tool = get_registry().get("build_scenario")
    assert tool is not None
    out = tool.handler({"scenario_name": "Recession"})
    assert "Global Recession" in out
    assert "0.25" in out or "25%" in out
    assert "SPX" in out


def _make_synthetic_market_df(symbols: list[str], n: int = 120) -> pd.DataFrame:
    rng = np.random.default_rng(42)
    idx = pd.date_range("2025-01-01", periods=n, freq="B")
    arrays = []
    data = {}
    for i, sym in enumerate(symbols):
        base = 100.0 + i * 10.0
        prices = base * np.exp(np.cumsum(rng.normal(0.0002, 0.01, size=n)))
        arrays.append((sym, "close_price"))
        data[(sym, "close_price")] = prices
    df = pd.DataFrame(data, index=idx)
    df.columns = pd.MultiIndex.from_tuples(arrays)
    return df


def test_dao_backed_capabilities_and_fail_closed(monkeypatch):
    """DAO-backed capabilities succeed on valid DAO frames and fail closed on unavailable data."""
    from src.analytics.engines.fx_carry_engine import FXCarryEngine
    from src.core.capabilities import get_capability_registry
    from src.data import unified_dao
    from src.data.access.types import DataUnavailableError

    reg = get_capability_registry()

    # fx.carry_model: valid vs empty
    sample_carry = pd.DataFrame([
        {"pair": "USDJPY", "carry_ann_pct": 4.2, "vol_ann_pct": 9.8, "carry_vol_ratio": 0.43}
    ])
    monkeypatch.setattr(FXCarryEngine, "fetch_latest_fx_carry", staticmethod(lambda lookback_days=365: sample_carry))
    assert "USDJPY" in reg.invoke("fx.carry_model", {"lookback_days": 90})

    monkeypatch.setattr(FXCarryEngine, "fetch_latest_fx_carry", staticmethod(lambda lookback_days=365: pd.DataFrame()))
    assert "DataStatus.UNAVAILABLE" in reg.invoke("fx.carry_model", {"lookback_days": 90})

    # Market-history backed: signals.vecm_cointegration, risk.monte_carlo, vol.hmm_regime
    mi_df = _make_synthetic_market_df(["USDKRW", "USDTWD"], n=150)

    def _ok_history(symbols, start_date=None, end_date=None, fields=None, allow_ingest=True):
        return SimpleNamespace(data=mi_df, require_usable=lambda: mi_df)

    monkeypatch.setattr(type(unified_dao.market), "ensure_history", lambda self, *a, **kw: _ok_history(*a, **kw))

    vecm_out = reg.invoke("signals.vecm_cointegration", {"leg1": "USDKRW", "leg2": "USDTWD", "days": 200})
    assert "USDKRW" in vecm_out and "USDTWD" in vecm_out

    mc_out = reg.invoke("risk.monte_carlo", {"tickers": ["USDKRW", "USDTWD"], "n_simulations": 200, "time_horizon": 20})
    assert "VaR" in mc_out or "var" in mc_out or "Expected" in mc_out or "mean" in mc_out

    hmm_out = reg.invoke("vol.hmm_regime", {"symbol": "USDKRW", "days": 200})
    assert "Regime" in hmm_out or "regime" in hmm_out

    # Fail-closed when DAO raises DataUnavailableError
    def _unavail_history(*a, **kw):
        raise DataUnavailableError(["No series in DAO"])

    monkeypatch.setattr(type(unified_dao.market), "ensure_history", lambda self, *a, **kw: _unavail_history(*a, **kw))
    assert "DataStatus.UNAVAILABLE" in reg.invoke("signals.vecm_cointegration", {"leg1": "USDKRW", "leg2": "USDTWD"})
    assert "DataStatus.UNAVAILABLE" in reg.invoke("risk.monte_carlo", {"tickers": ["USDKRW"]})
    assert "DataStatus.UNAVAILABLE" in reg.invoke("vol.hmm_regime", {"symbol": "USDKRW"})

    # rates.price_swaption without vol_bps must fail closed when DAO vol cube is absent
    def _missing_dataset(self, *a, **kw):
        raise DataUnavailableError(["Swaption vol cube missing"])

    monkeypatch.setattr(type(unified_dao.datasets), "load", _missing_dataset)
    swn_fail = reg.invoke(
        "rates.price_swaption",
        {"notional": 10_000_000.0, "strike": 0.04, "fwd_rate": 0.04, "expiry_years": 1.0, "tenor_years": 5.0},
    )
    assert "DataStatus.UNAVAILABLE" in swn_fail


def test_copilot_and_mcp_expose_dynamic_orchestration():
    """Copilot and PikachuMCPServer expose typed discover_capabilities/invoke_capability and catalog resource."""
    from src.core.copilot_graph import build_copilot_tools
    from src.gateway.mcp_server import PikachuMCPServer

    lc_tools = {t.name: t for t in build_copilot_tools(include_mcp=False)}
    assert "discover_capabilities" in lc_tools
    assert "invoke_capability" in lc_tools

    for name in ("discover_capabilities", "invoke_capability"):
        schema = convert_to_openai_tool(lc_tools[name])["function"]["parameters"]
        assert "kwargs" not in schema.get("properties", {})

    srv = PikachuMCPServer()
    mcp_tools = {t["name"] for t in srv.handle_request({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})["result"]["tools"]}
    assert "discover_capabilities" in mcp_tools
    assert "invoke_capability" in mcp_tools

    call_resp = srv.handle_request({
        "jsonrpc": "2.0",
        "id": 2,
        "method": "tools/call",
        "params": {
            "name": "invoke_capability",
            "arguments": {
                "capability_id": "rates.bond_asw",
                "params": {"bond_price": 98.5, "coupon": 0.04, "maturity_years": 5.0, "swap_rate": 0.042},
            },
        },
    })
    assert call_resp["result"]["isError"] is False
    assert "13.2" in call_resp["result"]["content"][0]["text"]

    cat_resp = srv.handle_request({
        "jsonrpc": "2.0",
        "id": 3,
        "method": "resources/read",
        "params": {"uri": "pikachu://capabilities/catalog"},
    })
    payload = json.loads(cat_resp["result"]["contents"][0]["text"])
    assert isinstance(payload, list) and len(payload) >= 30
