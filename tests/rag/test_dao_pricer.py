"""
Tests for DAOPricer module and mark-to-market trade valuations.
"""

from datetime import date
import pytest
from src.rag.schemas.trade_idea import TradeNormalisation
from src.rag.pricing.dao_pricer import DAOPricer


def test_dao_pricer_rates_curve_steepener():
    """Tests mark-to-market evaluation of a USD 2s10s steepener."""
    trade = TradeNormalisation(
        asset_class="Rates Curve",
        instrument_label="USD 2s10s",
        dao_symbols=["USD_SOFR_2Y", "USD_SOFR_10Y"],
        pricing_expression="USD_SOFR_10Y - USD_SOFR_2Y",
        direction="steepener",
        sign=1,
        entry=-0.10,  # Entered at -10bp
        target=0.20,  # Target +20bp
        stop=-0.30,   # Stop -30bp
        unit="bp",
        quote_convention="spread",
    )

    valuation = DAOPricer.price_trade(trade)

    assert valuation.instrument_label == "USD 2s10s"
    assert valuation.current_market_level is not None
    assert valuation.unrealized_pnl is not None
    assert valuation.status in ["ACTIVE", "TARGET_HIT", "STOPPED_OUT"]
    assert "USD_SOFR_10Y" in valuation.underlying_quotes


def test_dao_pricer_fx_short():
    """Tests mark-to-market evaluation of a short EUR/USD trade."""
    trade = TradeNormalisation(
        asset_class="FX Spot",
        instrument_label="EURUSD Spot",
        dao_symbols=["EURUSD Curncy"],
        pricing_expression="EURUSD Curncy",
        direction="short",
        sign=-1,
        entry=1.0950,
        target=1.0650,
        stop=1.1100,
        unit="px",
        quote_convention="price",
    )

    valuation = DAOPricer.price_trade(trade)

    assert valuation.asset_class == "FX Spot"
    assert valuation.direction == "short"
    assert valuation.sign == -1
    assert valuation.current_market_level is not None
    expected_pnl = round((valuation.current_market_level - trade.entry) * trade.sign, 4)
    assert valuation.unrealized_pnl == expected_pnl
    assert valuation.status in ["ACTIVE", "TARGET_HIT", "STOPPED_OUT"]
