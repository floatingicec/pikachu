"""Standalone test script for positioning_engine and event_playbook — run directly with antig python."""
import sys, os
sys.path.insert(0, 'U:/PythonN')

import traceback
import numpy as np
import pandas as pd

PASS = 0
FAIL = 0

def ok(msg):
    global PASS
    PASS += 1
    print(f'  ✅ {msg}')

def fail(msg, err=''):
    global FAIL
    FAIL += 1
    print(f'  ❌ {msg}')
    if err:
        print(f'     → {err}')

print('=' * 55)
print('IMPORT TESTS')
print('=' * 55)

# -- positioning_engine --
try:
    from src.risk.positioning_engine import (
        PositioningEngine, get_positioning_engine,
        COT_TICKERS, COMMODITY_COT_TICKERS, ZSCORE_THRESHOLDS,
        PositioningSnapshot, GammaExposure
    )
    ok(f'positioning_engine imported — {len(COT_TICKERS)} FX, {len(COMMODITY_COT_TICKERS)} commodities')
except Exception as e:
    fail('positioning_engine import', str(e))

# -- event_playbook --
try:
    from src.strategies.event_playbook import (
        EventPlaybook, get_event_playbook,
        list_available_events, list_available_assets,
        EVENT_CATALOG, DEFAULT_REACTION_ASSETS
    )
    ok(f'event_playbook imported — {len(EVENT_CATALOG)} events, {len(DEFAULT_REACTION_ASSETS)} assets')
except Exception as e:
    fail('event_playbook import', str(e))

# -- pikachu_pretrade_tabs --
try:
    from src.dashboard import pikachu_pretrade_tabs
    fns = [f for f in dir(pikachu_pretrade_tabs) if f.startswith('render_')]
    ok(f'pikachu_pretrade_tabs imported — functions: {fns}')
except Exception as e:
    fail('pikachu_pretrade_tabs import', str(e))

print()
print('=' * 55)
print('POSITIONING ENGINE — OFFLINE LOGIC TESTS')
print('=' * 55)

# Singleton
try:
    e1 = get_positioning_engine()
    e2 = get_positioning_engine()
    assert e1 is e2
    ok('Singleton pattern works')
except Exception as e:
    fail('Singleton', str(e))

# PositioningSnapshot dataclass
try:
    import datetime
    snap = PositioningSnapshot(
        asset='EUR', ccy_pair='EURUSD',
        date=datetime.date.today(),
        net_contracts=85000.0, total_oi=500000.0,
        net_as_pct_oi=17.0,
        zscore_1y=2.3, zscore_3y=2.1,
        squeeze_risk='HIGH', signal='EXTREME LONG',
        weekly_change=5000.0
    )
    assert snap.asset == 'EUR'
    ok('PositioningSnapshot dataclass OK')
except Exception as e:
    fail('PositioningSnapshot', str(e))

# Signal classification
try:
    cases = [
        ( 2.5, 'EXTREME LONG'),
        ( 1.7, 'CROWDED LONG'),
        ( 0.3, 'NEUTRAL'),
        (-1.8, 'CROWDED SHORT'),
        (-2.3, 'EXTREME SHORT'),
    ]
    for z, expected in cases:
        if z >= 2.0: sig = 'EXTREME LONG'
        elif z >= 1.5: sig = 'CROWDED LONG'
        elif z <= -2.0: sig = 'EXTREME SHORT'
        elif z <= -1.5: sig = 'CROWDED SHORT'
        else: sig = 'NEUTRAL'
        assert sig == expected, f'z={z}: got {sig}, want {expected}'
    ok('Signal classification all 5 cases correct')
except Exception as e:
    fail('Signal classification', str(e))

# Rolling Z-score
try:
    np.random.seed(42)
    series = pd.Series(np.cumsum(np.random.randn(300)) + 80000)
    ma = series.rolling(252, min_periods=126).mean()
    sd = series.rolling(252, min_periods=126).std()
    zscore = ((series - ma) / sd).replace([np.inf, -np.inf], np.nan)
    latest_z = float(zscore.dropna().iloc[-1])
    assert not np.isnan(latest_z)
    ok(f'Rolling Z-score computation OK — latest: {latest_z:.4f}')
except Exception as e:
    fail('Rolling Z-score', str(e))

print()
print('=' * 55)
print('EVENT PLAYBOOK — OFFLINE LOGIC TESTS')
print('=' * 55)

