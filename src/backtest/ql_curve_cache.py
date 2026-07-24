import pandas as pd
import QuantLib as ql
import datetime as dt
import threading
from typing import Dict, Tuple
from sqlalchemy import text
from src.core.db_pool import get_pooled_engine

_curve_cache_lock = threading.RLock()
_curve_cache: Dict[Tuple[str, dt.date], ql.YieldTermStructureHandle] = {}

def build_and_cache_curves(ccy: str, curve_date: dt.date):
    """Builds QL Yield Curve from ir_curves table and caches it."""
    engine = get_pooled_engine('pikachu_v2', 'maria')
    query = text("""
        SELECT tenor, discount_factor as rate 
        FROM ir_curves 
        WHERE ccy = :ccy AND curve_date = :curve_date
    """)
    with engine.connect() as conn:
        df = pd.read_sql_query(query, conn, params={"ccy": ccy, "curve_date": curve_date})
    
    if df.empty:
        return
        
    calc_date = ql.Date(curve_date.day, curve_date.month, curve_date.year)
    ql.Settings.instance().evaluationDate = calc_date
    
    # Store tuples of (date, rate) to sort them
    # Note: discount_factor column actually contains yields in %
    curve_points = [(calc_date, df['rate'].iloc[0] / 100.0)]
    
    for _, row in df.iterrows():
        tenor_str = row['tenor']
        rate = row['rate'] / 100.0
        
        period = ql.PeriodParser.parse(tenor_str)
        maturity = calc_date + period
        curve_points.append((maturity, rate))
        
    # Sort by date (must be strictly increasing for QuantLib)
    curve_points.sort(key=lambda x: x[0])
    
    # Remove duplicates if any (QuantLib fails if there are duplicate dates)
    unique_points = []
    seen_dates = set()
    for pt in curve_points:
        if pt[0] not in seen_dates:
            unique_points.append(pt)
            seen_dates.add(pt[0])
            
    dates = [p[0] for p in unique_points]
    rates = [p[1] for p in unique_points]
    
    # Build QuantLib curve using Zero rates
    curve = ql.ZeroCurve(dates, rates, ql.Actual360(), ql.NullCalendar(), ql.Linear(), ql.Continuous, ql.Annual)
    handle = ql.YieldTermStructureHandle(curve)
    with _curve_cache_lock:
        _curve_cache[(ccy, curve_date)] = handle

def get_discount_factor(ccy: str, curve_date: dt.date, days_forward: int) -> float:
    """Gets discount factor exactly 'days_forward' from curve_date."""
    with _curve_cache_lock:
        in_cache = (ccy, curve_date) in _curve_cache
    if not in_cache:
        build_and_cache_curves(ccy, curve_date)
        
    with _curve_cache_lock:
        handle = _curve_cache.get((ccy, curve_date))
    if not handle:
        return 1.0 # Fallback
        
    calc_date = ql.Date(curve_date.day, curve_date.month, curve_date.year)
    ql.Settings.instance().evaluationDate = calc_date
    target_date = calc_date + ql.Period(days_forward, ql.Days)
    return handle.discount(target_date)
