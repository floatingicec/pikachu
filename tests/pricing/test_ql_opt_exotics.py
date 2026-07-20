import pytest
import datetime as dt
import numpy as np
from src.pricing.ql_opt import ql_opt

def test_halfway_decay():
    val_date = dt.date(2026, 6, 29)
    expiry = val_date + dt.timedelta(days=90)
    
    res = ql_opt.halfway_decay(
        spot=100.0, strike=102.5, expiry=expiry, val_date=val_date,
        option_type='call', rf_rate=0.05, vol_structure=0.15, div_yield=0.02
    )
    assert 'halfway_decay_pct' in res
    assert 0.0 <= res['halfway_decay_pct'] <= 100.0

def test_solve_dnt_barrier():
    val_date = dt.date(2026, 6, 29)
    expiry = val_date + dt.timedelta(days=30)
    
    res = ql_opt.solve_dnt_barrier(
        spot=100.0, expiry=expiry, val_date=val_date,
        rf_rate=0.05, vol_structure=0.15, div_yield=0.02, target_price=0.10
    )
    assert 'otms_pct' in res
    assert not np.isnan(res['otms_pct'])
    assert 0.001 < res['otms_pct'] < 0.500
    assert np.isclose(res['lower_bar'], 100.0 * (1 - res['otms_pct']))
    assert np.isclose(res['upper_bar'], 100.0 * (1 + res['otms_pct']))


def test_solve_dnt_barrier_handles_low_fx_vol():
    val_date = dt.date(2026, 7, 19)
    expiry = val_date + dt.timedelta(days=91)

    res = ql_opt.solve_dnt_barrier(
        spot=6.7774, expiry=expiry, val_date=val_date,
        rf_rate=0.05, vol_structure=0.0445, div_yield=0.05, target_price=0.10
    )

    assert not np.isnan(res["otms_pct"])
    assert res["lower_bar"] < 6.7774 < res["upper_bar"]
    assert np.isclose(res["price"], 0.10)
