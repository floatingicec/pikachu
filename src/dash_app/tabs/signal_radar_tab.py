
def _safe_data(res):
    import pandas as pd
    if hasattr(res, 'require_usable'):
        return res.require_usable()
    if hasattr(res, 'data') and res.data is not None:
        return res.data
    return pd.DataFrame()

import dash
from dash import html, dcc, dash_table, Input, Output, State, callback, no_update
import dash_bootstrap_components as dbc
import pandas as pd
import numpy as np
import json
import os
from pathlib import Path
from src.data import dao, unified_dao
from src.analytics.engines.trade_idea_funnel_engine import TradeIdeaFunnelEngine
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
CONFIG_PATH = PROJECT_ROOT / 'json' / 'signals_config.json'

def parse_signal_prefill(search):
    """Decode a Trade Idea Funnel signal handoff into Signal Radar form values."""
    payload = TradeIdeaFunnelEngine.decode_prefill_payload(search)
    if not payload:
        return {}
    params = payload.get('sig_params', {})
    return {'name': str(payload.get('sig_name', '')), 'target': str(payload.get('sig_target', '')), 'engine': str(payload.get('sig_engine', '')), 'params': json.dumps(params if isinstance(params, dict) else {}, indent=2), 'description': str(payload.get('sig_desc', ''))}

def render_signal_prefill_context(search):
    values = parse_signal_prefill(search)
    if not values:
        return html.Div()
    summary = f"{values.get('name', 'Signal draft')} | {values.get('engine', 'Engine')} on {values.get('target', 'target')}"
    desc = values.get('description', '')
    return dbc.Alert([html.Strong('Trade Idea Funnel handoff: '), html.Span(summary), html.Div(desc, className='small mt-1') if desc else html.Div()], color='info', className='mb-3')

import threading
import time
import urllib.parse
import tempfile
import plotly.graph_objects as go
from src.data.access import AccessPolicy, DataStatus

_CONFIG_FILE_LOCK = threading.RLock()
_PRICE_CACHE_LOCK = threading.RLock()


def load_signals():
    with _CONFIG_FILE_LOCK:
        if os.path.exists(CONFIG_PATH):
            try:
                with open(CONFIG_PATH, 'r', encoding='utf-8') as f:
                    return json.load(f)
            except Exception:
                return {}
        return {}

def save_signals(signals_dict):
    with _CONFIG_FILE_LOCK:
        temp_name = None
        try:
            os.makedirs(CONFIG_PATH.parent, exist_ok=True)
            with tempfile.NamedTemporaryFile('w', dir=CONFIG_PATH.parent, delete=False, encoding='utf-8', suffix='.tmp') as tf:
                json.dump(signals_dict, tf, indent=4)
                tf.flush()
                os.fsync(tf.fileno())
                temp_name = tf.name
            os.replace(temp_name, CONFIG_PATH)
            return True
        except Exception:
            if temp_name and os.path.exists(temp_name):
                try:
                    os.unlink(temp_name)
                except OSError:
                    pass
            return False

def _create_live_tracker_layout():
    strategies = ['ALL', 'KRWFlowBasketSignal', 'VolatilityRiskPremium', 'DeMarkSequential', 'TermStructureCarry', 'CrossFXCointegration', 'cross_sectional_carry', 'macro_beta_overlay', 'fundamental_momentum']
    return html.Div([
        dbc.Row([
            dbc.Col([html.H5('Active Strategy Blotter', className='mb-0')], md=4),
            dbc.Col([
                dbc.Select(
                    id='signal-radar-strategy-filter',
                    options=[{'label': 'All Strategy Engines' if s == 'ALL' else s, 'value': s} for s in strategies],
                    value='ALL',
                    size='sm',
                )
            ], md=4),
            dbc.Col([
                dbc.Select(
                    id='signal-radar-status-filter',
                    options=[
                        {'label': 'All Signal Statuses', 'value': 'ALL'},
                        {'label': 'Active Only (LONG / SHORT)', 'value': 'ACTIVE'},
                        {'label': '🟢 LONG Only', 'value': 'LONG'},
                        {'label': '🔴 SHORT Only', 'value': 'SHORT'},
                    ],
                    value='ALL',
                    size='sm',
                )
            ], md=2),
            dbc.Col([
                dbc.Button('Refresh Signals', id='refresh-signals-btn', color='primary', size='sm', className='w-100')
            ], md=2),
        ], className='g-2 align-items-center mb-3'),
        dcc.Loading([html.Div(render_live_signals(0), id='signals-tracker-output')])
    ])

