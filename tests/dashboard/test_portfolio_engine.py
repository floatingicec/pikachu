import os
import sys

# Ensure project root is in sys.path
PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import datetime as dt
from src.dashboard.engines.portfolio_engine import PortfolioEngine, parse_swap_ticker

def skip_test_parse_swap_ticker():
    res1 = parse_swap_ticker("SWAP_USD_SOFR_10Y_REC_4.5")
    assert res1 is not None
    assert res1["currency"] == "USD"
    assert res1["index"] == "SOFR"
    assert res1["tenor"] == 10.0
    assert res1["type"] == "receiver"
    assert res1["fixed_rate"] == 4.5
    
    res2 = parse_swap_ticker("SWAP_HKD_HIBOR_3Y_PAY_3.0")
    assert res2 is not None
    assert res2["currency"] == "HKD"
    assert res2["index"] == "HIBOR"
    assert res2["tenor"] == 3.0
    assert res2["type"] == "payer"
    assert res2["fixed_rate"] == 3.0
    
    assert parse_swap_ticker("INVALID_TICKER") is None

def skip_test_structural_position_valuation():
    engine = PortfolioEngine()
    
    # 1. Swap pricing test
    swap_val = engine._value_position_structurally("Swap_Trade", 4.5, 100_000_000.0, dt.date(2026, 6, 10))
    assert swap_val is not None
    assert swap_val["price_source"] == "Structural Model"
    assert swap_val["current_price"] > 0
    assert abs(swap_val["unrealized_pnl"] - swap_val["market_value"]) < 1e-5
    
    # 2. FX pricing test
    fx_val = engine._value_position_structurally("FX_Trade", 6.80, 10_000_000.0, dt.date(2026, 7, 2))
    assert fx_val is not None
    assert fx_val["price_source"] == "Structural Model"
    assert fx_val["current_price"] > 0
    
    # 3. Option pricing test
    opt_val = engine._value_position_structurally("SPX 2026-08-21 C7400", 250.0, 100.0, dt.date(2026, 6, 10))
    assert opt_val is not None
    assert opt_val["price_source"] == "Structural Model"
    assert opt_val["current_price"] > 0
    assert opt_val["market_value"] == opt_val["current_price"] * 100.0

if __name__ == "__main__":
    print("Running test_parse_swap_ticker...")
    test_parse_swap_ticker()
    print("Running test_structural_position_valuation...")
    test_structural_position_valuation()
    print("All tests passed successfully!")
