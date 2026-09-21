import pytest
import math
from src.risk.xva_engine import (
    FXTrade,
    calc_bilateral_xva_trade,
    HAZARD_RATE_FLOOR,
)

def test_hazard_rate_floor_enforcement():
    """Verify that sub-bp and zero CDS spreads are floored at HAZARD_RATE_FLOOR (1.0 bp)."""
    trade = FXTrade(
        pair="EURUSD",
        notional_usd=100.0,
        maturity_days=365,
        mtm=1.0,
        collateral=0.0,
        counterparty_name="AAA Sovereign",
        counterparty_rating="AAA",
    )
    
    # Test near-zero / sub-bps CDS spreads
    res = calc_bilateral_xva_trade(
        trade=trade,
        cpty_cds_spread_bps=0.0001,
        own_cds_spread_bps=0.0,
        cpty_recovery=0.40,
        own_recovery=0.40,
    )
    
    assert res['hazard_rate_cpty'] >= HAZARD_RATE_FLOOR
    assert res['hazard_rate_own'] >= HAZARD_RATE_FLOOR
    assert res['cva_usd'] >= 0.0
    assert res['dva_usd'] >= 0.0

def test_non_negative_cva_on_sovereign_swap():
    """Guarantee strictly non-negative CVA / DVA charges even with extreme parameters."""
    trade = FXTrade(
        pair="USDJPY",
        notional_usd=50.0,
        maturity_days=180,
        mtm=-0.5,
        collateral=0.0,
        counterparty_name="AAA Agency",
        counterparty_rating="AAA",
    )
    
    res = calc_bilateral_xva_trade(
        trade=trade,
        cpty_cds_spread_bps=1.0,
        own_cds_spread_bps=1.0,
        cpty_recovery=0.99,
        own_recovery=0.99,
    )
    
    assert not math.isnan(res['cva_usd'])
    assert not math.isnan(res['dva_usd'])
    assert res['cva_usd'] >= 0.0
    assert res['dva_usd'] >= 0.0