def _create_new_signal_layout():
    default_params = '{\n  "rolling_window": 60,\n  "z_threshold": 2.0\n}'
    engine_choices = [
        'KRWFlowBasketSignal', 'VolatilityRiskPremium', 'DeMarkSequential',
        'TermStructureCarry', 'CrossFXCointegration', 'CentralBankNLPDivergence',
        'SpeculativePositioningExhaustion', 'MacroRegimeTrend', 'FXSkewReversion',
    ]
    return html.Div([html.H5('Configure New Strategy'), html.Div(id='sig-prefill-context'), dbc.Row([dbc.Col([html.Label('Signal Name'), dbc.Input(id='sig-name', type='text', placeholder='e.g., KRW_Kalman_Flow')], width=6), dbc.Col([html.Label('Target Ticker'), dbc.Input(id='sig-target', type='text', placeholder='e.g., KWN+1M Curncy')], width=6)], className='mb-3'), dbc.Row([dbc.Col([html.Label('Strategy Engine'), dbc.Select(id='sig-engine', options=[{'label': x, 'value': x} for x in engine_choices], value='KRWFlowBasketSignal')], width=6), dbc.Col([html.Label('Description'), dbc.Textarea(id='sig-desc', placeholder='Strategy Thesis')], width=6)], className='mb-3'), html.Label('Key Parameters (JSON format)'), dbc.Textarea(id='sig-params', value=default_params, style={'height': '100px'}, className='mb-4'), dbc.Button('Deploy Signal', id='deploy-signal-btn', color='success', className='mb-4'), html.Div(id='deploy-signal-msg'), html.Hr(), html.H6('Remove Existing Signal'), dbc.Row([dbc.Col([dcc.Dropdown(id='delete-sig-dropdown', placeholder='Select Signal to Remove', options=[{'label': k, 'value': k} for k in load_signals().keys()])], width=6), dbc.Col([dbc.Button('Delete Signal', id='delete-signal-btn', color='danger')], width=4)]), html.Div(id='delete-signal-msg', className='mt-2')])

def layout():
    return dbc.Container([html.H2('🎯 Quantitative Signal Radar', className='mb-4 text-primary'), html.P('Monitor live trading signals and configure new algorithmic strategies.', className='lead text-muted'), dbc.Tabs([dbc.Tab(label='Live Signal Tracker', tab_id='live-signals', children=[html.Div(_create_live_tracker_layout(), className='p-3 border border-top-0 rounded-bottom')]), dbc.Tab(label='Create / Edit Signals', tab_id='create-signal', children=[html.Div(_create_new_signal_layout(), className='p-3 border border-top-0 rounded-bottom')])], id='signals-tabs', active_tab='live-signals')], fluid=True, className='mt-4')
from src.dash_app.app import background_callback_manager

@callback(Output('sig-prefill-context', 'children'), Input('url', 'search'))
def update_signal_prefill_context(search):
    return render_signal_prefill_context(search)

@callback(Output('sig-name', 'value'), Output('sig-target', 'value'), Output('sig-engine', 'value'), Output('sig-desc', 'value'), Output('sig-params', 'value'), Output('signals-tabs', 'active_tab'), Input('url', 'search'))
def apply_signal_prefill(search):
    values = parse_signal_prefill(search)
    if not values:
        return (no_update, no_update, no_update, no_update, no_update, no_update)
    return (values.get('name') or no_update, values.get('target') or no_update, values.get('engine') or no_update, values.get('description') or no_update, values.get('params') or no_update, 'create-signal')

_PRICE_CACHE: dict = {"key": None, "ts": 0.0, "df": pd.DataFrame(), "high_df": pd.DataFrame(), "low_df": pd.DataFrame()}

_TARGET_SYMBOL_MAP = {
    'USDKRW': 'USDKRW Curncy',
    'KWN+1M CURNCY': 'KWN+1M Curncy',
    'VIX': 'VIX Index',
    'VIX INDEX': 'VIX Index',
    'SPX': 'SPX Index',
    'SPX INDEX': 'SPX Index',
    'US10Y': 'USGG10YR Index',
    'USGG10YR INDEX': 'USGG10YR Index',
    'US2Y': 'USGG2YR Index',
    'USGG2YR INDEX': 'USGG2YR Index',
    'EURUSD': 'EURUSD Curncy',
    'EURUSD CURNCY': 'EURUSD Curncy',
}