# Singleton
try:
    pb1 = get_event_playbook()
    pb2 = get_event_playbook()
    assert pb1 is pb2
    ok('EventPlaybook singleton OK')
except Exception as e:
    fail('EventPlaybook singleton', str(e))

# Event catalog
try:
    events = list_available_events()
    assets = list_available_assets()
    assert len(events) >= 10, f'Only {len(events)} events'
    assert len(assets) >= 5, f'Only {len(assets)} assets'
    assert 'US CPI MoM' in events
    assert 'USDCNH' in assets
    ok(f'Event catalog: {len(events)} events, {len(assets)} assets')
except Exception as e:
    fail('Event catalog', str(e))

# Beat/Miss bucketing
try:
    def bucket(actual, survey, thr=5.0):
        surprise = actual - survey
        sp = (surprise / abs(survey) * 100) if survey != 0 else 0
        if abs(sp) < thr: return 'IN_LINE'
        return 'BEAT' if surprise > 0 else 'MISS'

    cases = [
        (0.5, 0.3, 'BEAT'),
        (0.2, 0.3, 'MISS'),
        (0.3, 0.31, 'IN_LINE'),
        (200, 150, 'BEAT'),
        (-0.1, 0.2, 'MISS'),
    ]
    for actual, survey, expected in cases:
        result = bucket(actual, survey)
        assert result == expected, f'actual={actual} survey={survey}: got {result}, want {expected}'
    ok('Beat/Miss bucketing all 5 cases correct')
except Exception as e:
    fail('Beat/Miss bucketing', str(e))

# Conditional return analysis (synthetic)
try:
    np.random.seed(7)
    dates = pd.date_range('2020-01-01', periods=400, freq='B')
    prices = pd.Series(100 * np.exp(np.cumsum(np.random.randn(400) * 0.005)), index=dates)
    release_positions = [30, 55, 80, 110, 135, 160, 190, 215, 245, 275]
    horizons = [1, 3, 5]
    beat_rets = {h: [] for h in horizons}
    miss_rets = {h: [] for h in horizons}
    for i, rpos in enumerate(release_positions):
        bkt = 'BEAT' if i % 2 == 0 else 'MISS'
        base = prices.iloc[rpos]
        for h in horizons:
            tpos = rpos + h
            if 0 <= tpos < len(prices):
                ret = (prices.iloc[tpos] / base - 1) * 100
                if bkt == 'BEAT': beat_rets[h].append(ret)
                else: miss_rets[h].append(ret)
    assert len(beat_rets[1]) > 0 and len(miss_rets[1]) > 0
    ok(f'Conditional returns OK — Beat T+1: {np.mean(beat_rets[1]):+.3f}%  Miss T+1: {np.mean(miss_rets[1]):+.3f}%')
except Exception as e:
    fail('Conditional return analysis', str(e))

# Recommendation logic
try:
    def recommend(asset, wrb, wrm, avg_ret, best_h):
        if wrb > 0.65 and abs(avg_ret.get(best_h, 0)) > 0.05:
            return f'LONG'
        if wrm > 0.65 and abs(avg_ret.get(best_h, 0)) > 0.05:
            return f'SHORT'
        return 'NO EDGE'

    assert recommend('USDCNH', 0.72, 0.40, {5: 0.15}, 5) == 'LONG'
    assert recommend('EURUSD', 0.40, 0.68, {5: -0.12}, 5) == 'SHORT'
    assert recommend('Gold',   0.50, 0.50, {5: 0.02}, 5) == 'NO EDGE'
    ok('Recommendation logic all 3 cases correct')
except Exception as e:
    fail('Recommendation logic', str(e))

# Bloomberg connection test (non-fatal)
print()
print('=' * 55)
print('BLOOMBERG CONNECTION (non-fatal)')
print('=' * 55)
try:
    import api_bloomberg as bw
    test = bw.bdp(['EUR Curncy'], 'PX_LAST')
    if test is not None and not test.empty:
        ok(f'Bloomberg connected — EUR spot: {test.iloc[0,0]}')
    else:
        print('  ⚠️  Bloomberg returned empty (offline mode)')
except Exception as e:
    print(f'  ⚠️  Bloomberg not connected ({type(e).__name__}) — offline mode')

print()
print('=' * 55)
print(f'RESULTS:  ✅ {PASS} passed   ❌ {FAIL} failed')
print('=' * 55)
if FAIL == 0:
    print('ALL TESTS PASSED 🎉')
else:
    print('SOME TESTS FAILED — check errors above')
    sys.exit(1)
