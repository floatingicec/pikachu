
def _safe_data(res):
    import pandas as pd
    if hasattr(res, 'require_usable'):
        return res.require_usable()
    if hasattr(res, 'data') and res.data is not None:
        return res.data
    return pd.DataFrame()

import datetime as dt
import pandas as pd
from src.analytics.dao_views import close_history

class _QlOptProxy:

    def __getattr__(self, name):
        from src.pricing.ql_opt import ql_opt as real_ql_opt
        return getattr(real_ql_opt, name)
ql_opt = _QlOptProxy()

def parse_dash_date(value, default_offset_days=90):
    if not value:
        return dt.date.today() + dt.timedelta(days=default_offset_days)
    return dt.datetime.strptime(str(value).split('T')[0], '%Y-%m-%d').date()

def normalise_df(value):
    if value is None:
        return pd.DataFrame()
    if hasattr(value, 'data'):
        value = value.data
    if isinstance(value, pd.DataFrame):
        df = value.copy()
    else:
        df = pd.DataFrame(value)
    if df.index.name or not isinstance(df.index, pd.RangeIndex):
        df = df.reset_index()
    return df

def get_latest_spot(pair):
    try:
        end = dt.date.today()
        start = end - dt.timedelta(days=5)
        target = pair if pair else 'USDCNH'
        df = _safe_data(close_history((target,), start=start, end=end))
        return float(df[target].dropna().iloc[-1])
    except Exception:
        return None

def build_curve(ccy, interp_label, data_source, manual_rows):
    from src.analytics.engines.rates_curve_engine import RatesCurveEngine
    engine = RatesCurveEngine()
    if data_source == 'Manual Input':
        res = engine.build_manual_curve(ccy, interp_label, manual_rows or [])
        if not res.get('success'):
            return {'success': False, 'msg': res.get('msg')}
        return {'success': True, 'status': f'{ccy} curve built from manual input.', 'status_kind': 'success', 'curve_df': normalise_df(res.get('df')), 'forward_df': pd.DataFrame(), 'fig_primary': res.get('fig_z'), 'fig_secondary': res.get('fig_d'), 'secondary_note': None}
    res = engine.build_auto_curve(ccy, interp_label, data_source)
    if not res.get('success'):
        return {'success': False, 'msg': res.get('msg')}
    return {'success': True, 'status': res.get('fallback_msg') or f'{ccy} curve built from {data_source}.', 'status_kind': 'info', 'curve_df': normalise_df(res.get('df_curve')), 'forward_df': normalise_df(res.get('df_fwd')), 'fig_primary': res.get('fig_c'), 'fig_secondary': None, 'secondary_note': 'Discount factor chart is only available for manual curves.'}

def run_forward_scan(pair, imply, turns, spot_shock, rate_shock):
    from src.analytics.engines.fx_points_engine import FXPointsEngine
    engine = FXPointsEngine()
    res = engine.get_forward_scanner_analysis(pair, spot_shock, rate_shock, imply_leg=imply, turn_types=turns if turns else None)
    if not res.get('success'):
        return {'success': False, 'msg': res.get('msg', 'Forward scan failed.')}
    return {'success': True, 'spot': res['spot'], 'base_info': res['base_info'], 'quote_info': res['quote_info'], 'best_carry': res['best_carry'], 'turn_banner': res.get('turn_banner'), 'table_df': normalise_df(res.get('df_styled')), 'sn_caption': res.get('sn_caption', ''), 'fig_comp': res.get('fig_comp'), 'fig_yld': res.get('fig_yld')}

def _build_vol_surface_from_store(surface_data, expiry, spot, rf, div):
    if not surface_data or not surface_data.get('available'):
        return None
    return ql_opt.create_vol_surface_from_market(pair=surface_data['pair'], tenor=surface_data['tenor'], spot=spot, expiry=expiry, val_date=dt.date.today(), rf_rate=rf / 100.0, div_yield=div / 100.0, include_10d=surface_data.get('include_10d', False))

def price_vanilla_option(spot, strike, opt_type, exercise, expiry, vol, rf, div, vol_source, surface_data):
    expiry_date = parse_dash_date(expiry)
    vol_structure = (vol or 0) / 100.0
    if vol_source == 'surface':
        vol_structure = _build_vol_surface_from_store(surface_data, expiry_date, spot, rf, div)
        if vol_structure is None:
            return {'success': False, 'msg': 'No stored vol surface available. Fetch one in the Vol Surface tab or switch to Flat Vol.', 'kind': 'warning'}
    result = ql_opt.van_opt(spot=spot, strike=strike, expiry=expiry_date, val_date=dt.date.today(), option_type=opt_type, rf_rate=(rf or 0) / 100.0, vol_structure=vol_structure, div_yield=(div or 0) / 100.0, exercise=exercise)
    return {'success': True, 'result': result}

def fetch_vol_surface(pair, tenor, spot, expiry, rf, div, include_10d):
    expiry_date = parse_dash_date(expiry)
    use_10d = 'include_10d' in (include_10d or [])
    ql_opt.create_vol_surface_from_market(pair=pair, tenor=tenor, spot=spot, expiry=expiry_date, val_date=dt.date.today(), rf_rate=(rf or 0) / 100.0, div_yield=(div or 0) / 100.0, include_10d=use_10d)
    return {'available': True, 'pair': pair, 'tenor': tenor, 'spot': spot, 'expiry': str(expiry_date), 'rf': rf, 'div': div, 'include_10d': use_10d, 'built_at': dt.datetime.now().isoformat(timespec='seconds')}

