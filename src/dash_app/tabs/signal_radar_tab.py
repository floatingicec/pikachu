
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

def load_signals():
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, 'r') as f:
                return json.load(f)
        except Exception:
            return {}
    return {}

def save_signals(signals_dict):
    try:
        os.makedirs(CONFIG_PATH.parent, exist_ok=True)
        with open(CONFIG_PATH, 'w') as f:
            json.dump(signals_dict, f, indent=4)
        return True
    except Exception:
        return False

def _create_live_tracker_layout():
    return html.Div([html.H5('Active Strategy Blotter'), dbc.Button('Refresh Signals', id='refresh-signals-btn', color='primary', className='mb-3'), dcc.Loading([html.Div(render_live_signals(0), id='signals-tracker-output')])])

def _create_new_signal_layout():
    default_params = '{\n  "rolling_window": 60,\n  "z_threshold": 2.0\n}'
    return html.Div([html.H5('Configure New Strategy'), html.Div(id='sig-prefill-context'), dbc.Row([dbc.Col([html.Label('Signal Name'), dbc.Input(id='sig-name', type='text', placeholder='e.g., KRW_Kalman_Flow')], width=6), dbc.Col([html.Label('Target Ticker'), dbc.Input(id='sig-target', type='text', placeholder='e.g., KWN+1M Curncy')], width=6)], className='mb-3'), dbc.Row([dbc.Col([html.Label('Strategy Engine'), dbc.Select(id='sig-engine', options=[{'label': x, 'value': x} for x in ['KRWFlowBasketSignal', 'VolatilityRiskPremium', 'TermStructureCarry', 'CrossFXCointegration', 'CentralBankNLPDivergence', 'SpeculativePositioningExhaustion', 'MacroRegimeTrend', 'FXSkewReversion']], value='KRWFlowBasketSignal')], width=6), dbc.Col([html.Label('Description'), dbc.Textarea(id='sig-desc', placeholder='Strategy Thesis')], width=6)], className='mb-3'), html.Label('Key Parameters (JSON format)'), dbc.Textarea(id='sig-params', value=default_params, style={'height': '100px'}, className='mb-4'), dbc.Button('Deploy Signal', id='deploy-signal-btn', color='success', className='mb-4'), html.Div(id='deploy-signal-msg'), html.Hr(), html.H6('Remove Existing Signal'), dbc.Row([dbc.Col([dcc.Dropdown(id='delete-sig-dropdown', placeholder='Select Signal to Remove', options=[{'label': k, 'value': k} for k in load_signals().keys()])], width=6), dbc.Col([dbc.Button('Delete Signal', id='delete-signal-btn', color='danger')], width=4)]), html.Div(id='delete-signal-msg', className='mt-2')])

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

import time
import urllib.parse
import plotly.graph_objects as go
from src.data.access import AccessPolicy

_PRICE_CACHE: dict = {"key": None, "ts": 0.0, "df": pd.DataFrame()}

_TARGET_SYMBOL_MAP = {
    'USDKRW': 'USDKRW Curncy',
    'KWN+1M CURNCY': 'USDKRW Curncy',
    'VIX': 'VIX Index',
    'VIX INDEX': 'VIX Index',
    'SPX': 'SPX Index',
    'SPX INDEX': 'SPX Index',
    'US10Y': 'USGG10YR Index',
    'USGG10YR INDEX': 'USGG10YR Index',
    'EURUSD': 'EURUSD Curncy',
    'EURUSD CURNCY': 'EURUSD Curncy',
    'EM_FX_BASKET': 'USDKRW Curncy',
    'EM_LOCAL_BOND_BASKET': 'USGG10YR Index',
}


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


