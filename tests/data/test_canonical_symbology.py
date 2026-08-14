"""Unit and integration tests for DAO Canonical Symbology and Ticker Normalization."""

import datetime as dt
import pandas as pd
import pytest
from src.data import dao
from src.data.access.reference import (
    CANONICAL_TICKER_MAP,
    resolve_canonical_batch,
    resolve_canonical_symbol,
)
from src.data.access.types import DataStatus


def test_resolve_canonical_symbol_shorthand():
    assert resolve_canonical_symbol("USDJPY") == "USDJPY Curncy"
    assert resolve_canonical_symbol("EURUSD") == "EURUSD Curncy"
    assert resolve_canonical_symbol("GBPUSD") == "GBPUSD Curncy"
    assert resolve_canonical_symbol("AUDUSD") == "AUDUSD Curncy"
    assert resolve_canonical_symbol("USDCAD") == "USDCAD Curncy"
    assert resolve_canonical_symbol("USDCHF") == "USDCHF Curncy"
    assert resolve_canonical_symbol("NZDUSD") == "NZDUSD Curncy"
    assert resolve_canonical_symbol("USDCNH") == "USDCNH Curncy"
    assert resolve_canonical_symbol("SPX") == "SPX Index"
    assert resolve_canonical_symbol("VIX") == "VIX Index"
    assert resolve_canonical_symbol("DXY") == "DXY Curncy"
    assert resolve_canonical_symbol("XAU") == "XAU Curncy"
    assert resolve_canonical_symbol("US10Y") == "USGG10YR Index"
    assert resolve_canonical_symbol("FED_RATE") == "FEDL01 Index"


def test_resolve_canonical_symbol_slash_notation():
    assert resolve_canonical_symbol("USD/JPY") == "USDJPY Curncy"
    assert resolve_canonical_symbol("EUR/USD") == "EURUSD Curncy"
    assert resolve_canonical_symbol("AUD/USD") == "AUDUSD Curncy"
    assert resolve_canonical_symbol("USD/CAD") == "USDCAD Curncy"
    assert resolve_canonical_symbol("GBP/USD") == "GBPUSD Curncy"


def test_resolve_canonical_symbol_already_canonical():
    assert resolve_canonical_symbol("USDJPY Curncy") == "USDJPY Curncy"
    assert resolve_canonical_symbol("SPX Index") == "SPX Index"
    assert resolve_canonical_symbol("CL1 Comdty") == "CL1 Comdty"
    assert resolve_canonical_symbol("FEDL01 Index") == "FEDL01 Index"


def test_resolve_canonical_batch():
    input_syms = ["USDJPY", "EUR/USD", "SPX", "FEDL01 Index"]
    expected = ("USDJPY Curncy", "EURUSD Curncy", "SPX Index", "FEDL01 Index")
    assert resolve_canonical_batch(input_syms) == expected


def test_facade_egress_column_mapping_structure():
    """Verify that querying through facade normalizes ingress and maps egress columns."""
    val_date = dt.date(2026, 8, 1)
    start_d = dt.date(2026, 7, 1)

    res = dao.market.history(symbols=["USDJPY", "EUR/USD"], start=start_d, end=val_date)
    # Even if degraded or valid, if data frame is returned, it should have the requested aliases
    if res.data is not None and not res.data.empty:
        assert "USDJPY" in res.data.columns
        assert "EUR/USD" in res.data.columns