def solve_implied_vol(market_price, spot, strike, expiry, opt_type, rf):
    if not hasattr(ql_opt, 'calc_iv'):
        return {'success': False, 'msg': 'QuantLib implied-vol solver is unavailable in the pricing backend.', 'kind': 'warning'}
    iv = ql_opt.calc_iv(target_price=market_price, spot=spot, strike=strike, expiry=parse_dash_date(expiry), val_date=dt.date.today(), option_type=opt_type, rf_rate=(rf or 0) / 100.0)
    return {'success': True, 'iv': iv}

def run_cross_pair_scan_backend(pairs_text):
    from src.strategies.fwdscanner import run_cross_pair_scan
    pairs = [p.strip().upper() for p in str(pairs_text or '').split(',') if p.strip()]
    if not pairs:
        return {'success': False, 'msg': 'Enter at least one FX pair.'}
    df = normalise_df(run_cross_pair_scan(pairs))
    if df.empty:
        return {'success': False, 'msg': 'No cross-pair results returned.'}
    buy_count = int(df.get('BUY Signals', pd.Series(dtype=str)).astype(str).str.len().gt(0).sum())
    best_carry_pair = ''
    best_carry_value = None
    if 'Best Carry (%)' in df.columns and df['Best Carry (%)'].notna().any():
        idx = df['Best Carry (%)'].apply(pd.to_numeric, errors='coerce').idxmax()
        best_carry_pair = str(df.loc[idx, 'Pair'])
        best_carry_value = float(df.loc[idx, 'Best Carry (%)'])
    return {'success': True, 'df': df, 'pairs_scanned': len(df), 'buy_count': buy_count, 'best_carry_pair': best_carry_pair, 'best_carry_value': best_carry_value}

def run_roll_monitor_backend(pair, target, roll, lookback):
    from src.analytics.engines.roll_monitor_engine import RollMonitorEngine
    engine = RollMonitorEngine()
    res = engine.get_single_roll_analysis(pair, target, roll, lookback)
    if not res.get('success'):
        return {'success': False, 'msg': res.get('msg', 'Roll monitor failed.')}
    multi = engine.get_multi_tenor_analysis(pair, roll, lookback)
    return {'success': True, 'spot': res['spot'], 'quote_ccy': res['quote_ccy'], 'period_days': res['period_days'], 'df_complete': normalise_df(res.get('df_complete')), 'df_latest': normalise_df(res.get('df_latest')), 'last_metrics': res.get('last_metrics') or {}, 'multi': {'success': bool(multi.get('success')), 'df_multi': normalise_df(multi.get('df_multi'))}}


def run_turn_analyzer_backend(pair, lookahead_days=180, schedule_mode='calendar', broken_date=None, turn_overrides=None):
    from src.analytics.engines.fx_points_engine import FXPointsEngine
    engine = FXPointsEngine()
    b_dt = parse_dash_date(broken_date, default_offset_days=30) if broken_date else None
    res = engine.get_turn_analysis(
        pair=pair or 'USDJPY',
        days_lookahead=int(lookahead_days or 180),
        broken_date=b_dt,
        schedule_mode=schedule_mode or 'calendar',
        turn_overrides=turn_overrides,
    )
    if not res.get('success'):
        return {'success': False, 'msg': res.get('msg', 'Turn analysis failed.')}
    return {
        'success': True,
        'pair': res['pair'],
        'spot': res['spot'],
        'val_date': res['val_date'],
        'df_turns': normalise_df(res.get('df_turns')),
        'df_analogs': normalise_df(res.get('df_analogs')),
        'df_ladder': normalise_df(res.get('df_ladder')),
        'fig_ladder': res.get('fig_ladder'),
        'fig_turns': res.get('fig_turns'),
        'broken_res': res.get('broken_res') or {},
    }


def save_turn_override_backend(pair, key, jump_rate_bps=None, jump_points=None, mode='date', note='', overrides_path=None):
    from src.pricing.turn_predictor import TurnPredictor
    if not key or not str(key).strip():
        return {'success': False, 'msg': 'Override key (Turn Start YYYY-MM-DD or Signature) is required.'}
    if jump_rate_bps is None and jump_points is None:
        return {'success': False, 'msg': 'Provide either Jump Rate (bps) or Jump Points (pips).'}
    payload = TurnPredictor.set_override(
        pair=pair or 'USDJPY',
        key=str(key).strip(),
        jump_rate_bps=float(jump_rate_bps) if jump_rate_bps is not None else None,
        jump_points=float(jump_points) if jump_points is not None else None,
        mode='signature' if mode == 'signature' else 'date',
        note=str(note or ''),
        path=overrides_path,
    )
    return {
        'success': True,
        'msg': f"Saved turn override for {pair} [{mode}: {key}].",
        'overrides': payload,
    }


def clear_turn_override_backend(pair, key, mode='date', overrides_path=None):
    from src.pricing.turn_predictor import TurnPredictor
    if not key or not str(key).strip():
        return {'success': False, 'msg': 'Override key (Turn Start YYYY-MM-DD or Signature) is required to remove.'}
    payload = TurnPredictor.remove_override(
        pair=pair or 'USDJPY',
        key=str(key).strip(),
        mode='signature' if mode == 'signature' else 'date',
        path=overrides_path,
    )
    return {
        'success': True,
        'msg': f"Removed turn override for {pair} [{mode}: {key}].",
        'overrides': payload,
    }
