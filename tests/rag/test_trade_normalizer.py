"""
Tests for TradeNormalizer and DAO pricing expression compilation.
"""

import pytest
from src.rag.extractors.trade_normalizer import TradeNormalizer


def test_normalize_curve_steepener():
    """Tests 2s10s curve steepener extraction."""
    raw = "Recommend USD 2s10s steepener from 35bp with target 65bp and stop at 20bp"
    trade = TradeNormalizer.normalize_trade_text(raw, source_dealer="Barclays")

    assert trade.asset_class == "Rates Curve"
    assert "2s10s" in trade.instrument_label
    assert trade.direction == "steepener"
    assert trade.sign == 1
    assert trade.entry == 35.0
    assert trade.target == 65.0
    assert trade.stop == 20.0
    assert trade.pricing_expression == "USD_SOFR_10Y - USD_SOFR_2Y"
    assert "USD_SOFR_10Y" in trade.dao_symbols


def test_normalize_curve_fly():
    """Tests 2s5s10s butterfly extraction."""
    raw = "Enter USD 2s5s10s fly"
    trade = TradeNormalizer.normalize_trade_text(raw, source_dealer="Goldman Sachs")

    assert trade.asset_class == "Rates Fly"
    assert "2s5s10s" in trade.instrument_label
    assert "-1 * USD_SOFR_2Y + 2 * USD_SOFR_5Y - 1 * USD_SOFR_10Y" in trade.pricing_expression
    assert len(trade.dao_symbols) == 3


def test_normalize_fx_spot():
    """Tests EUR/USD short trade extraction."""
    raw = "Short EUR/USD at 1.0950 targeting 1.0650 stop 1.1100"
    trade = TradeNormalizer.normalize_trade_text(raw, source_dealer="BNP Paribas")

    assert trade.asset_class == "FX Spot"
    assert trade.direction == "short"
    assert trade.sign == -1
    assert trade.entry == 1.0950
    assert trade.target == 1.0650
    assert trade.stop == 1.1100
    assert trade.pricing_expression == "EURUSD Curncy"
    assert "EURUSD Curncy" in trade.dao_symbols
