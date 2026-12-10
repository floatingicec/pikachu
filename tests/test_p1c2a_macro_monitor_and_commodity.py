from __future__ import annotations

import time
import numpy as np
import pandas as pd
import pytest


@pytest.mark.real_bloomberg_wrapper
def test_macro_monitor_ff_inflation_unified_regime_cycle_and_drivers():
    from src.analytics.engines.macro_monitor_engine import MacroMonitorEngine
    import src.dash_app.tabs.macro_monitor_tab as mmt

    ff = MacroMonitorEngine.fetch_fed_funds_futures()
    assert not ff.empty
    assert "Contract" in ff.columns and "Month" in ff.columns and "Implied Rate" in ff.columns
    assert not ff["Contract"].str.contains("FFV26|FFM24").any()
    assert (ff["Implied Rate"] > 0).all() and (ff["Implied Rate"] < 10.0).all()

    inf = MacroMonitorEngine.fetch_inflation_metrics()
    assert not inf.empty
    assert "CPI Headline (YoY %)" in inf.columns or "10Y Breakeven (%)" in inf.columns

    u_reg = MacroMonitorEngine.get_unified_macro_regime(365)
    bw = MacroMonitorEngine.get_current_bridgewater_regime()
    assert u_reg["quadrant"] == bw["quadrant"]
    assert u_reg["dominant_regime"] == bw["dominant_regime"]
    if u_reg["dominant_regime"] in ("Contraction", "Slowdown"):
        assert u_reg["quadrant"] in (2, 3)
    else:
        assert u_reg["quadrant"] in (1, 4)

    cn = MacroMonitorEngine.get_cycle_map_data(365, "CN")["summary"]
    ez = MacroMonitorEngine.get_cycle_map_data(365, "EZ")["summary"]
    assert len(cn) == 7 and len(ez) == 7
    # Zero identical proxy clones across China and Eurozone
    identical_cnt = sum(1 for a, b in zip(cn["Score"], ez["Score"]) if round(float(a), 2) == round(float(b), 2))
    assert identical_cnt <= 2, f"Too many identical cycle scores CN vs EZ: {list(zip(cn['Cycle'], cn['Score'], ez['Score']))}"

    t0 = time.perf_counter()
    drv = MacroMonitorEngine.compute_market_drivers("USDKRW Curncy", 60)
    elapsed = time.perf_counter() - t0
    assert elapsed < 5.0, f"MarketDriverEngine took too long: {elapsed:.2f}s"
    assert not drv.empty and "Unexplained" in drv.columns
    assert abs(float(drv.iloc[-1].sum()) - 1.0) < 1e-4
    assert float(drv.iloc[-1]["Unexplained"]) < 0.99, "USDKRW attribution should show non-zero macro drivers"

    # Self-factor exclusion prevents duplicate-column error on SPX Index
    drv_spx = MacroMonitorEngine.compute_market_drivers("SPX Index", 60)
    assert not drv_spx.empty and "SPX" not in drv_spx.columns

    # Default Macro Data & Attribution tab render cleanly without hardcoded FFV26
    tab_html = str(mmt.layout)
    assert "FFV26" not in tab_html


@pytest.mark.real_bloomberg_wrapper
def test_commodity_gold_roll_precious_cot_and_fundamentals():
    from src.pricing.futures_curve import FuturesCurvePricer
    from src.pricing.precious_metals import PreciousMetalsPricer
    from src.risk.positioning_engine import PositioningEngine
    import src.dash_app.tabs.commodity_tab as ctab

    # 1. Bi-monthly Gold Futures Roll Yield
    pricer = FuturesCurvePricer()
    gc_df = pricer.get_futures_curve("Gold")
    assert not gc_df.empty
    assert gc_df.attrs["step_days"] == pytest.approx(60.875, abs=0.01)
    bd = pricer.calculate_roll_yield_breakdown(gc_df)
    assert bd["1M_roll_yield_ann"] != 0.0
    # 3-step (GC1 -> GC4) ~182.6d gives realistic ~ -4%..-6% contango carry, NOT -10%
    assert abs(bd["3M_roll_yield_ann"]) < 0.08

    # 2. Gold Precious Metals OLS Fair Value + Spot alignment + Z-Score sign consistency
    pm = PreciousMetalsPricer().get_macro_drivers(days=500)
    assert not pm.empty
    gold_spot = float(pm["Gold_Price"].iloc[-1])
    gc1_price = float(gc_df["Price"].iloc[0])
    assert abs(gold_spot - gc1_price) < 150.0, f"Spot {gold_spot} diverges sharply from GC1 {gc1_price}"
    resid = float(pm["Model_Residual"].iloc[-1])
    z_val = float(pm["Residual_Z_Score"].iloc[-1])
    assert abs(resid) < 1e-9 or np.sign(resid) == np.sign(z_val)

    # 3. Commodity CFTC Disaggregated COT
    cot_df, hist_map = PositioningEngine(lookback_years=3).get_commodity_positioning(lookback_days=1095)
    assert not cot_df.empty
    assert set(["Gold", "Silver", "Crude Oil", "Copper"]).issubset(set(cot_df["Commodity"]))
    assert not any(c in set(cot_df["Commodity"]) for c in ("EUR", "JPY", "GBP"))
    assert (cot_df["3Y Z-Score"].abs() > 0.01).any(), "Weekly COT 3Y Z-scores must be non-zero"
    assert (cot_df["WoW Change"].abs() > 0).all(), "Weekly COT WoW changes across Gold/Silver/Oil/Copper must be non-zero"

    # 4. UI callbacks render cleanly
    cot_view = ctab.update_commodity_cot("Gold")
    assert "commodity-cot-table" in str(cot_view)
    pm_view = ctab.update_precious_metals(1)
    assert "Valuation Z-Score" in str(pm_view)
    fund_view = ctab.render_commodity_content("tab-fundamentals")
    assert "commodity-fundamentals-scarcity-table" in str(fund_view)
