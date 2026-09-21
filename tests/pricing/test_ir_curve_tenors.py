import pytest
import datetime as dt
from src.pricing.ir_curves import MarketData, IRCurve, Currency, DataSource, _tenor_to_period
import QuantLib as ql

def test_no_duplicate_pillars_in_dense_tenor_curve():
    val_date = dt.date(2026, 9, 20)
    rates = {
        '1W': 4.0, '2W': 4.05, '1M': 4.1, '2M': 4.15, '3M': 4.2, '4M': 4.25,
        '5M': 4.3, '6M': 4.35, '7M': 4.4, '8M': 4.45, '9M': 4.5, '10M': 4.55,
        '11M': 4.6, '2Y': 4.75, '3Y': 4.8, '5Y': 4.85, '10Y': 4.9, '30Y': 5.0
    }
    md = MarketData(currency=Currency.USD, valuation_date=val_date, source=DataSource.SAMPLE)
    curve = IRCurve(Currency.USD, md)
    index = curve._get_ibor_index()
    
    seen_pillars = {}
    duplicates = []
    for t, r in rates.items():
        period = _tenor_to_period(t)
        assert period is not None, f"Period conversion failed for {t}"
        if t.endswith('Y'):
            h = ql.SwapRateHelper(ql.QuoteHandle(ql.SimpleQuote(r/100.0)), period, curve.config.calendar, curve.config.frequency, curve.config.convention, curve.config.day_counter, index)
        else:
            h = ql.DepositRateHelper(ql.QuoteHandle(ql.SimpleQuote(r/100.0)), period, curve.config.settlement_days, curve.config.calendar, curve.config.convention, curve.config.eom, curve.config.day_counter)
        p = str(h.pillarDate())
        if p in seen_pillars:
            duplicates.append((seen_pillars[p], t, p))
        seen_pillars[p] = t
        
    assert len(duplicates) == 0, f"Detected duplicate pillar dates: {duplicates}"
