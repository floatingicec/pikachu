"""Tests for MARFA-derived DataHub computed object mappings."""

import json
import re
from pathlib import Path
import pytest
import pandas as pd
from src.data.computed_registry import ComputedRegistry, ComputedDef, _eval_formula


# ============================================================================
# ComputedRegistry Tests
# ============================================================================

@pytest.fixture
def registry():
    return ComputedRegistry("config/data/computed_instruments.json")


def test_registry_loads_all_instruments(registry):
    assert len(registry.names) >= 50, f"Expected 50+, got {len(registry.names)}"


def test_registry_has_curve_spreads(registry):
    assert "US 2s10s" in registry.names
    assert "DE 2s10s" in registry.names
    assert "JP 2s10s" in registry.names
    # Source-derived from markdown/BNP_MarFA Macro.md DM Rates curve pages.
    assert "GBP 2s10s" in registry.names
    assert "EUR 2s10s" in registry.names
    assert "France 10s30s" in registry.names
    assert "Italy 10s30s" in registry.names
    assert "Sweden 2s10s" in registry.names
    assert "Australia 2s10s" in registry.names
    assert "JPY 10s30s" in registry.names
    assert "USD 2s10s" in registry.names


def test_registry_has_butterflies(registry):
    assert "US 2s5s10s Butterfly" in registry.names
    assert "DE 5s10s30s Butterfly" in registry.names
    assert "GBP 2s5s10s Butterfly" in registry.names
    assert "EUR 5s10s30s Butterfly" in registry.names
    assert "USD 5s10s30s Butterfly" in registry.names


def test_registry_has_cross_rates(registry):
    assert "EURPLN" in registry.names
    assert "EURAUD" in registry.names
    assert "AUDJPY" in registry.names


def test_registry_has_real_yields(registry):
    assert "US 10y Real Yield" in registry.names
    assert "DE 10y Real Yield" in registry.names
    assert "USD 5y5y Real Yield" in registry.names


def test_registry_has_benchmark_spreads(registry):
    assert "Bono-Bund" in registry.names
    assert "UST-Bund" in registry.names


def test_registry_has_asw(registry):
    assert "US 2y ASW" in registry.names
    assert "US 5y ASW" in registry.names


def test_registry_has_credit_oas(registry):
    assert "US IG OAS" in registry.names
    assert "US HY OAS" in registry.names
    assert "EM Credit OAS" in registry.names


def test_registry_has_commodity_ratios(registry):
    assert "Gold/Silver Ratio" in registry.names
    assert "Brent/WTI Spread" in registry.names


def test_registry_by_type(registry):
    curve = registry.by_type("curve_spread")
    assert len(curve) >= 10
    fly = registry.by_type("butterfly")
    assert len(fly) >= 6
    cross = registry.by_type("cross_rate")
    assert len(cross) >= 5


def test_registry_get_unknown(registry):
    with pytest.raises(KeyError):
        registry.get("NonExistent")


def test_computed_def_curve_spread():
    d = ComputedDef(
        output_name="US 2s10s",
        type="curve_spread",
        currency="USD",
        tenor1="2Y",
        tenor2="10Y",
        unit="bp",
    )
    assert d.type == "curve_spread"
    assert d.currency == "USD"


def test_computed_def_ticker():
    d = ComputedDef(
        output_name="US 10y Real Yield",
        type="ticker_spread",
        formula="${USGG10YR Index} - ${USGGBE10 Index}",
        unit="bp",
    )
    assert d.formula is not None


def test_eval_formula_simple():
    data = {"A": pd.Series([10.0, 20.0]), "B": pd.Series([3.0, 5.0])}
    result = _eval_formula("${A} - ${B}", data)
    assert abs(result.iloc[0] - 7.0) < 0.001
    assert abs(result.iloc[1] - 15.0) < 0.001


def test_eval_formula_multiplication():
    data = {"EURUSD": pd.Series([1.14]), "USDPLN": pd.Series([3.85])}
    result = _eval_formula("${EURUSD} * ${USDPLN}", data)
    assert abs(result.iloc[0] - 4.389) < 0.001


