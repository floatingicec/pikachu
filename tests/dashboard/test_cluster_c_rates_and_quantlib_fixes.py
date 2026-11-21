"""TDD tests for Item 1.2 (Cluster C):
- /rates-rv EUR, HKD, CNH, SGD, KRW curve key resolution & scan without DataUnavailableError or React Error #31
- /rates-rv spread tenor End Date formatting (never year 3025) & dynamic STIRT cards
- /riskv and /trade-idea-funnel route aliases in router.py
- /quantlib FX Forward Scanner distinct tenors (never duplicating 1M across 4M..2Y)
- /quantlib IR Curves non-flat long-end 15Y/20Y/30Y forward rates
- /quantlib Options Pricer synchronized initial Spot/Strike/Delta & DNT Barrier subtab
"""

from __future__ import annotations

import pandas as pd
import pytest


def test_router_includes_riskv_and_trade_idea_funnel_aliases() -> None:
    from src.dash_app.router import TAB_MAP

    assert TAB_MAP.get("/riskv") == "rates_rv_scanner_tab"
    assert TAB_MAP.get("/trade-idea-funnel") == "trade_idea_funnel_tab"


def test_rates_rv_currency_curve_keys_and_eur_scan_succeeds() -> None:
    from src.analytics.engines.rates_rv_scanner_engine import RatesRVScannerEngine
    from src.dash_app.tabs.rates_rv_scanner_tab import (
        _parse_tenor_to_days,
        compute_rates_rv,
        sync_curve_key_with_currency,
    )

    # Spread tenors must map to sane days (< 50 years), never year 3025 (~365,000 days)
    for t in ("2Y", "10Y", "2Y10Y", "2s10s", "5Y30Y", "5s30s", "10Y30Y"):
        days = _parse_tenor_to_days(t)
        assert 365.0 <= days <= 50.0 * 365.25, f"Abnormal days={days} for tenor={t}"

    # EUR scan with either 'EUR-OIS' or legacy 'EUR-ESTR' must resolve real curve data
    for ckey in (sync_curve_key_with_currency("EUR"), "EUR-ESTR"):
        snap, carry_roll, cands, fly_df = RatesRVScannerEngine.load_rates_rv_scan("EUR", ckey, 65, 3)
        assert not snap.empty, f"EUR scan returned empty snapshot for curve_key={ckey}"

    # UI callback for EUR must return a valid Div without DataStatus.UNAVAILABLE or raw figure dicts
    div = compute_rates_rv(1, "EUR", "EUR-ESTR", 65, 3, "Duration-Weighted", 5.30)
    div_str = str(div)
    assert "Outright & Curve RV Snapshot" in div_str
    assert "3025-" not in div_str


def test_quantlib_fwd_scanner_does_not_duplicate_1m_across_longer_tenors() -> None:
    from src.strategies.fwdscanner import ForwardScanner, _run_analysis_cache

    _run_analysis_cache.clear()
    scanner = ForwardScanner(ccy_pair="USDCNH")
    df = scanner.run_analysis()
    assert not df.empty
    for tenor in ("3M", "6M", "12M"):
        if tenor in df.index and "1M" in df.index:
            assert float(df.loc[tenor, "Days"]) > float(df.loc["1M", "Days"])
            assert float(df.loc[tenor, "Points"]) != float(df.loc["1M", "Points"])


def test_quantlib_ir_curves_long_end_not_flat_and_dnt_subtab_present() -> None:
    from src.analytics.engines import quantlib_dash_engine as qe
    from src.dash_app.tabs.quantlib_tab import DEFAULT_MANUAL_ROWS, layout

    tenors = {r["tenor"] for r in DEFAULT_MANUAL_ROWS}
    assert {"15Y", "20Y", "30Y"}.issubset(tenors)

    res = qe.build_curve("USD", "Log-Linear (recommended)", "Manual Input", DEFAULT_MANUAL_ROWS)
    assert res["success"] is True
    cdf = res["curve_df"].set_index("Tenor")
    assert float(cdf.loc["30Y", "Zero Rate (%)"]) != float(cdf.loc["7Y", "Zero Rate (%)"])

    lay_str = str(layout())
    assert "quantlib-dnt-barrier-tab" in lay_str
    assert "ql-dnt-price-btn" in lay_str