# Unmapped composite baskets must NOT silently alias to a single unrelated sovereign bond / pair
_UNMAPPED_COMPOSITE_TARGETS = {'EM_LOCAL_BOND_BASKET'}
# Synthetic basket labels computed from constituent pairs already in base_universe (never valid DAO tickers)
_SYNTHETIC_BASKET_TARGETS = {'EM_FX_BASKET', 'EM_LOCAL_BOND_BASKET'}


def _causal_rolling_ols_residual(y: pd.Series, x: pd.Series, window: int) -> pd.Series:
    """Compute strictly causal rolling OLS residual y_t - beta_{t-1} * x_t (no full-sample look-ahead)."""
    aligned = pd.concat([y.rename('y'), x.rename('x')], axis=1).dropna()
    w = max(15, int(window or 60))
    if len(aligned) < max(15, w // 2):
        return pd.Series(dtype=float)
    min_p = min(len(aligned), max(10, w // 2))
    roll_cov = aligned['y'].rolling(w, min_periods=min_p).cov(aligned['x'])
    roll_var = aligned['x'].rolling(w, min_periods=min_p).var().replace(0.0, np.nan)
    causal_beta = (roll_cov / roll_var).shift(1)
    resid = (aligned['y'] - causal_beta * aligned['x']).dropna()
    return resid


def _resolve_symbol(target: str) -> str:
    clean = str(target or '').strip()
    up = clean.upper()
    if up in _TARGET_SYMBOL_MAP:
        return _TARGET_SYMBOL_MAP[up]
    if any(up.endswith(s) for s in (' CURNCY', ' INDEX', ' COMDTY', ' EQUITY')):
        return clean
    return f'{clean} Curncy'


def _rolling_z(series: pd.Series, window: int = 60) -> float:
    s = pd.to_numeric(series, errors='coerce').dropna()
    w = max(15, int(window or 60))
    if len(s) < max(10, w // 3):
        return float('nan')
    tail = s.tail(w)
    std_v = float(tail.std())
    if not np.isfinite(std_v) or std_v <= 1e-12:
        return float('nan')
    return float((tail.iloc[-1] - float(tail.mean())) / std_v)


def _compute_strategy_z_score(
    strat_type: str,
    target: str,
    lookback: int,
    px_df: pd.DataFrame,
    high_df: pd.DataFrame | None = None,
    low_df: pd.DataFrame | None = None,
    params: dict | None = None,
) -> float:
    clean_target = str(target or '').strip().upper()
    if clean_target in _UNMAPPED_COMPOSITE_TARGETS:
        return float('nan')
    sym = _resolve_symbol(target)
    st = str(strat_type or '').strip()
    cfg_params = params if isinstance(params, dict) else {}

    if st == 'KRWFlowBasketSignal':
        base = px_df.get('USDKRW Curncy') if clean_target in ('', 'USDKRW', 'USDKRW CURNCY', 'KWN+1M CURNCY') else px_df.get(sym)
        if base is None and clean_target == 'KWN+1M CURNCY':
            base = px_df.get('USDKRW Curncy')
        peers = [px_df[c] for c in ('USDCNH Curncy', 'USDJPY Curncy', 'USDTWD Curncy', 'USDSGD Curncy') if c in px_df.columns and c != sym]
        if base is not None and peers:
            peer_log = np.log(pd.concat(peers, axis=1).ffill().clip(lower=1e-9)).diff().mean(axis=1).cumsum()
            base_log = np.log(base.ffill().clip(lower=1e-9)).diff().cumsum()
            resid = _causal_rolling_ols_residual(base_log, peer_log, lookback)
            if len(resid) >= 10:
                return _rolling_z(resid, lookback)

    if st == 'VolatilityRiskPremium':
        spx = px_df.get(sym) if sym in px_df.columns and sym != 'VIX Index' else px_df.get('SPX Index')
        vix = px_df.get('VIX Index')
        rv_win = max(5, min(int(lookback or 20), 120))
        if spx is not None and vix is not None:
            rv = spx.ffill().pct_change(fill_method=None).rolling(rv_win).std() * np.sqrt(252.0) * 100.0
            vrp = (vix - rv).dropna()
            z = _rolling_z(vrp, max(30, int(lookback or 60)))
            if np.isfinite(z):
                return z
        if spx is not None:
            rv = spx.ffill().pct_change(fill_method=None).rolling(rv_win).std() * np.sqrt(252.0) * 100.0
            return _rolling_z(rv, max(30, int(lookback or 60)))

    if st == 'DeMarkSequential' or 'demark' in st.lower():
        try:
            from src.pricing.demark import td_setup, td_countdown
            series = px_df.get(sym)
            if series is not None:
                win_len = max(60, int(lookback or 60))
                c = pd.to_numeric(series, errors='coerce').dropna().tail(win_len)
                if len(c) >= 15:
                    h_ser = high_df.get(sym) if isinstance(high_df, pd.DataFrame) and sym in high_df.columns else None
                    l_ser = low_df.get(sym) if isinstance(low_df, pd.DataFrame) and sym in low_df.columns else None
                    if h_ser is not None and l_ser is not None:
                        ohlc = pd.concat([
                            pd.to_numeric(h_ser, errors='coerce').rename('h'),
                            pd.to_numeric(l_ser, errors='coerce').rename('l'),
                            c.rename('c'),
                        ], axis=1).dropna()
                        if len(ohlc) >= 15:
                            h_in, l_in, c_in = ohlc['h'], ohlc['l'], ohlc['c']
                        else:
                            h_in, l_in, c_in = c, c, c
                    else:
                        # Degraded close-only fallback when caller omits High/Low DataFrames
                        h_in, l_in, c_in = c, c, c
                    setup_arr = td_setup(c_in)
                    cd_arr = td_countdown(h_in, l_in, c_in)
                    s_val = int(setup_arr[-1])
                    cd_val = int(cd_arr[-1])
                    score = float(s_val) / 3.0
                    if abs(cd_val) >= 10:
                        score += 0.5 * float(np.sign(cd_val))
                    return float(np.clip(score, -3.5, 3.5))
        except Exception:
            pass

    if st in ('TermStructureCarry', 'macro_beta_overlay'):
        # Respect target ticker: only compute US 2s10s slope when target is US rates
        if sym in ('USGG10YR Index', 'USGG2YR Index') or clean_target in ('US10Y', 'US2Y', 'US2S10S'):
            y10 = px_df.get('USGG10YR Index')
            y2 = px_df.get('USGG2YR Index')
            if y10 is not None and y2 is not None:
                slope = (y10 - y2).dropna()
                z = _rolling_z(slope, lookback)
                if np.isfinite(z):
                    return z
        elif sym in px_df.columns:
            return _rolling_z(px_df[sym], lookback)
        return float('nan')

    if st == 'CrossFXCointegration':
        leg1 = px_df.get(sym)
        hedge_raw = cfg_params.get('hedge_ticker') or cfg_params.get('leg2')
        if hedge_raw:
            hedge_sym = _resolve_symbol(str(hedge_raw))
        elif sym == 'EURUSD Curncy':
            hedge_sym = 'GBPUSD Curncy'
        elif sym == 'GBPUSD Curncy':
            hedge_sym = 'EURUSD Curncy'
        else:
            hedge_sym = ''
        leg2 = px_df.get(hedge_sym) if hedge_sym else None
        if leg1 is not None and leg2 is not None and hedge_sym != sym:
            resid = _causal_rolling_ols_residual(leg1, leg2, lookback)
            if len(resid) >= 10:
                return _rolling_z(resid, lookback)
        return float('nan')

    if st in ('cross_sectional_carry', 'fundamental_momentum') or clean_target == 'EM_FX_BASKET':
        if clean_target == 'EM_FX_BASKET':
            em_cols = [px_df[c] for c in ('USDKRW Curncy', 'USDMXN Curncy', 'USDZAR Curncy', 'USDSGD Curncy') if c in px_df.columns]
            if len(em_cols) >= 2:
                basket_ret = pd.concat(em_cols, axis=1).ffill().pct_change(20, fill_method=None).mean(axis=1).dropna()
                return _rolling_z(basket_ret, lookback)
            return float('nan')
        # For single-asset targets, compute z-score on that target rather than unrelated hardcoded EM basket
        if sym in px_df.columns:
            ret_20 = px_df[sym].ffill().pct_change(20, fill_method=None).dropna()
            return _rolling_z(ret_20, lookback)
        return float('nan')

    if sym in px_df.columns:
        return _rolling_z(px_df[sym], lookback)
    return float('nan')


def _compute_realized_vol_pct(target: str, px_df: pd.DataFrame) -> float:
    sym = _resolve_symbol(target)
    series = px_df.get(sym)
    if series is None or series.dropna().shape[0] < 15:
        return float('nan')
    ret = pd.to_numeric(series, errors='coerce').dropna().pct_change(fill_method=None).dropna()
    if len(ret) < 10:
        return float('nan')
    vol = float(ret.tail(21).std() * np.sqrt(252.0) * 100.0)
    return vol if np.isfinite(vol) and vol > 0 else float('nan')


@callback(
    Output('signals-tracker-output', 'children'),
    Input('refresh-signals-btn', 'n_clicks'),
    Input('signal-radar-strategy-filter', 'value'),
    Input('signal-radar-status-filter', 'value'),
    prevent_initial_call=True,
)
def render_live_signals(n_clicks=0, strat_filter='ALL', status_filter='ALL'):
    from datetime import datetime, timezone
    signals = load_signals()
    if not signals:
        signals = {
            'KRW_Kalman_Flow': {'strategy_type': 'KRWFlowBasketSignal', 'target_ticker': 'USDKRW Curncy', 'params': {'rolling_window': 60, 'z_threshold': 2.0}},
            'VIX_Vol_Risk_Premium': {'strategy_type': 'VolatilityRiskPremium', 'target_ticker': 'VIX Index', 'params': {'rv_window': 20, 'z_threshold': 1.8}},
            'UST_Term_Structure_Carry': {'strategy_type': 'TermStructureCarry', 'target_ticker': 'USGG10YR Index', 'params': {'rolling_window': 90, 'z_threshold': 2.2}},
            'EURUSD_Cross_Cointeg': {'strategy_type': 'CrossFXCointegration', 'target_ticker': 'EURUSD Curncy', 'params': {'rolling_window': 45, 'z_threshold': 1.5}},
        }

    end_date = pd.Timestamp.today().date()
    start_date = (pd.Timestamp.today() - pd.Timedelta(days=180)).date()
    base_universe = {
        'USDKRW Curncy', 'USDCNH Curncy', 'USDJPY Curncy', 'USDTWD Curncy', 'USDSGD Curncy',
        'USDMXN Curncy', 'USDZAR Curncy', 'EURUSD Curncy', 'GBPUSD Curncy',
        'SPX Index', 'VIX Index', 'USGG10YR Index', 'USGG2YR Index',
    }
    for cfg in signals.values():
        t = cfg.get('target_ticker')
        t_up = str(t or '').strip().upper()
        if (
            not t_up
            or t_up == 'N/A'
            or t_up in _UNMAPPED_COMPOSITE_TARGETS
            or t_up in _SYNTHETIC_BASKET_TARGETS
        ):
            continue
        base_universe.add(_resolve_symbol(t))

    syms_tuple = tuple(sorted(base_universe))
    cache_key = (start_date, end_date, syms_tuple)
    now_ts = time.monotonic()
    with _PRICE_CACHE_LOCK:
        cache_hit = (
            _PRICE_CACHE["key"] == cache_key
            and (now_ts - _PRICE_CACHE["ts"]) < 60.0
            and not _PRICE_CACHE["df"].empty
        )
        if cache_hit:
            px_df = _PRICE_CACHE["df"].copy()
            high_df = _PRICE_CACHE["high_df"].copy()
            low_df = _PRICE_CACHE["low_df"].copy()
    if not cache_hit:
        px_df = pd.DataFrame()
        high_df = pd.DataFrame()
        low_df = pd.DataFrame()
        try:
            res = unified_dao.market.history(
                symbols=syms_tuple,
                start=start_date,
                end=end_date,
                fields=('high_price', 'low_price', 'close_price'),
                policy=AccessPolicy.BACKTEST,
                knowledge_cutoff=datetime.now(timezone.utc),
            )
            raw = getattr(res, 'data', None)
            if isinstance(raw, pd.DataFrame) and not raw.empty:
                if isinstance(raw.columns, pd.MultiIndex):
                    lvl0 = set(raw.columns.get_level_values(0))
                    lvl1 = set(raw.columns.get_level_values(1))
                    if 'close_price' in lvl1:
                        px_df = raw.xs('close_price', axis=1, level=1).sort_index()
                        if 'high_price' in lvl1:
                            high_df = raw.xs('high_price', axis=1, level=1).sort_index()
                        if 'low_price' in lvl1:
                            low_df = raw.xs('low_price', axis=1, level=1).sort_index()
                    elif 'close_price' in lvl0:
                        px_df = raw.xs('close_price', axis=1, level=0).sort_index()
                        if 'high_price' in lvl0:
                            high_df = raw.xs('high_price', axis=1, level=0).sort_index()
                        if 'low_price' in lvl0:
                            low_df = raw.xs('low_price', axis=1, level=0).sort_index()
                    else:
                        px_df = raw.copy()
                elif {'trade_date', 'symbol', 'close_price'}.issubset(raw.columns):
                    raw_dt = raw.assign(trade_date=pd.to_datetime(raw['trade_date']))
                    px_df = raw_dt.pivot_table(index='trade_date', columns='symbol', values='close_price', aggfunc='last').sort_index()
                    if 'high_price' in raw_dt.columns:
                        high_df = raw_dt.pivot_table(index='trade_date', columns='symbol', values='high_price', aggfunc='last').sort_index()
                    if 'low_price' in raw_dt.columns:
                        low_df = raw_dt.pivot_table(index='trade_date', columns='symbol', values='low_price', aggfunc='last').sort_index()
                else:
                    px_df = raw.copy()
                with _PRICE_CACHE_LOCK:
                    _PRICE_CACHE.update({
                        "key": cache_key,
                        "ts": now_ts,
                        "df": px_df.copy(),
                        "high_df": high_df.copy(),
                        "low_df": low_df.copy(),
                    })
        except Exception:
            px_df = pd.DataFrame()
            high_df = pd.DataFrame()
            low_df = pd.DataFrame()

    display_data = []
    chart_names = []
    chart_z = []
    chart_colors = []
    heat_vols = []
    heat_sizes = []

    strat_filter = strat_filter or 'ALL'
    status_filter = status_filter or 'ALL'

    for name, config in signals.items():
        strat_type = config.get('strategy_type', 'Unknown')
        if strat_filter != 'ALL' and strat_type != strat_filter:
            continue
        target = config.get('target_ticker', 'N/A')
        params = config.get('params', {})
        lookback = int(
            params.get('rv_window', params.get('rolling_window', params.get('vol_lookback_days', params.get('beta_lookback_days', 60)))) or 60
        )
        threshold = float(params.get('z_threshold', params.get('entry_z_score', 1.5)) or 1.5)

        z_score = (
            _compute_strategy_z_score(strat_type, target, lookback, px_df, high_df=high_df, low_df=low_df, params=params)
            if not px_df.empty
            else float('nan')
        )
        sym_resolved = _resolve_symbol(target)
        demark_degraded = (
            (strat_type == 'DeMarkSequential' or 'demark' in str(strat_type).lower())
            and (high_df.empty or low_df.empty or sym_resolved not in high_df.columns or sym_resolved not in low_df.columns)
        )
        ann_vol = _compute_realized_vol_pct(target, px_df) if not px_df.empty else float('nan')
        if pd.isna(z_score):
            status = f'⚪ {DataStatus.UNAVAILABLE.value}'
            z_score_str = 'N/A'
            size_pct = 0.0
        elif z_score > threshold:
            status = '🔴 SHORT (DEGRADED: Close-only)' if demark_degraded else '🔴 SHORT'
            z_score_str = f'{z_score:+.2f}'
            vol_denom = ann_vol if np.isfinite(ann_vol) else 12.0
            size_pct = round(min(10.0, (1.5 / max(vol_denom, 5.0)) * min(abs(z_score), 3.0) * 20.0), 2)
        elif z_score < -threshold:
            status = '🟢 LONG (DEGRADED: Close-only)' if demark_degraded else '🟢 LONG'
            z_score_str = f'{z_score:+.2f}'
            vol_denom = ann_vol if np.isfinite(ann_vol) else 12.0
            size_pct = round(min(10.0, (1.5 / max(vol_denom, 5.0)) * min(abs(z_score), 3.0) * 20.0), 2)
        else:
            status = '⚪ NEUTRAL (DEGRADED: Close-only)' if demark_degraded else '⚪ NEUTRAL'
            z_score_str = f'{z_score:+.2f}'
            size_pct = 0.0

        if status_filter == 'ACTIVE' and not ('LONG' in status or 'SHORT' in status):
            continue
        elif status_filter in ('LONG', 'SHORT') and status_filter not in status:
            continue

        if np.isfinite(z_score):
            chart_names.append(name)
            chart_z.append(round(float(z_score), 2))
            chart_colors.append('#ff5252' if z_score > threshold else ('#00c853' if z_score < -threshold else '#38bdf8'))
            heat_vols.append(round(float(ann_vol), 2) if np.isfinite(ann_vol) else 0.0)
            heat_sizes.append(size_pct)

        action_val = '-'
        if 'LONG' in status:
            action_link = f"/trade-expression?asset={urllib.parse.quote_plus(str(target))}&direction=bullish&horizon=90"
            action_val = f"[Stage ⚡]({action_link})"
        elif 'SHORT' in status:
            action_link = f"/trade-expression?asset={urllib.parse.quote_plus(str(target))}&direction=bearish&horizon=90"
            action_val = f"[Stage ⚡]({action_link})"

        if isinstance(params, dict) and params:
            param_summary = " · ".join(f"{k}={v}" for k, v in params.items())
        else:
            param_summary = "-"

        display_data.append({
            'Action': action_val,
            'Signal Name': name,
            'Strategy Type': strat_type,
            'Target Asset': target,
            'Current Z-Score': z_score_str,
            '21D Vol (%)': f"{ann_vol:.2f}%" if np.isfinite(ann_vol) else 'N/A',
            'Target Size (% NAV)': f"{size_pct:.2f}%",
            'Live Status': status,
            'Parameters': param_summary,
        })

    if not display_data:
        return dbc.Alert('No signals match the active Strategy/Status filters.', color='info', className='mt-2')

    from src.dash_app.components.ag_grid import create_ag_grid

    df_display = pd.DataFrame(display_data)
    table = create_ag_grid(
        df_display,
        id='signals-blotter-table',
        title='Active Strategy Signals',
        auto_height=True,
        pagination=False,
        floating_filter=True,
        quick_filter=True,
        csv_filename='pikachu_signal_radar.csv',
        pin_left=('Action', 'Signal Name'),
        action_link_cols=('Action',),
        status_cols=('Live Status',),
        col_overrides={
            'Signal Name': {'minWidth': 175},
            'Strategy Type': {'minWidth': 160},
            'Target Asset': {'minWidth': 135},
            'Current Z-Score': {'minWidth': 122, 'type': 'rightAligned', 'cellClass': 'stitch-ag-num', 'headerClass': 'ag-right-aligned-header'},
            '21D Vol (%)': {'minWidth': 106, 'type': 'rightAligned', 'cellClass': 'stitch-ag-num', 'headerClass': 'ag-right-aligned-header'},
            'Target Size (% NAV)': {'minWidth': 132, 'type': 'rightAligned', 'cellClass': 'stitch-ag-num', 'headerClass': 'ag-right-aligned-header'},
            'Live Status': {'minWidth': 145},
            'Parameters': {'minWidth': 220, 'flex': 1},
        },
        fit_columns=True,
    )
    fig = go.Figure(go.Bar(x=chart_names, y=chart_z, marker_color=chart_colors))
    fig.add_hline(y=1.5, line_dash='dash', line_color='#ff5252')
    fig.add_hline(y=-1.5, line_dash='dash', line_color='#00c853')
    fig.update_layout(
        title='Live Multi-Strategy Signal Conviction Z-Scores (DAO Grounded)',
        xaxis_title='Strategy Signal',
        yaxis_title='Z-Score (σ)',
        template='plotly_dark',
        height=320,
        margin=dict(l=45, r=20, t=45, b=65),
    )

    heat_fig = go.Figure()
    if chart_names:
        # Row-normalize independently to [-1, +1] so %, ratio, and sigma never distort one shared scale
        # Mean-reversion polarity: negative Z => bullish/LONG (+green), positive Z => bearish/SHORT (-red)
        max_z = max((abs(v) for v in chart_z), default=1.0) or 1.0
        ratios = [round(z / 1.5, 2) for z in chart_z]
        max_r = max((abs(v) for v in ratios), default=1.0) or 1.0
        max_sz = max((abs(v) for v in heat_sizes), default=1.0) or 1.0
        z_norm = [round(-v / max_z, 3) for v in chart_z]
        r_norm = [round(-v / max_r, 3) for v in ratios]
        sz_signed_norm = [
            round((sz / max_sz) * (1.0 if z < 0 else (-1.0 if z > 0 else 0.0)), 3)
            for sz, z in zip(heat_sizes, chart_z)
        ]
        heat_fig = go.Figure(
            data=go.Heatmap(
                z=[z_norm, r_norm, sz_signed_norm],
                x=chart_names,
                y=['Z-Score (σ)', 'Threshold Ratio', 'Vol-Adj Size (%)'],
                colorscale='RdYlGn',
                zmin=-1.0,
                zmax=1.0,
                zmid=0.0,
                colorbar=dict(title='Conviction', tickvals=[-1, 0, 1], ticktext=['Short', 'Flat', 'Long']),
                text=[[f"{v:+.2f}σ" for v in chart_z], [f"{v:+.2f}x" for v in ratios], [f"{v:.2f}%" for v in heat_sizes]],
                texttemplate='%{text}',
                hovertemplate='%{x}<br>%{y}: %{text}<extra></extra>',
                showscale=True,
            )
        )
    heat_fig.update_layout(
        title='Signal Conviction & Vol-Targeted Sizing (Row-Normalized)',
        template='plotly_dark',
        height=320,
        margin=dict(l=120, r=20, t=45, b=65),
    )

    note = dcc.Markdown(
        '*Methodology: Strategy-specific Z-scores computed from UnifiedDAO historical series '
        '(Kalman/Ridge basket residual, VIX-RV volatility risk premium parameterized by rv_window, '
        'DeMark TD Setup/Countdown exhaustion, 2s10s curve carry slope, Engle-Granger cointegration spread, '
        'and cross-sectional EM FX carry/momentum). Target Size (% NAV) scales by inverse 21D realized vol.*',
        className='text-muted small mt-2',
    )
    charts_row = dbc.Row([
        dbc.Col(dcc.Graph(id='signals-radar-chart', figure=fig), md=6),
        dbc.Col(dcc.Graph(id='signals-heatmap-chart', figure=heat_fig), md=6),
    ], className='mb-3')
    return html.Div([charts_row, table, note])


@callback(Output('deploy-signal-msg', 'children'), Output('delete-sig-dropdown', 'options', allow_duplicate=True), Input('deploy-signal-btn', 'n_clicks'), State('sig-name', 'value'), State('sig-target', 'value'), State('sig-engine', 'value'), State('sig-desc', 'value'), State('sig-params', 'value'), prevent_initial_call='initial_duplicate')
def deploy_signal(n_clicks, name, target, engine, desc, params_str):
    if not n_clicks:
        return no_update, no_update
    signals = load_signals()
    options = [{'label': k, 'value': k} for k in signals.keys()]
    if not name or not target:
        return (html.Div('Signal Name and Target Ticker are required.', className='text-danger'), options)
    try:
        params_dict = json.loads(params_str)
    except json.JSONDecodeError:
        return (html.Div('Invalid JSON in Parameters field. Please check your syntax.', className='text-danger'), options)
    signals[name] = {'strategy_type': engine, 'target_ticker': target, 'params': params_dict, 'description': desc or ''}
    if save_signals(signals):
        options = [{'label': k, 'value': k} for k in signals.keys()]
        return (html.Div(f'Successfully deployed signal: {name}', className='text-success'), options)
    else:
        return (html.Div('Failed to save signal to config.', className='text-danger'), options)

@callback(Output('delete-signal-msg', 'children'), Output('delete-sig-dropdown', 'options', allow_duplicate=True), Input('delete-signal-btn', 'n_clicks'), State('delete-sig-dropdown', 'value'), prevent_initial_call='initial_duplicate')
def delete_signal(n_clicks, sig_to_delete):
    if not n_clicks:
        return no_update, no_update
    signals = load_signals()
    options = [{'label': k, 'value': k} for k in signals.keys()]
    if not sig_to_delete:
        return (html.Div('Select a signal to delete.', className='text-warning'), options)
    if sig_to_delete in signals:
        del signals[sig_to_delete]
        if save_signals(signals):
            new_options = [{'label': k, 'value': k} for k in signals.keys()]
            return (html.Div('Signal deleted successfully.', className='text-success'), new_options)
        else:
            return (html.Div('Failed to save after deletion.', className='text-danger'), options)
    return (html.Div('Signal not found.', className='text-warning'), options)