def test_eval_formula_division():
    data = {"EURUSD": pd.Series([1.14]), "AUDUSD": pd.Series([0.69])}
    result = _eval_formula("${EURUSD} / ${AUDUSD}", data)
    assert abs(result.iloc[0] - 1.652) < 0.01


def test_bp_formula_resolution_scales_percent_points_to_bp():
    class FakeHub:
        def get_bulk(self, tickers):
            return {
                "LONG Index": pd.DataFrame({"close_price": [4.377]}),
                "SHORT Index": pd.DataFrame({"close_price": [4.101]}),
            }

    reg = ComputedRegistry("config/data/computed_instruments.json")
    reg._defs["Example 2s10s"] = ComputedDef(
        output_name="Example 2s10s",
        type="ticker_spread",
        formula="${LONG Index} - ${SHORT Index}",
        unit="bp",
    )
    result = reg.resolve("Example 2s10s", FakeHub())
    assert abs(result.iloc[0] - 27.6) < 0.001


def test_formula_tickers_are_registered_and_in_flat_universes(registry):
    with open("json/instrument_master.json") as f:
        master = json.load(f)
    with open("json/universes.json") as f:
        universes = json.load(f)
    master_tickers = {v.get("bloomberg") for v in master.values()}
    universe_tickers = {ticker for tickers in universes.values() for ticker in tickers}
    missing_master = []
    missing_universe = []
    for name in registry.names:
        formula = registry.get(name).formula or ""
        for ticker in re.findall(r"\$\{([^}]+)\}", formula):
            if ticker not in master_tickers:
                missing_master.append((name, ticker))
            if ticker not in universe_tickers:
                missing_universe.append((name, ticker))
    assert missing_master == []
    assert missing_universe == []


def test_no_standalone_marfa_universe_file():
    assert not Path("config/data/bnp_marfa_universe.json").exists()
    assert not Path("src/data/bnp_marfa.py").exists()


def test_datahub_has_no_marfa_property():
    from src.data.s_data_hub import DataHub

    hub = DataHub()
    assert not hasattr(hub, "marfa")


def test_universes_has_no_marfa_universe():
    with open("json/universes.json") as f:
        data = json.load(f)
    assert "BNP MarFA" not in data


def test_source_raw_tickers_are_in_generic_universes():
    with open("json/universes.json") as f:
        data = json.load(f)
    all_tickers = {
        ticker
        for universe_name, tickers in data.items()
        if universe_name != "BNP MarFA"
        for ticker in tickers
    }
    expected = {
        "EURUSD Curncy",
        "EURNOK Curncy",
        "USDRON Curncy",
        "GCAN2YR Index",
        "GUKG2 Index",
        "GDBR10 Index",
        "MXWO Index",
        "S5AIRL Index",
        "SX7P Index",
        "MSUSQLTY Index",
        "I05678US Index",
        "XPT Curncy",
    }
    assert expected.issubset(all_tickers)


# ============================================================================
# Instrument Master JSON Validation
# ============================================================================

def test_instrument_master_valid_json():
    with open("json/instrument_master.json") as f:
        data = json.load(f)
    assert len(data) >= 200


def test_universes_valid_json():
    with open("json/universes.json") as f:
        data = json.load(f)
    assert isinstance(data, dict)


def test_instrument_master_has_tier1():
    with open("json/instrument_master.json") as f:
        master = json.load(f)
    assert "Canada 2Y Govt" in master
    assert "Japan 10Y Govt" in master
    assert "Germany 10Y Govt" in master
    assert "France 2Y Govt" in master
    assert "Germany 10Y BE" in master
    assert "EUR 5y5y Fwd BE" in master


def test_instrument_master_has_tier2():
    with open("json/instrument_master.json") as f:
        master = json.load(f)
    assert "MSCI World" in master
    assert "MSCI China" in master
    assert "MSCI EM" in master
    assert "CSI 300 Index" in master
    assert "TOPIX" in master
    assert "Euro Stoxx" in master


def test_instrument_master_has_tier3():
    with open("json/instrument_master.json") as f:
        master = json.load(f)
    assert "MSCI EU Quality" in master
    assert "MSCI US Value" in master
    assert "US IG OAS" in master
    assert "EM Credit OAS" in master
    assert "US Airlines" in master or "S5AIRL Index" in str(master)
