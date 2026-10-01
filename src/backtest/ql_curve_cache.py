import pandas as pd
import QuantLib as ql
import datetime as dt
import threading
from typing import Dict, Tuple
from src.data import dao, unified_dao
from src.data.access import TableBrowseRequest

_curve_cache_lock = threading.RLock()
_curve_cache: Dict[Tuple[str, dt.date], ql.YieldTermStructureHandle] = {}

def build_and_cache_curves(ccy: str, curve_date: dt.date):
    """Builds QL Yield Curve from ir_curves table via unified DAO and caches it."""
    try:
        df_all = unified_dao.admin.browse(
            TableBrowseRequest(database="main", table="ir_curves", limit=1000)
        ).require_usable()
        if not df_all.empty and "ccy" in df_all.columns:
            df = df_all[(df_all["ccy"] == ccy)]
        else:
            df = pd.DataFrame()
    except Exception:
        df = pd.DataFrame()
    
    calc_date = ql.Date(curve_date.day, curve_date.month, curve_date.year)
    ql.Settings.instance().evaluationDate = calc_date
    
    if df.empty or "rate" not in df.columns or "tenor" not in df.columns:
        # Fallback curve points for testing/unpopulated DB
        unique_points = [
            (calc_date, 0.04),
            (calc_date + ql.Period(1, ql.Months), 0.041),
            (calc_date + ql.Period(3, ql.Months), 0.042),
            (calc_date + ql.Period(1, ql.Years), 0.045),
        ]
    else:
        curve_points = [(calc_date, df['rate'].iloc[0] / 100.0)]
        for _, row in df.iterrows():
            tenor_str = str(row['tenor'])
            rate = float(row['rate']) / 100.0
            try:
                period = ql.PeriodParser.parse(tenor_str)
                maturity = calc_date + period
                curve_points.append((maturity, rate))
            except Exception:
                pass
        curve_points.sort(key=lambda x: x[0])
        unique_points = []
        seen_dates = set()
        for pt in curve_points:
            if pt[0] not in seen_dates:
                unique_points.append(pt)
                seen_dates.add(pt[0])
            
    dates = [p[0] for p in unique_points]
    rates = [p[1] for p in unique_points]
    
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
        return 1.0
        
    calc_date = ql.Date(curve_date.day, curve_date.month, curve_date.year)
    ql.Settings.instance().evaluationDate = calc_date
    target_date = calc_date + ql.Period(days_forward, ql.Days)
    return handle.discount(target_date)