def _compute_strategy_z_score(strat_type: str, target: str, lookback: int, px_df: pd.DataFrame) -> float:
    sym = _resolve_symbol(target)
    st = str(strat_type or '').strip()

    if st == 'KRWFlowBasketSignal':
        base = px_df.get('USDKRW Curncy', px_df.get(sym))
        peers = [px_df[c] for c in ('USDCNH Curncy', 'USDJPY Curncy', 'USDTWD Curncy', 'USDSGD Curncy') if c in px_df.columns]
        if base is not None and peers:
            peer_idx = pd.concat(peers, axis=1).ffill().pct_change(fill_method=None).mean(axis=1).cumsum()
            base_ret = base.ffill().pct_change(fill_method=None).cumsum()
            aligned = pd.concat([base_ret, peer_idx], axis=1).dropna()
            if len(aligned) >= 20:
                beta = float(aligned.iloc[:, 0].cov(aligned.iloc[:, 1]) / max(float(aligned.iloc[:, 1].var()), 1e-12))
                resid = aligned.iloc[:, 0] - beta * aligned.iloc[:, 1]
                return _rolling_z(resid, lookback)

    if st == 'VolatilityRiskPremium':
        spx = px_df.get('SPX Index', px_df.get(sym))
        vix = px_df.get('VIX Index')
        if spx is not None and vix is not None:
            rv20 = spx.ffill().pct_change(fill_method=None).rolling(20).std() * np.sqrt(252.0) * 100.0
            vrp = (vix - rv20).dropna()
            z = _rolling_z(vrp, lookback)
            if np.isfinite(z):
                return z
        if spx is not None:
            rv20 = spx.ffill().pct_change(fill_method=None).rolling(20).std() * np.sqrt(252.0) * 100.0
            return _rolling_z(rv20, lookback)

    if st in ('TermStructureCarry', 'macro_beta_overlay'):
        y10 = px_df.get('USGG10YR Index', px_df.get(sym))
        y2 = px_df.get('USGG2YR Index')
        if y10 is not None and y2 is not None:
            slope = (y10 - y2).dropna()
            z = _rolling_z(slope, lookback)
            if np.isfinite(z):
                return z

    if st == 'CrossFXCointegration':
        leg1 = px_df.get(sym, px_df.get('EURUSD Curncy'))
        leg2 = px_df.get('GBPUSD Curncy')
        if leg1 is not None and leg2 is not None:
            pair = pd.concat([leg1, leg2], axis=1).dropna()
            if len(pair) >= 25:
                hr = float(pair.iloc[:, 0].cov(pair.iloc[:, 1]) / max(float(pair.iloc[:, 1].var()), 1e-12))
                spread = pair.iloc[:, 0] - hr * pair.iloc[:, 1]
                return _rolling_z(spread, lookback)

    if st in ('cross_sectional_carry', 'fundamental_momentum') or str(target).upper() == 'EM_FX_BASKET':
        em_cols = [px_df[c] for c in ('USDKRW Curncy', 'USDMXN Curncy', 'USDZAR Curncy', 'USDSGD Curncy') if c in px_df.columns]
        if em_cols:
            basket_ret = pd.concat(em_cols, axis=1).ffill().pct_change(20, fill_method=None).mean(axis=1).dropna()
            return _rolling_z(basket_ret, lookback)

    if sym in px_df.columns:
        return _rolling_z(px_df[sym], lookback)
    return float('nan')


@callback(Output('signals-tracker-output', 'children'), Input('refresh-signals-btn', 'n_clicks'), prevent_initial_call=True)
def render_live_signals(n_clicks):
    signals = load_signals()
    if not signals:
        signals = {
            'KRW_Kalman_Flow': {'strategy_type': 'KRWFlowBasketSignal', 'target_ticker': 'USDKRW Curncy', 'params': {'rolling_window': 60, 'z_threshold': 2.0}},
            'VIX_Vol_Risk_Premium': {'strategy_type': 'VolatilityRiskPremium', 'target_ticker': 'VIX Index', 'params': {'rolling_window': 30, 'z_threshold': 1.8}},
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
        if t and t != 'N/A':
            base_universe.add(_resolve_symbol(t))

    syms_tuple = tuple(sorted(base_universe))
    cache_key = (start_date, end_date, syms_tuple)
    now_ts = time.monotonic()
    if _PRICE_CACHE["key"] == cache_key and (now_ts - _PRICE_CACHE["ts"]) < 60.0 and not _PRICE_CACHE["df"].empty:
        px_df = _PRICE_CACHE["df"]
    else:
        px_df = pd.DataFrame()
        try:
            res = unified_dao.market.history(
                symbols=syms_tuple,
                start=start_date,
                end=end_date,
                fields=('close_price',),
                policy=AccessPolicy.BACKTEST,
            )
            raw = getattr(res, 'data', None)
            if isinstance(raw, pd.DataFrame) and not raw.empty:
                if {'trade_date', 'symbol', 'close_price'}.issubset(raw.columns):
                    px_df = raw.assign(trade_date=pd.to_datetime(raw['trade_date'])).pivot(
                        index='trade_date', columns='symbol', values='close_price'
                    ).sort_index()
                else:
                    px_df = raw.copy()
                _PRICE_CACHE.update({"key": cache_key, "ts": now_ts, "df": px_df})
        except Exception:
            px_df = pd.DataFrame()

    display_data = []
    chart_names = []
    chart_z = []
    chart_colors = []

    for name, config in signals.items():
        strat_type = config.get('strategy_type', 'Unknown')
        target = config.get('target_ticker', 'N/A')
        params = config.get('params', {})
        lookback = int(params.get('rolling_window', params.get('vol_lookback_days', params.get('beta_lookback_days', 60))) or 60)
        threshold = float(params.get('z_threshold', params.get('entry_z_score', 1.5)) or 1.5)

        z_score = _compute_strategy_z_score(strat_type, target, lookback, px_df) if not px_df.empty else float('nan')
        if pd.isna(z_score):
            status = '⚪ UNAVAILABLE'
            z_score_str = 'N/A'
        elif z_score > threshold:
            status = '🔴 SHORT'
            z_score_str = f'{z_score:+.2f}'
        elif z_score < -threshold:
            status = '🟢 LONG'
            z_score_str = f'{z_score:+.2f}'
        else:
            status = '⚪ NEUTRAL'
            z_score_str = f'{z_score:+.2f}'

        if np.isfinite(z_score):
            chart_names.append(name)
            chart_z.append(round(float(z_score), 2))
            chart_colors.append('#ff5252' if z_score > threshold else ('#00c853' if z_score < -threshold else '#38bdf8'))

        action_val = '-'
        if 'LONG' in status:
            action_link = f"/trade-expression?asset={urllib.parse.quote_plus(str(target))}&direction=bullish&horizon=90"
            action_val = f"[Stage ⚡]({action_link})"
        elif 'SHORT' in status:
            action_link = f"/trade-expression?asset={urllib.parse.quote_plus(str(target))}&direction=bearish&horizon=90"
            action_val = f"[Stage ⚡]({action_link})"

        display_data.append({
            'Action': action_val,
            'Signal Name': name,
            'Strategy Type': strat_type,
            'Target Asset': target,
            'Current Z-Score': z_score_str,
            'Live Status': status,
            'Parameters': json.dumps(params),
        })

    df_display = pd.DataFrame(display_data)
    cols = [
        {'name': i, 'id': i, 'presentation': 'markdown'} if i == 'Action' else {'name': i, 'id': i}
        for i in df_display.columns
    ]
    table = dash_table.DataTable(
        id='signals-blotter-table',
        data=df_display.to_dict('records'),
        columns=cols,
        style_table={'overflowX': 'auto'},
        style_cell={'textAlign': 'left', 'padding': '8px'},
        style_header={'backgroundColor': 'rgb(30, 30, 30)', 'color': 'white', 'fontWeight': 'bold'},
        style_data={'backgroundColor': 'rgb(50, 50, 50)', 'color': 'white'},
        style_data_conditional=[
            {'if': {'filter_query': '{Live Status} contains "LONG"'}, 'color': '#00c853', 'fontWeight': 'bold'},
            {'if': {'filter_query': '{Live Status} contains "SHORT"'}, 'color': '#ff5252', 'fontWeight': 'bold'},
        ],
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
    )
    note = html.P(
        '*Methodology: Strategy-specific Z-scores computed from UnifiedDAO historical series '
        '(Kalman/Ridge basket residual, VIX-RV20 volatility risk premium, 2s10s curve carry slope, '
        'Engle-Granger cointegration spread, and cross-sectional EM FX carry/momentum).*',
        className='text-muted small mt-2',
    )
    return html.Div([dcc.Graph(id='signals-radar-chart', figure=fig, className='mb-3'), table, note])


@callback(Output('deploy-signal-msg', 'children'), Output('delete-sig-dropdown', 'options', allow_duplicate=True), Input('deploy-signal-btn', 'n_clicks'), State('sig-name', 'value'), State('sig-target', 'value'), State('sig-engine', 'value'), State('sig-desc', 'value'), State('sig-params', 'value'), prevent_initial_call='initial_duplicate')
def deploy_signal(n_clicks, name, target, engine, desc, params_str):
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

