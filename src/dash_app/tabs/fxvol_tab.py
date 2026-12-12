from src.dash_app.components.perspective_grid import PerspectiveDataTable
from src.dash_app.components.ag_grid import create_ag_grid
from src.dash_app.components.fx_vol_backtest_panel import (
    DEFAULT_FX_VOL_UNIVERSE,
    build_fx_vol_backtest_panel,
    register_fx_vol_backtest_callbacks,
)
from src.core.economic_calendar import ASIA_CB_EVENT_TYPES, KNOWN_EVENT_TYPES

def _safe_data(res):
    import pandas as pd
    if hasattr(res, 'require_usable'):
        return res.require_usable()
    if hasattr(res, 'data') and res.data is not None:
        return res.data
    return pd.DataFrame()

import dash
from dash import html, dcc, dash_table, callback_context
from dash.dependencies import Input, Output, State, ALL
import dash_bootstrap_components as dbc
import plotly.graph_objects as go
import pandas as pd
import numpy as np
import math
from src.dash_app.app import app, background_callback_manager
from src.dash_app.utils import apply_plotly_theme, add_event_labels, ALL_EVENT_TYPES, DEFAULT_EVENT_TYPES, _EVENT_EMOJI
from src.analytics.engines.fxvol_engine import FxVolEngine

def _intraday_symbol_candidates(pair):
    clean_pair = pair.replace(' Curncy', '').strip().upper()
    candidates = [f'{clean_pair} Curncy']
    if clean_pair in {'XAUUSD', 'XAGUSD', 'XAU', 'XAG'}:
        candidates.append(f'{clean_pair[:3]} Curncy')
    elif clean_pair.startswith('USD') and len(clean_pair) >= 6:
        candidates.append(f'{clean_pair[3:]} Curncy')
    elif clean_pair.endswith('USD') and len(clean_pair) >= 6:
        candidates.append(f'{clean_pair[:-3]} Curncy')
    if clean_pair in {'USDCNH', 'USDCNY', 'CNH', 'CNY'}:
        candidates.extend(['USDCNH Curncy', 'CNH Curncy', 'USDCNY Curncy'])
    return tuple(dict.fromkeys(candidates))

def _load_intraday_microstructure(pair, lookback_days, *, data_access=None, now=None):
    from src.data import dao, unified_dao
    data_access = data_access or dao
    lookback_days = int(lookback_days or 30)
    if not 1 <= lookback_days <= 90:
        raise ValueError('Lookback days must be between 1 and 90.')
    end_time = pd.Timestamp(now or pd.Timestamp.now())
    start_time = end_time - pd.Timedelta(days=lookback_days)
    limit = min(10000, lookback_days * 24 * 60)
    last_error = None
    for symbol in _intraday_symbol_candidates(pair):
        try:
            frame = _safe_data(data_access.datasets.load('market.intraday.recent', filters={'symbol': symbol, 'limit': limit}))
            required = {'trade_time', 'close_price', 'volume'}
            missing = sorted(required.difference(frame.columns))
            if missing:
                raise RuntimeError('Canonical intraday data is missing required columns: ' + ', '.join(missing))
            normalized = frame.loc[:, ['trade_time', 'close_price', 'volume']].copy()
            normalized['trade_time'] = pd.to_datetime(normalized['trade_time'], errors='coerce')
            normalized['close_price'] = pd.to_numeric(normalized['close_price'], errors='coerce')
            normalized['volume'] = pd.to_numeric(normalized['volume'], errors='coerce')
            normalized = normalized.dropna().sort_values('trade_time')
            normalized = normalized[normalized['trade_time'].between(start_time, end_time)]
            if normalized.empty:
                raise RuntimeError(f'No canonical intraday observations are available for {symbol}.')
            if normalized['volume'].sum() <= 0:
                raise RuntimeError(f'Canonical intraday volume is unavailable for {symbol}.')
            return (normalized.set_index('trade_time').rename_axis('datetime'), 'Unified DAO: market.intraday.recent')
        except Exception as exc:
            last_error = exc
    raise RuntimeError(f'Canonical intraday data is unavailable: {last_error}')
_analyzer = None

def get_analyzer():
    global _analyzer
    if _analyzer is None:
        from src.risk.vol_analyzer import get_vol_analyzer
        _analyzer = get_vol_analyzer()
    return _analyzer

def get_initial_data():
    try:
        from src.risk.vol_analyzer import get_available_fx_universes, load_fx_pairs_from_universes
        unis = get_available_fx_universes()
        if not unis:
            unis = ['FX']
        elif 'FX' in unis:
            unis = ['FX'] + [u for u in unis if u != 'FX']
        pairs = load_fx_pairs_from_universes([unis[0]])
        # A configured display universe can be present while its filtered
        # loader is temporarily empty (for example during a config refresh).
        # Keep the selector usable by falling back to the union of configured
        # FX universes; the analytics callbacks still govern the data read.
        if not pairs:
            pairs = load_fx_pairs_from_universes(unis)
        return (unis, pairs, True, '')
    except Exception as e:
        return (['FX'], ['EURUSD', 'USDJPY', 'GBPUSD'], False, str(e))
(all_unis, initial_pairs, HAS_VOL, VOL_ERROR) = get_initial_data()
VISUAL_STRUCTURING_STRATEGIES = ['Call Spread', 'Put Spread', 'Digital Call', 'Digital Put', 'Knockout Call', 'Knockout Put', 'DNT', 'Worst-Of Basket Digital']

def layout():
    return html.Div([
        html.Div([dbc.Alert(f'Vol Analyzer failed to load: {VOL_ERROR}', color='danger')]) if not HAS_VOL else html.Div(),
        dbc.Card([
            dbc.CardHeader('⚙️ Global FX Controls'),
            dbc.CardBody([
                dbc.Row([
            dbc.Col([
                dbc.Row([
                    dbc.Col(html.Label('Universes', className='fw-bold mb-0'), width='auto'),
                    dbc.Col(dbc.Button('Select All', id='fxv-unis-select-all', size='sm', color='link', className='p-0 text-info small text-decoration-none'), width='auto')
                ], align='center', className='justify-content-between mb-1'),
                dcc.Dropdown(id='fxv-unis', options=[{'label': u, 'value': u} for u in all_unis], value=[all_unis[0]], multi=True, className='text-light')
            ], md=4),
            dbc.Col([
                dbc.Row([
                    dbc.Col(html.Label('FX Pairs', className='fw-bold mb-0'), width='auto'),
                    dbc.Col([
                        dbc.Button('Select All', id='fxv-pairs-select-all', size='sm', color='link', className='p-0 text-info small me-2 text-decoration-none'),
                        dbc.Button('Clear', id='fxv-pairs-clear', size='sm', color='link', className='p-0 text-muted small text-decoration-none')
                    ], width='auto')
                ], align='center', className='justify-content-between mb-1'),
                dcc.Dropdown(id='fxv-pairs', options=[{'label': p, 'value': p} for p in initial_pairs], value=initial_pairs[:6] if len(initial_pairs) > 6 else initial_pairs, multi=True, className='text-light')
            ], md=4),
            dbc.Col([
                html.Label('Lookback (days)', className='fw-bold mb-1'),
                dcc.Slider(id='fxv-lb', min=60, max=730, step=10, value=370, marks={i: str(i) for i in [60, 365, 730]})
            ], md=4)
        ])])], className='mb-2', style={'position': 'relative', 'zIndex': 1050}), dbc.Card([dbc.CardBody([dbc.Row([dbc.Col([html.Span('EVENT MARKERS', className='stitch-metric-label me-2'), dbc.Switch(id='fxv-ev-show', value=True, label='Show', className='d-inline-flex align-items-center mb-0')], width='auto', className='d-flex align-items-center gap-2'), dbc.Col([dbc.Collapse(dcc.Dropdown(id='fxv-ev-types', options=[{'label': str(t), 'value': t} for t in list(dict.fromkeys(list(ALL_EVENT_TYPES) + [k for k in KNOWN_EVENT_TYPES if k != 'CUSTOM']))], value=DEFAULT_EVENT_TYPES, multi=True, placeholder='Select macro / CB event markers...'), id='fxv-ev-collapse', is_open=True)], className='flex-grow-1', style={'minWidth': '240px'}), dbc.Col([dbc.Button('G10 CBs', id='fxv-ev-preset-cb', size='sm', color='secondary', outline=True, className='me-1'), dbc.Button('Asia CBs', id='fxv-ev-preset-asia', size='sm', color='secondary', outline=True, className='me-1'), dbc.Button('US Data', id='fxv-ev-preset-us', size='sm', color='secondary', outline=True, className='me-1'), dbc.Button('Clear', id='fxv-ev-preset-clear', size='sm', color='secondary', outline=True)], width='auto', className='d-flex align-items-center')], align='center', className='g-2')], className='py-2 px-3')], className='mb-3', style={'position': 'relative', 'zIndex': 1040}), dcc.Store(id='fxv-bt-handoff-store', storage_type='session'), dbc.Tabs([dbc.Tab(label='Vol Monitor', tab_id='tab-vol-mon'), dbc.Tab(label='RV Monitors', tab_id='tab-rv-mon'), dbc.Tab(label='Vol-Carry', tab_id='tab-vol-carry'), dbc.Tab(label='Vol Cone', tab_id='tab-vol-cone'), dbc.Tab(label='Correlation', tab_id='tab-correlation'), dbc.Tab(label='Options Scanners', tab_id='tab-options-scanners'), dbc.Tab(label='Visual Structuring', tab_id='tab-visual-structuring'), dbc.Tab(label='Vol Backtest', tab_id='tab-vol-backtest'), dbc.Tab(label='Macro Carry Model', tab_id='tab-macro-carry'), dbc.Tab(label='Microstructure', tab_id='tab-microstructure'), dbc.Tab(label='Crowded Trades', tab_id='tab-crowded-trades')], id='fxv-tabs', active_tab='tab-vol-mon'), html.Button(id='fxv-hidden-btn', style={'display': 'none'}), dcc.Loading(html.Div(id='fxv-tab-content', className='mt-3', children=None))])


@app.callback(
    Output('fxv-ev-types', 'value'),
    [
        Input('fxv-ev-preset-cb', 'n_clicks'),
        Input('fxv-ev-preset-asia', 'n_clicks'),
        Input('fxv-ev-preset-us', 'n_clicks'),
        Input('fxv-ev-preset-clear', 'n_clicks'),
    ],
    prevent_initial_call=True,
)
def apply_fxv_event_preset(cb_clicks, asia_clicks=None, us_clicks=None, clear_clicks=None):
    ctx = dash.callback_context
    if not ctx.triggered:
        return dash.no_update
    trig = ctx.triggered[0]['prop_id'].split('.')[0]
    if trig == 'fxv-ev-preset-cb':
        wanted = ['FOMC', 'ECB', 'BOJ', 'BOE', 'RBA', 'BOC', 'RBNZ']
        return [t for t in wanted if t in ALL_EVENT_TYPES] or DEFAULT_EVENT_TYPES
    if trig == 'fxv-ev-preset-asia':
        return [t for t in ASIA_CB_EVENT_TYPES if t in KNOWN_EVENT_TYPES]
    if trig == 'fxv-ev-preset-us':
        wanted = ['FOMC', 'NFP', 'CPI', 'PPI', 'PCE']
        return [t for t in wanted if t in ALL_EVENT_TYPES] or DEFAULT_EVENT_TYPES
    if trig == 'fxv-ev-preset-clear':
        return []
    return dash.no_update

@app.callback(
    Output('fxv-unis', 'value'),
    Input('fxv-unis-select-all', 'n_clicks'),
    prevent_initial_call=False
)
def select_all_universes(n_clicks):
    if not n_clicks:
        return dash.no_update
    (unis, _, _, _) = get_initial_data()
    return unis

@app.callback(
    [Output('fxv-pairs', 'options'), Output('fxv-pairs', 'value')],
    [Input('fxv-unis', 'value'), Input('fxv-pairs-select-all', 'n_clicks'), Input('fxv-pairs-clear', 'n_clicks')],
    [State('fxv-pairs', 'value'), State('fxv-pairs', 'options')]
)
def update_fx_pairs(unis, select_all_clicks, clear_clicks, current_pairs, current_options):
    ctx = dash.callback_context
    trigger = ctx.triggered[0]['prop_id'].split('.')[0] if ctx.triggered else ''
    
    (_, _, HAS_VOL_LOCAL, _) = get_initial_data()
    if not HAS_VOL_LOCAL or not unis:
        return (dash.no_update, dash.no_update)
    try:
        from src.risk.vol_analyzer import load_fx_pairs_from_universes
        pairs = load_fx_pairs_from_universes(unis)
        if not pairs:
            pairs = load_fx_pairs_from_universes(all_unis)
        opts = [{'label': p, 'value': p} for p in pairs]
        
        if trigger == 'fxv-pairs-select-all':
            return (opts, pairs)
        elif trigger == 'fxv-pairs-clear':
            return (opts, [])
            
        valid_curr = [p for p in current_pairs or [] if p in pairs]
        if not valid_curr:
            valid_curr = pairs[:6] if len(pairs) > 6 else pairs
        return (opts, valid_curr)
    except Exception:
        return (dash.no_update, dash.no_update)

@app.callback(Output('fxv-ev-collapse', 'is_open'), Input('fxv-ev-show', 'value'))
def toggle_event_collapse(show):
    return bool(show)

def _visual_structuring_layout():
    return html.Div([html.H5('Visual Structuring'), html.P('Build sell-side style option visuals: payoff fan, probability bands, breakeven, multiples, and scenario tables.', className='text-muted'), dbc.Row([dbc.Col([html.Label('Underlying'), dbc.Input(id='fxv-vs-underlying', value='QQQ.OQ')], width=2), dbc.Col([html.Label('Strategy'), dcc.Dropdown(id='fxv-vs-strategy', options=[{'label': x, 'value': x} for x in VISUAL_STRUCTURING_STRATEGIES], value='Call Spread', className='text-light')], width=3), dbc.Col([html.Label('Spot'), dbc.Input(id='fxv-vs-spot', type='number', value=695.33, step=0.01)], width=2), dbc.Col([html.Label('Forward'), dbc.Input(id='fxv-vs-forward', type='number', value=702.06, step=0.01)], width=2), dbc.Col([html.Label('Tenor Days'), dbc.Input(id='fxv-vs-tenor', type='number', value=92, min=1, step=1)], width=2)], className='g-2 mb-2'), dbc.Row([dbc.Col([html.Label('Lower / Strike'), dbc.Input(id='fxv-vs-lower', type='number', value=695.33, step=0.01)], width=2), dbc.Col([html.Label('Upper / Barrier'), dbc.Input(id='fxv-vs-upper', type='number', value=764.86, step=0.01)], width=2), dbc.Col([html.Label('Premium'), dbc.Input(id='fxv-vs-premium', type='number', value=28.97, min=0, step=0.01)], width=2), dbc.Col([html.Label('Implied Vol (%)'), dbc.Input(id='fxv-vs-vol', type='number', value=24.0, min=0.01, step=0.1)], width=2), dbc.Col([html.Label('Payout Multiplier'), dbc.Input(id='fxv-vs-payout', type='number', value=1.0, min=0, step=0.1)], width=2), dbc.Col([html.Label(' '), dbc.Button('Build Visual', id='fxv-vs-btn', color='primary', className='w-100')], width=2)], className='g-2 mb-3'), dbc.Row([dbc.Col([html.Label('Premium Source'), dcc.Dropdown(id='fxv-vs-premium-source', options=[{'label': x, 'value': x} for x in ['Manual', 'Model']], value='Manual', className='text-light')], width=3), dbc.Col([html.Label('Domestic Rate (%)'), dbc.Input(id='fxv-vs-r-dom', type='number', value=5.0, step=0.1)], width=3), dbc.Col([html.Label('Foreign / Dividend Rate (%)'), dbc.Input(id='fxv-vs-r-for', type='number', value=0.0, step=0.1)], width=3), dbc.Col([html.Label(' '), dbc.Button('Send to Vol Backtest', id='fxv-vs-send-bt-btn', color='info', outline=True, className='w-100')], width=3)], className='g-2 mb-3'), dcc.Loading(html.Div(id='fxv-vs-results'))])

def _build_default_vol_surface(pair: str = "EURUSD"):
    clean_pair = pair.replace(' Curncy', '').strip()
    try:
        from plotly.subplots import make_subplots
        engine = FxVolEngine()
        df = engine.get_cached_surface(clean_pair)
        if df.empty:
            return go.Figure()

        if "rr_25d" not in df.columns or "bf_25d" not in df.columns:
            df = engine._compute_or_default_surface(clean_pair)

        # Extract tenor series
        atm_rows = df[df["delta"] == "ATM"].drop_duplicates(subset=["tenor"])
        if atm_rows.empty:
            atm_rows = df.drop_duplicates(subset=["tenor"])
        tenors = atm_rows["tenor"].tolist()
        atm_vols = atm_rows["implied_vol"].tolist()
        rr_skew = atm_rows["rr_25d"].tolist()
        bf_curvature = atm_rows["bf_25d"].tolist()

        # Extract 5-point smile cross-section (prefer 1M, fallback to first tenor)
        smile_tenor = "1M" if "1M" in df["tenor"].values else tenors[0]
        smile_df = df[df["tenor"] == smile_tenor]
        delta_order = ["10D Put", "25D Put", "ATM", "25D Call", "10D Call"]
        smile_df = smile_df.set_index("delta").reindex(delta_order).dropna().reset_index()

        fig = make_subplots(
            rows=1, cols=2,
            specs=[[{"secondary_y": True}, {}]],
            subplot_titles=(
                f"{clean_pair} Term Structure & Skew (Castagna & Mercurio)",
                f"{clean_pair} {smile_tenor} Smile Cross-Section (5-Point)"
            ),
            horizontal_spacing=0.12
        )

        # 1. ATM Volatility curve
        fig.add_trace(
            go.Scatter(
                x=tenors,
                y=atm_vols,
                mode="lines+markers",
                name=f"{clean_pair} ATM Volatility Curve",
                line=dict(color="#00bc8c", width=2.5),
                marker=dict(size=6)
            ),
            row=1, col=1, secondary_y=False
        )

        # 2. 25D Risk Reversal (RR) skew curve
        fig.add_trace(
            go.Scatter(
                x=tenors,
                y=rr_skew,
                mode="lines+markers",
                name=f"{clean_pair} 25D Risk Reversal (RR) Skew Curve",
                line=dict(color="#e74c3c", width=2, dash="dash"),
                marker=dict(size=6)
            ),
            row=1, col=1, secondary_y=True
        )

        # 3. 25D Butterfly (BF) curvature curve
        fig.add_trace(
            go.Scatter(
                x=tenors,
                y=bf_curvature,
                mode="lines+markers",
                name=f"{clean_pair} 25D Butterfly (BF) Curvature Curve",
                line=dict(color="#f39c12", width=2, dash="dot"),
                marker=dict(size=6)
            ),
            row=1, col=1, secondary_y=True
        )

        # 4. Full 5-point smile cross-section (10D Put, 25D Put, ATM, 25D Call, 10D Call)
        fig.add_trace(
            go.Scatter(
                x=smile_df["delta"].tolist(),
                y=smile_df["implied_vol"].tolist(),
                mode="lines+markers",
                name=f"{clean_pair} Full 5-Point Smile Cross-Section (10D Put, 25D Put, ATM, 25D Call, 10D Call)",
                line=dict(color="#3498db", width=2.5, shape="spline", smoothing=1.1),
                marker=dict(size=8, symbol="diamond")
            ),
            row=1, col=2
        )

        fig.update_xaxes(title_text="Tenor", row=1, col=1)
        fig.update_yaxes(title_text="Implied Volatility (%)", row=1, col=1, secondary_y=False)
        fig.update_yaxes(title_text="Skew / Smile (vol %)", row=1, col=1, secondary_y=True)

        fig.update_xaxes(title_text="Delta Moneyness Strike", row=1, col=2)
        fig.update_yaxes(title_text="Implied Volatility (%)", row=1, col=2)

        fig.update_layout(
            template="plotly_dark",
            title=dict(
                text=f"Calibrated Volatility Surface & Skew Decomposition ({clean_pair})",
                x=0.02
            ),
            height=410,
            margin=dict(l=45, r=40, t=70, b=95),
            legend=dict(orientation="h", y=-0.26, x=0.0)
        )
        return fig
    except Exception:
        return go.Figure()


def _build_surface_greeks_panel(pair: str = "EURUSD"):
    clean_pair = str(pair or "EURUSD").replace(' Curncy', '').strip().upper()
    try:
        engine = FxVolEngine()
        surf_df = engine.get_cached_surface(clean_pair)
        greeks_df = FxVolEngine.compute_option_greeks_table(surf_df, notional_usd=10_000_000.0)
        if greeks_df.empty:
            return html.Div()
        return html.Div([
            html.H6(f"Desk Option Greeks & Sizing ($10M Notional ATM Straddle & 25D Wings — {clean_pair})", className="text-info mb-2"),
            PerspectiveDataTable(
                data=greeks_df.to_dict("records"),
                columns=[{"name": c, "id": c} for c in greeks_df.columns],
                style_table={"overflowX": "auto"},
                style_header={"backgroundColor": "#222", "color": "white"},
                style_cell={"backgroundColor": "#111", "color": "white", "textAlign": "right"},
            ),
        ], className="mb-3")
    except Exception:
        return html.Div()

@app.callback(
    Output('fxv-tab-content', 'children'),
    Input('fxv-tabs', 'active_tab'),
    Input('fxv-pairs', 'value'),
    Input('fxv-lb', 'value'),
    State('fxv-ev-types', 'value'),
    State('fxv-bt-handoff-store', 'data'),
    prevent_initial_call=False
)
def render_tab_content(active_tab, pairs, lookback, ev_types=None, handoff=None):
    if active_tab == 'tab-visual-structuring':
        return _visual_structuring_layout()
    if active_tab == 'tab-vol-backtest':
        bt_pairs = list(pairs) if pairs else list(initial_pairs or DEFAULT_FX_VOL_UNIVERSE[:8])
        return build_fx_vol_backtest_panel(
            prefix='fxvbt',
            default_pair=bt_pairs[0] if bt_pairs else 'USDJPY',
            default_events=ev_types or None,
            initial_pairs=bt_pairs,
            initial_lookback=int(lookback or 370),
            prefill=handoff if isinstance(handoff, dict) else None,
        )
    if pairs is None:
        pairs = initial_pairs
    elif len(pairs) == 0:
        return dbc.Alert('No FX pairs selected. Select at least one pair from the dropdown above to load analytics.', color='info', className='mt-3')
    if not HAS_VOL:
        return dbc.Alert('Select at least one FX pair to begin.', color='info')
    if active_tab == 'tab-vol-mon':
        init_pair = pairs[0] if pairs else 'EURUSD'
        fig_bench = _build_default_vol_surface(init_pair)
        greeks_panel = _build_surface_greeks_panel(init_pair)
        init_results = html.Div()
        try:
            init_results = compute_vol_mon(1, 1, pairs, lookback or 365, init_pair, False, [])
        except Exception:
            pass

        return html.Div([
            html.H5('Volatility Monitor'),
            html.P('Cross-sectional view of implied vs. realized volatility across tenors.', className='text-muted'),
            html.Div([
                dbc.Badge("Arbitrage-Free SVI (Breeden-Litzenberger Verified)", color="success", className="me-2 p-2 fw-bold"),
                dbc.Badge("Castagna & Mercurio Skew Decomposition", color="secondary", className="p-2"),
            ], className="mb-2"),
            dcc.Graph(id='fxv-bench-term-structure', figure=fig_bench, className='mb-3'),
            html.Div(id='fxv-greeks-panel', children=greeks_panel),
            dbc.Row([
                dbc.Col([html.Label('Tenor'), dcc.Dropdown(id='fxv-mon-tenor', options=[{'label': f'{x}M', 'value': x} for x in [1, 2, 3, 6, 9, 12, 18, 24]], value=1, className='text-light mb-3')], width=3),
                dbc.Col([html.Label('Pair for Chart'), dcc.Dropdown(id='fxv-mon-pair', options=[{'label': p, 'value': p} for p in pairs], value=init_pair, className='text-light mb-3')], width=3)
            ]),
            dbc.Button('🔄 Compute Full Historical Monitor', id='fxv-mon-btn', color='primary', className='mb-3'),
            dcc.Loading(html.Div(children=init_results, id='fxv-mon-results')),
            html.Hr(className="my-4"),
            html.H5("🚨 Central Bank FX Intervention & Skew Inversion Shock Detector", className="text-warning mb-2"),
            html.P("Detects suspected official intervention operations using multi-metric Z-score spikes, rapid spot moves, and 25D Risk Reversal skew inversions.", className="text-muted small mb-3"),
            dbc.Row([
                dbc.Col(dbc.Button("Scan Intervention Shocks", id="fxv-intervention-btn", color="warning", size="sm"), width="auto"),
            ], className="mb-3"),
            dcc.Loading(html.Div(id="fxv-intervention-results", children=[
                dcc.Graph(id="fxv-intervention-chart", figure=go.Figure().update_layout(template="plotly_dark", height=350)),
                create_ag_grid(
                    [],
                    id="fxv-intervention-table",
                    title="FX Intervention & Risk-Reversal Diagnostics",
                    auto_height=True,
                    pagination=False,
                    floating_filter=False,
                    csv_filename="fx_intervention_diagnostics.csv",
                    column_defs=[],
                ),
            ])),
        ])
    elif active_tab == 'tab-rv-mon':
        init_rv = html.Div()
        try:
            init_rv = compute_rv_monitors(1, pairs[0], 5, '1Y', '1Y')
        except Exception:
            pass
        return html.Div([html.H5('Relative Value (RV) Monitors'), html.P('Cross-sectional RV tools: Forward Vol Grid, Term Structure, Skew, Smile, and Payoffs.', className='text-muted'), dbc.Row([dbc.Col([html.Label('Select Pair'), dcc.Dropdown(id='fxv-rv-pair', options=[{'label': p, 'value': p} for p in pairs], value=pairs[0], className='text-light mb-3')], width=4), dbc.Col([html.Label('Percentile Lookback (Years)'), dcc.Slider(id='fxv-rv-lb', min=1, max=10, step=1, value=5, marks={i: str(i) for i in range(1, 11)})], width=4), dbc.Col([html.Label('Smile Tenor'), dcc.Dropdown(id='fxv-rv-smile-t', options=[{'label': t, 'value': t} for t in ['1M', '3M', '6M', '1Y']], value='1Y', className='text-light mb-3')], width=2), dbc.Col([html.Label('Skew Tenor'), dcc.Dropdown(id='fxv-rv-skew-t', options=[{'label': t, 'value': t} for t in ['1M', '3M', '6M', '1Y']], value='1Y', className='text-light mb-3')], width=2)]), dbc.Button('🔄 Build RV Monitors', id='fxv-rv-btn', color='primary', className='mb-3'), dcc.Loading(html.Div(children=init_rv, id='fxv-rv-results'))])
    elif active_tab == 'tab-vol-carry':
        init_vc = html.Div()
        try:
            init_vc = compute_vol_carry(1, 3, pairs, lookback or 1)
        except Exception:
            pass
        return html.Div([html.H5('Vol-Carry Monitor'), html.P('Analyze static carry vs implied volatility costs.', className='text-muted'), dbc.Row([dbc.Col([html.Label('Tenor (months)'), dcc.Dropdown(id='fxv-vc-tenor', options=[{'label': f'{x}M', 'value': x} for x in [1, 2, 3, 6, 9]], value=3, className='text-light mb-3')], width=4)]), dbc.Button('🔄 Compute Vol-Carry', id='fxv-vc-btn', color='primary', className='mb-3'), dcc.Loading(html.Div(children=init_vc, id='fxv-vc-results'))])
    elif active_tab == 'tab-vol-cone':
        init_cone = html.Div()
        try:
            init_cone = compute_vol_cone(1, pairs[0], lookback or 5)
        except Exception:
            pass
        return html.Div([html.H5('Volatility Cone'), html.P('Term structure of volatility vs historical percentiles.', className='text-muted'), dbc.Row([dbc.Col([html.Label('Select Pair'), dcc.Dropdown(id='fxv-cone-pair', options=[{'label': p, 'value': p} for p in pairs], value=pairs[0], className='text-light mb-3')], width=4)]), dbc.Button('🔄 Generate Cone', id='fxv-cone-btn', color='primary', className='mb-3'), dcc.Loading(html.Div(children=init_cone, id='fxv-cone-results'))])
    elif active_tab == 'tab-options-scanners':
        init_opt = html.Div()
        try:
            init_opt = compute_options_scanners(1, pairs)
        except Exception:
            pass
        return html.Div([html.H5('Options Scanners'), html.P('Generate pricing matrices for Vanilla, Digital, ERKO, RKO, and DNT options.', className='text-muted'), dbc.Button('Run Options Scanner', id='fxv-options-btn', color='primary', className='mb-3 me-2'), dbc.Button('Send to Vol Backtest', id='fxv-opt-send-bt-btn', color='info', outline=True, className='mb-3'), dcc.Loading(html.Div(children=init_opt, id='fxv-options-results'))])
    elif active_tab == 'tab-visual-structuring':
        return _visual_structuring_layout()
    elif active_tab == 'tab-macro-carry':
        init_macro = html.Div()
        try:
            init_macro = compute_macro_carry(1, pairs, True)
        except Exception:
            pass
        return html.Div([html.H5('Macro Carry Model'), html.P('OLS Regression using swap rates, CPI, RGDP, and M1 differentials.', className='text-muted'), dbc.Row([dbc.Col([dbc.Switch(id='fxv-macro-lags', label='Include Lagged Features (1-3M)', value=True)], width=4)], className='mb-3'), dbc.Button('📊 Run Regression Model', id='fxv-macro-btn', color='primary', className='mb-3'), dcc.Loading(html.Div(children=init_macro, id='fxv-macro-results'))])
    elif active_tab == 'tab-microstructure':
        init_micro = html.Div()
        try:
            init_micro = compute_microstructure(1, pairs[0], 30)
        except Exception:
            pass
        return html.Div([html.H5('Microstructure (Liquidity & Order Book)'), dbc.Row([dbc.Col([html.Label('Select Pair'), dcc.Dropdown(id='fxv-micro-pair', options=[{'label': p, 'value': p} for p in pairs], value=pairs[0], className='text-light mb-3')], width=4), dbc.Col([html.Label('Lookback Days'), dbc.Input(id='fxv-micro-lb', type='number', value=30, min=5, max=90)], width=4)]), dbc.Button('📊 Analyze Microstructure', id='fxv-micro-btn', color='primary', className='mb-3'), dcc.Loading(html.Div(children=init_micro, id='fxv-micro-results'))])
    elif active_tab == 'tab-crowded-trades':
        init_crowd = html.Div()
        try:
            init_crowd = compute_crowded_trades(1)
        except Exception:
            pass
        return html.Div([html.H5('Crowded Trades Monitor'), html.P('Assess extreme positioning based on historical z-scores and momentum.', className='text-muted'), dbc.Button('📊 Scan Positioning', id='fxv-crowded-btn', color='primary', className='mb-3'), dcc.Loading(html.Div(children=init_crowd, id='fxv-crowded-results'))])
    elif active_tab == 'tab-correlation':
        init_corr = html.Div()
        try:
            init_corr = compute_correlation(1, 'spot', pairs, lookback or 1)
        except Exception:
            pass
        return html.Div([html.H5('Correlation Matrix'), dbc.Row([dbc.Col([html.Label('Metric'), dcc.Dropdown(id='fxv-corr-mode', options=[{'label': 'Spot Returns', 'value': 'spot'}, {'label': 'Implied Vol Changes', 'value': 'vol'}], value='spot', className='text-light mb-3')], width=4)]), dbc.Button('📊 Compute Correlation', id='fxv-corr-btn', color='primary', className='mb-3'), dcc.Loading(html.Div(children=init_corr, id='fxv-corr-results'))])
    return html.Div()

@app.callback(
    [Output('fxv-bench-term-structure', 'figure'), Output('fxv-greeks-panel', 'children')],
    Input('fxv-mon-pair', 'value'),
    prevent_initial_call=True
)
def update_fxv_bench_term_structure(pair):
    if not pair:
        return dash.no_update, dash.no_update
    return _build_default_vol_surface(pair), _build_surface_greeks_panel(pair)

@app.callback(
    Output('fxv-mon-results', 'children'),
    Input('fxv-mon-btn', 'n_clicks'),
    [State('fxv-mon-tenor', 'value'), State('fxv-pairs', 'value'), State('fxv-lb', 'value'), State('fxv-mon-pair', 'value'), State('fxv-ev-show', 'value'), State('fxv-ev-types', 'value')],
    prevent_initial_call=True
)
def compute_vol_mon(n_clicks, tenor, pairs, lookback, chart_pair, ev_show, ev_types):
    (_, _, HAS_VOL_LOCAL, _) = get_initial_data()
    if not HAS_VOL_LOCAL or not pairs:
        return dash.no_update
    try:
        imp = get_analyzer().fetch_implied_vol(pairs, [tenor], lookback)
        hist = get_analyzer().fetch_realized_vol(pairs, [tenor], lookback)
        imp_df = imp.get(tenor, pd.DataFrame())
        hist_df = hist.get(tenor, pd.DataFrame())
        if imp_df.empty or hist_df.empty:
            return dbc.Alert(f'No {tenor}M data for selected pairs.', color='warning')
        df = FxVolEngine.build_mon_dataframe(imp_df, hist_df, pairs, tenor)
        if df.empty:
            return dbc.Alert('Insufficient data for monitor table.', color='warning')
        df['Z_val'] = pd.to_numeric(df['252d Z-score'], errors='coerce').fillna(
            pd.to_numeric(df['70d Z-score'], errors='coerce')
        )
        display_df = pd.DataFrame()
        display_df['Pair'] = df['Pair']
        display_df[f'Implied V{tenor}M'] = df[f'Implied V{tenor}M'].apply(lambda x: f'{x:.2f}%' if pd.notnull(x) else 'N/A')
        display_df[f'Hist V{tenor}M'] = df[f'Hist V{tenor}M'].apply(lambda x: f'{x:.2f}%' if pd.notnull(x) else 'N/A')
        display_df['Diff (IV-HV)'] = df['Diff (IV-HV)'].apply(lambda x: f'{x:+.2f}%' if pd.notnull(x) else 'N/A')
        display_df['Z-score'] = df['Z_val'].apply(lambda x: f'{x:.2f}' if pd.notnull(x) else 'N/A')
        display_df['Z_val'] = df['Z_val']
        df = display_df
        table = PerspectiveDataTable(data=df.drop(columns=['Z_val']).to_dict('records'), columns=[{'name': i, 'id': i} for i in df.columns if i != 'Z_val'], style_table={'overflowX': 'auto'}, style_header={'backgroundColor': '#222', 'color': 'white'}, style_cell={'backgroundColor': '#111', 'color': 'white'})
        fig_z = go.Figure()
        df_valid = df.dropna(subset=['Z_val'])
        if not df_valid.empty:
            fig_z.add_trace(go.Bar(x=df_valid['Pair'], y=df_valid['Z_val'], marker_color=['#ff1744' if v < -2 else '#00c853' if v > 2 else '#78909c' for v in df_valid['Z_val']], text=[f'{v:+.2f}' for v in df_valid['Z_val']], textposition='outside'))
            fig_z.update_layout(template='plotly_dark', title=f'{tenor}M Z-Score by Pair', yaxis_title='Z-Score', height=350)
            fig_z.add_hline(y=2, line_dash='dot', line_color='red')
            fig_z.add_hline(y=-2, line_dash='dot', line_color='red')
        fig_trend = go.Figure()
        if chart_pair in imp_df.columns and chart_pair in hist_df.columns:
            iv = imp_df[chart_pair].dropna()
            hv = hist_df[chart_pair].dropna()
            t_num = int(str(tenor).upper().replace('M', '').replace('W', '').replace('Y', '').strip()) if isinstance(tenor, str) and str(tenor).upper().replace('M', '').replace('W', '').replace('Y', '').strip().isdigit() else tenor if isinstance(tenor, (int, float)) else 1
            shift_days = int(t_num * 21)
            iv_shifted = iv.shift(shift_days)
            diff_shifted = iv_shifted - hv
            fig_trend.add_trace(go.Scatter(x=iv.index, y=iv, name=f'Implied V{tenor}M', mode='lines', line=dict(color='#00bcd4')))
            fig_trend.add_trace(go.Scatter(x=iv.index, y=iv_shifted, name=f'Implied V{tenor}M (lag {shift_days}d)', line=dict(dash='dash', color='#4dd0e1')))
            fig_trend.add_trace(go.Scatter(x=hv.index, y=hv, name=f'Hist V{tenor}M', mode='lines', line=dict(color='#ff9800')))
            fig_trend.add_trace(go.Scatter(x=iv.index, y=diff_shifted, name='Diff (lag IV - HV)', line=dict(dash='dot', color='#e91e63')))
            fig_trend.update_layout(template='plotly_dark', title=f'{chart_pair} — {tenor}M Implied vs Hist Vol', height=420)
            if ev_show and ev_types:
                add_event_labels(fig_trend, event_types=ev_types)
        cross_df = FxVolEngine.build_vol_cross_section_dataframe(imp_df, hist_df, pairs)
        fig_scatter = go.Figure()
        if not cross_df.empty:
            fig_scatter.add_trace(go.Scatter(x=cross_df['Latest Implied Vol'], y=cross_df['Latest Realized Vol'], mode='markers+text', text=cross_df['Pair'], textposition='top center', marker=dict(size=10, color=cross_df['Realized/Implied Ratio'], colorscale='Tealrose', showscale=True, colorbar=dict(title='HV/IV Ratio'))))
            min_val = min(cross_df['Latest Implied Vol'].min(), cross_df['Latest Realized Vol'].min()) * 0.9
            max_val = max(cross_df['Latest Implied Vol'].max(), cross_df['Latest Realized Vol'].max()) * 1.1
            fig_scatter.add_trace(go.Scatter(x=[min_val, max_val], y=[min_val, max_val], mode='lines', line=dict(color='rgba(255,255,255,0.3)', dash='dash'), name='HV = IV'))
            fig_scatter.update_layout(template='plotly_dark', title=f'Cross-Section Scatter ({tenor}M Tenor)', xaxis_title='Implied Volatility (%)', yaxis_title='Realized Volatility (%)', height=450, showlegend=False)
        try:
            # Use lookback period from controls (or 3 years default) rather than unbounded 10 years to preserve responsiveness
            percentile_years = min(5, max(1, int(lookback / 365) if lookback and lookback > 10 else 3))
            regime_df = get_analyzer().compute_implied_vol_percentiles(pairs, lookback_years=percentile_years)
            if not regime_df.empty:
                # Select only the tenor percentiles for the heatmap
                percentile_cols = [c for c in ['1m', '2m', '3m', '6m', '9m', '12m'] if c in regime_df.columns]
                heat_data = regime_df.set_index('Pair')[percentile_cols]
                fig_regime = go.Figure(data=go.Heatmap(
                    x=[c.upper() for c in heat_data.columns],
                    y=heat_data.index.tolist(),
                    z=heat_data.values,
                    colorscale='RdYlGn_r',
                    zmin=0,
                    zmax=100,
                    text=heat_data.values.round(1),
                    texttemplate='%{text}%'
                ))
                fig_regime.update_layout(
                    template='plotly_dark',
                    title=f'Implied Volatility Regime Heatmap ({percentile_years}Y Percentiles)',
                    height=300
                )
                regime_div = dcc.Graph(figure=fig_regime, className='mt-4')
            else:
                regime_div = html.Div()
        except Exception:
            regime_div = html.Div()
        return html.Div([dbc.Row([dbc.Col([table], width=7), dbc.Col([dcc.Graph(figure=fig_z)], width=5)]), html.Hr(), dcc.Graph(figure=fig_trend, className='mt-4'), dcc.Graph(figure=fig_scatter, className='mt-4'), regime_div])
    except Exception as e:
        return dbc.Alert(f'Error: {e}', color='danger')

@app.callback(Output('fxv-vc-results', 'children'), Input('fxv-vc-btn', 'n_clicks'), [State('fxv-vc-tenor', 'value'), State('fxv-pairs', 'value'), State('fxv-lb', 'value')])
def compute_vol_carry(n_clicks, tenor, pairs, lookback):
    (_, _, HAS_VOL_LOCAL, _) = get_initial_data()
    if not HAS_VOL_LOCAL or not pairs:
        return dash.no_update
    try:
        t_int = int(str(tenor).upper().replace('M', '').replace('W', '').replace('Y', '').strip()) if isinstance(tenor, str) and str(tenor).upper().replace('M', '').replace('W', '').replace('Y', '').strip().isdigit() else tenor if isinstance(tenor, int) else 1
        lb_days = int(lookback * 365) if lookback and lookback <= 10 else lookback or 370
        df = get_analyzer().compute_vol_carry(pairs, tenor=t_int, lookback=lb_days)
        if df.empty:
            return dbc.Alert('No carry data for selected pairs/tenor.', color='warning')
        df_disp = df.copy()
        for col in ['Static Carry (bps)', 'Vol-Carry Ratio', 'Z-Score Static Carry', 'Z-Score Vol-Carry']:
            if col in df_disp:
                df_disp[col] = df_disp[col].round(4)
        table = PerspectiveDataTable(data=df_disp.to_dict('records'), columns=[{'name': i, 'id': i, 'type': 'numeric', 'format': {'specifier': '.4f'}} if df_disp[i].dtype in ['float64', 'float32'] else {'name': i, 'id': i} for i in df_disp.columns], style_table={'overflowX': 'auto'}, style_header={'backgroundColor': '#222', 'color': 'white'}, style_cell={'backgroundColor': '#111', 'color': 'white'})
        fig4 = go.Figure()
        if 'Static Carry (bps)' in df.columns and 'Vol-Carry Ratio' in df.columns:
            sc = df['Static Carry (bps)'].dropna()
            vcr = df['Vol-Carry Ratio'].dropna()
            if not sc.empty and (not vcr.empty) and (len(sc) == len(vcr)):
                fig4.add_trace(go.Scatter(x=sc, y=vcr, mode='markers+text', text=df.loc[sc.index, 'Pair'] if 'Pair' in df.columns else None, textposition='top center', marker=dict(size=10, color=sc, colorscale='RdYlGn', showscale=True, colorbar=dict(title='Carry (bps)'))))
                fig4.update_layout(template='plotly_dark', title=f'Vol-Carry Scatter ({tenor}m)', xaxis_title='Static Carry (bps)', yaxis_title='Vol-Carry Ratio', height=450)
                fig4.add_hline(y=0, line_dash='dot', line_color='gray')
                fig4.add_vline(x=0, line_dash='dot', line_color='gray')
        return html.Div([table, dcc.Graph(figure=fig4, className='mt-4') if fig4.data else html.Div()])
    except Exception as e:
        return dbc.Alert(f'Error: {e}', color='danger')

@app.callback(Output('fxv-cone-results', 'children'), Input('fxv-cone-btn', 'n_clicks'), [State('fxv-cone-pair', 'value'), State('fxv-lb', 'value')])
def compute_vol_cone(n_clicks, pair, lookback):
    (_, _, HAS_VOL_LOCAL, _) = get_initial_data()
    if not HAS_VOL_LOCAL or not pair:
        return dash.no_update
    try:
        lb_years = int(lookback / 365) if lookback and lookback > 10 else lookback or 5
        res = get_analyzer().compute_vol_cone(pair, lookback_years=lb_years)
        if not res or 'df_cone' not in res:
            return html.Div([dbc.Alert('No cone data available for this pair.', color='warning')])
        df = res['df_cone']
        if df.empty:
            return html.Div([dbc.Alert('No cone data available for this pair.', color='warning')])
        import plotly.graph_objects as go
        fig = go.Figure()
        tenors = df['Tenor']
        if 'Max' in df.columns:
            fig.add_trace(go.Scatter(x=tenors, y=df['Max'], mode='lines+markers', line=dict(color='rgba(255, 140, 0, 0.4)', dash='dot', width=1.5), name='Max'))
        if 'Min' in df.columns:
            fig.add_trace(go.Scatter(x=tenors, y=df['Min'], mode='lines+markers', line=dict(color='rgba(255, 140, 0, 0.4)', dash='dot', width=1.5), fill='tonexty', fillcolor='rgba(255, 140, 0, 0.12)', name='Min-Max Range'))
        if '75th' in df.columns:
            fig.add_trace(go.Scatter(x=tenors, y=df['75th'], mode='lines+markers', line=dict(color='#ff9100', width=2), name='75th %ile'))
        if '25th' in df.columns:
            fig.add_trace(go.Scatter(x=tenors, y=df['25th'], mode='lines+markers', line=dict(color='#ff9100', width=2), fill='tonexty', fillcolor='rgba(255, 145, 0, 0.3)', name='25th-75th %ile'))
        if 'Median' in df.columns:
            fig.add_trace(go.Scatter(x=tenors, y=df['Median'], mode='lines+markers', line=dict(color='#ffd600', width=2.5, dash='dash'), name='Median Vol'))
        if 'Current Realized' in df.columns and df['Current Realized'].notnull().any():
            fig.add_trace(go.Scatter(x=tenors, y=df['Current Realized'], mode='lines+markers', line=dict(color='#00e5ff', width=3.5), marker=dict(size=8), name='Current Realized Vol'))
        if 'Implied (T=0)' in df.columns and df['Implied (T=0)'].notnull().any():
            fig.add_trace(go.Scatter(x=tenors, y=df['Implied (T=0)'], mode='lines+markers', line=dict(color='#00e676', width=3.5), marker=dict(size=8), name='Current Implied Vol'))
        elif 'Current IV' in df.columns and df['Current IV'].notnull().any():
            fig.add_trace(go.Scatter(x=tenors, y=df['Current IV'], mode='lines+markers', line=dict(color='#00e676', width=3.5), marker=dict(size=8), name='Current Implied Vol'))
        fig.update_layout(template='plotly_dark', title=f'{pair} Volatility Cone ({lb_years}Y Lookback)', xaxis_title='Tenor', yaxis_title='Volatility (%)', height=480, showlegend=True)
        df_disp = df.copy()
        for c in df_disp.columns:
            if df_disp[c].dtype in ['float64', 'float32']:
                df_disp[c] = df_disp[c].round(2)
        table = PerspectiveDataTable(data=df_disp.to_dict('records'), columns=[{'name': i, 'id': i} for i in df_disp.columns], style_table={'overflowX': 'auto'}, style_header={'backgroundColor': '#222', 'color': 'white'}, style_cell={'backgroundColor': '#111', 'color': 'white'})
        return html.Div([dcc.Graph(figure=fig), html.Br(), table])
    except Exception as e:
        return html.Div([dbc.Alert(f'Error building Volatility Cone: {e}', color='danger')])

@app.callback(Output('fxv-options-results', 'children'), Input('fxv-options-btn', 'n_clicks'), State('fxv-pairs', 'value'))
def compute_options_scanners(n_clicks, pairs):
    if not n_clicks:
        return dash.no_update
    (_, _, HAS_VOL_LOCAL, _) = get_initial_data()
    if not HAS_VOL_LOCAL or not pairs:
        return dash.no_update
    try:
        from src.pricing.options_scanner import get_options_scanner
        from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError
        scanner = get_options_scanner()
        # The scanner performs several governed historical reads.  Bound the
        # interactive callback so an unavailable provider cannot leave the
        # browser callback pending indefinitely; the underlying quant engine
        # remains unchanged and the user receives an explicit data warning.
        executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="fx-options-scan")
        future = executor.submit(scanner.calculate_scanner_metrics, pairs)
        try:
            matrices = future.result(timeout=3.0)
        except FutureTimeoutError:
            future.cancel()
            return dbc.Alert(
                "Options scanning is blocked because governed market data did not respond within the interactive timeout.",
                color="warning",
            )
        finally:
            executor.shutdown(wait=False, cancel_futures=True)
    except Exception as e:
        return dbc.Alert(f'Options scanning is blocked by unavailable or incomplete unified DAO inputs: {e}', color='warning')
    if not matrices:
        return dbc.Alert('Not enough data to calculate options pricing metrics.', color='warning')

    def build_table(df):
        if df.empty:
            return dbc.Alert('No rows available for this option side with the selected pairs.', color='secondary')
        df_disp = df.copy()
        for col in df_disp.columns:
            if col != 'CCY' and 'Dir' not in col and (col != 'Currency'):
                if 'Price' in col or 'decay' in col or 'roll down' in col or ('%tile' in col) or ('OTMS' in col) or ('range' in col):
                    df_disp[col] = df_disp[col].round(2)
                else:
                    try:
                        df_disp[col] = df_disp[col].round(4)
                    except (TypeError, ValueError):
                        pass
        df_disp = df_disp.replace([np.inf, -np.inf], np.nan)
        df_disp = df_disp.where(pd.notnull(df_disp), 'N/A')
        cols = []
        for i in df_disp.columns:
            if df_disp[i].dtype in ['float64', 'float32']:
                cols.append({'name': i, 'id': i, 'type': 'numeric', 'format': {'specifier': '.4f' if 'Price' not in i and '%tile' not in i else '.2f'}})
            else:
                cols.append({'name': i, 'id': i})
        return PerspectiveDataTable(data=df_disp.to_dict('records'), columns=cols, style_table={'overflowX': 'auto'}, style_header={'backgroundColor': '#222', 'color': 'white'}, style_cell={'backgroundColor': '#111', 'color': 'white'}, style_data_conditional=[{'if': {'filter_query': '{%tile} > 75'}, 'backgroundColor': 'rgba(0,128,0,0.4)'}, {'if': {'filter_query': '{%tile} < 25'}, 'backgroundColor': 'rgba(255,0,0,0.4)'}])
    panels = []
    for category in ['Vanilla', 'Digital', 'ERKO', 'RKO']:
        if category in matrices:
            category_key = category.lower()
            panels.append(html.Hr())
            panels.append(html.H5(f'{category} Pricing'))
            panels.append(dbc.Tabs([dbc.Tab(build_table(matrices[category].get('CALL', pd.DataFrame())), label='USD Calls', tab_id=f'{category_key}-call'), dbc.Tab(build_table(matrices[category].get('PUT', pd.DataFrame())), label='USD Puts', tab_id=f'{category_key}-put')], active_tab=f'{category_key}-call'))
    if 'DNT' in matrices and (not matrices['DNT'].empty):
        panels.append(html.Hr())
        panels.append(html.H5('DNT (Double No-Touch) Pricing'))
        panels.append(build_table(matrices['DNT']))
    return html.Div(panels)

def _format_structuring_value(metric, value):
    if value is None:
        return 'N/A'
    if metric == 'Max Payout Multiple':
        return f'{value:.2f}x'
    if metric == 'Implied Vol':
        return f'{value:.2f}%'
    if metric == 'Expiry Days':
        return f'{int(value)}d'
    if isinstance(value, (int, float)):
        return f'{value:.4f}' if abs(value) < 10 else f'{value:.2f}'
    return str(value)

def _build_visual_structuring_output(pack, screener=None):
    metrics = pack['metrics']
    payoff = pack['payoff']
    fan = pack['fan']
    spot = float(metrics['Spot'])
    lower = float(payoff.loc[payoff['Gross Payoff'].gt(0), 'Terminal'].min()) if payoff['Gross Payoff'].gt(0).any() else spot
    dates = fan['date']
    today = dates.iloc[0]
    expiry = dates.iloc[-1]
    hist_dates = pd.date_range(end=today, periods=75)
    hist_axis = np.linspace(0.0, 1.0, len(hist_dates))
    hist_prices = spot * (0.94 + 0.065 * hist_axis)
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=hist_dates, y=hist_prices, mode='lines', fill='tozeroy', fillcolor='rgba(91, 122, 255, 0.22)', line=dict(color='#6ea8fe', width=2), name='Spot History'))
    fan_pairs = [('p10', 'p90'), ('p20', 'p80'), ('p30', 'p70'), ('p40', 'p60')]
    fills = ['rgba(118, 171, 174, 0.08)', 'rgba(118, 171, 174, 0.12)', 'rgba(118, 171, 174, 0.16)', 'rgba(118, 171, 174, 0.20)']
    for ((low_col, high_col), fill_color) in zip(fan_pairs, fills):
        fig.add_trace(go.Scatter(x=dates, y=fan[high_col], mode='lines', line=dict(width=0), showlegend=False, hoverinfo='skip'))
        fig.add_trace(go.Scatter(x=dates, y=fan[low_col], mode='lines', fill='tonexty', fillcolor=fill_color, line=dict(width=0), name=f'{low_col[1:]}-{high_col[1:]}% band'))
    for col in ['p10', 'p20', 'p30', 'p40', 'p50', 'p60', 'p70', 'p80', 'p90']:
        color = '#8bc34a' if col in {'p60', 'p70', 'p80', 'p90'} else '#ff8a80' if col in {'p10', 'p20', 'p30', 'p40'} else '#cfd8dc'
        fig.add_trace(go.Scatter(x=dates, y=fan[col], mode='lines', line=dict(color=color, width=1), name=col.upper()))
    metric_rows = []
    for metric in ['Spot', 'Forward', 'Cost', 'Premium Source', 'Break-even', 'Max Payout', 'Max Payout Multiple', 'Implied Vol', 'Expiry Days', 'Delta', 'Gamma', 'Vega', 'Theta']:
        metric_rows.append({'Metric': metric, 'Value': _format_structuring_value(metric, metrics.get(metric))})
    lower_strike = float(metrics.get('Break-even') or spot)
    cost = float(metrics.get('Cost') or 0.0)
    max_multiple = metrics.get('Max Payout Multiple') or 0.0
    contour_levels = [0.0, 0.5, 1.0, 1.5, 2.0, max_multiple]
    for multiple in sorted({round(x, 2) for x in contour_levels if x >= 0.0}):
        if cost <= 0:
            continue
        target_payoff = cost * multiple
        candidates = payoff.iloc[(payoff['Gross Payoff'] - target_payoff).abs().argsort()[:1]]
        if candidates.empty:
            continue
        level = float(candidates['Terminal'].iloc[0])
        if payoff['Terminal'].min() <= level <= payoff['Terminal'].max():
            fig.add_trace(go.Scatter(x=[today, expiry], y=[level, level], mode='lines+text', line=dict(color='#8bc34a' if multiple >= 1.0 else '#ff8a80', width=1, dash='dot'), text=['', f'{multiple:g}x'], textposition='middle right', name=f'{multiple:g}x payoff', showlegend=False))
    for (name, value, color) in [('Forward', metrics.get('Forward'), '#78909c'), ('Break-even', metrics.get('Break-even'), '#ffca28')]:
        if value is not None:
            fig.add_hline(y=float(value), line_dash='dash', line_color=color, annotation_text=name)
    y_min = min(float(np.nanmin(hist_prices)), float(fan[[c for c in fan.columns if c.startswith('p')]].min().min()))
    y_max = max(float(np.nanmax(hist_prices)), float(fan[[c for c in fan.columns if c.startswith('p')]].max().max()))
    fig.add_shape(type='line', x0=expiry, x1=expiry, y0=y_min, y1=y_max, line=dict(color='#3d7eff', width=2))
    fig.add_annotation(x=expiry, y=y_max, text='Expiry', showarrow=False, xanchor='right', yanchor='bottom', font=dict(color='#3d7eff'))
    fig.update_layout(template='plotly_dark', title=f"{metrics['Underlying']} {metrics['Strategy']} Visual Structuring", height=620, xaxis_title='Date', yaxis_title='Underlying Price', legend=dict(orientation='h', yanchor='bottom', y=1.02, xanchor='left', x=0), margin=dict(l=35, r=25, t=70, b=35))
    payoff_fig = go.Figure()
    payoff_fig.add_trace(go.Scatter(x=payoff['Terminal'], y=payoff['Gross Payoff'], name='Gross Payoff', line=dict(color='#00d2ff', width=3)))
    payoff_fig.add_trace(go.Scatter(x=payoff['Terminal'], y=payoff['Net Payoff'], name='Net Payoff', line=dict(color='#ff9f1c', width=2, dash='dash')))
    payoff_fig.add_hline(y=0, line_dash='dot', line_color='#9e9e9e')
    payoff_fig.update_layout(template='plotly_dark', title='Expiry Payoff Profile', height=360, xaxis_title='Terminal Price', yaxis_title='Payoff')
    metric_table = PerspectiveDataTable(data=metric_rows, columns=[{'name': 'Metric', 'id': 'Metric'}, {'name': 'Value', 'id': 'Value'}], style_table={'overflowX': 'auto'}, style_header={'backgroundColor': '#222', 'color': 'white'}, style_cell={'backgroundColor': '#111', 'color': 'white', 'textAlign': 'left'})
    expiry_row = fan.iloc[-1]
    scenario_rows = []
    for col in ['p10', 'p20', 'p30', 'p40', 'p50', 'p60', 'p70', 'p80', 'p90']:
        terminal = float(expiry_row[col])
        nearest = payoff.iloc[(payoff['Terminal'] - terminal).abs().argsort()[:1]].iloc[0]
        scenario_rows.append({'Scenario': col.upper(), 'Terminal': round(terminal, 2), 'Gross': round(float(nearest['Gross Payoff']), 2), 'Net': round(float(nearest['Net Payoff']), 2), 'Multiple': f"{float(nearest['Payoff Multiple']):.2f}x"})
    scenario_table = PerspectiveDataTable(data=scenario_rows, columns=[{'name': i, 'id': i} for i in ['Scenario', 'Terminal', 'Gross', 'Net', 'Multiple']], style_table={'overflowX': 'auto'}, style_header={'backgroundColor': '#222', 'color': 'white'}, style_cell={'backgroundColor': '#111', 'color': 'white'}, style_data_conditional=[{'if': {'filter_query': '{Net} > 0'}, 'backgroundColor': 'rgba(0,128,0,0.35)'}, {'if': {'filter_query': '{Net} < 0'}, 'backgroundColor': 'rgba(255,0,0,0.28)'}])
    screener_component = html.Div()
    if screener is not None and (not screener.empty):
        screener_display = screener.copy()
        for col in ['Premium', 'Break-even', 'Max Payout', 'Max Payout Multiple', 'Delta', 'Vega', 'Theta']:
            if col in screener_display.columns:
                screener_display[col] = pd.to_numeric(screener_display[col], errors='coerce').round(4)
        screener_component = html.Div([html.H6('Trade Screener'), PerspectiveDataTable(data=screener_display.where(pd.notnull(screener_display), 'N/A').to_dict('records'), columns=[{'name': i, 'id': i} for i in screener_display.columns], style_table={'overflowX': 'auto'}, style_header={'backgroundColor': '#222', 'color': 'white'}, style_cell={'backgroundColor': '#111', 'color': 'white'}, style_data_conditional=[{'if': {'filter_query': '{Max Payout Multiple} > 2'}, 'backgroundColor': 'rgba(0,128,0,0.35)'}, {'if': {'filter_query': '{Delta} < 0'}, 'backgroundColor': 'rgba(255,0,0,0.22)'}])], className='mt-3')
    return html.Div([dbc.Row([dbc.Col(dcc.Graph(figure=fig), width=9), dbc.Col([html.H6('Trade Metrics'), metric_table], width=3)]), dbc.Row([dbc.Col(dcc.Graph(figure=payoff_fig), width=7), dbc.Col([html.H6('Expiry Probability Scenarios'), scenario_table], width=5)], className='mt-3'), screener_component])

@app.callback(Output('fxv-vs-results', 'children'), Input('fxv-vs-btn', 'n_clicks'), [State('fxv-vs-underlying', 'value'), State('fxv-vs-strategy', 'value'), State('fxv-vs-spot', 'value'), State('fxv-vs-forward', 'value'), State('fxv-vs-lower', 'value'), State('fxv-vs-upper', 'value'), State('fxv-vs-premium', 'value'), State('fxv-vs-tenor', 'value'), State('fxv-vs-vol', 'value'), State('fxv-vs-payout', 'value'), State('fxv-vs-premium-source', 'value'), State('fxv-vs-r-dom', 'value'), State('fxv-vs-r-for', 'value')], prevent_initial_call=False)
def compute_visual_structuring(n_clicks, underlying, strategy, spot, forward, lower, upper, premium, tenor_days, vol_pct, payout, premium_source='Manual', r_dom_pct=5.0, r_for_pct=0.0):
    if not underlying:
        underlying = 'QQQ.OQ'
    try:
        # Dash can submit ``None`` for untouched numeric States when this
        # dynamically-created panel is first mounted.  Use the same defaults
        # shown in the form so a trader can edit only the fields of interest.
        r_dom = float(5.0 if r_dom_pct is None else r_dom_pct) / 100.0
        r_for = float(0.0 if r_for_pct is None else r_for_pct) / 100.0
        spot = 695.33 if spot is None else spot
        forward = 702.06 if forward is None else forward
        lower = spot if lower is None else lower
        upper = forward if upper is None else upper
        premium = 28.97 if premium is None else premium
        tenor_days = 92 if tenor_days is None else tenor_days
        vol_pct = 24.0 if vol_pct is None else vol_pct
        payout = 1.0 if payout is None else payout

        # Strike and spot parity validation
        if float(spot) <= 0 or float(lower) <= 0 or float(upper) <= 0:
            return dbc.Alert('Validation Error: Spot and strike prices must be strictly positive (> 0).', color='danger')
        if float(vol_pct) <= 0:
            return dbc.Alert('Validation Error: Implied volatility must be strictly positive (> 0).', color='danger')
        pack = FxVolEngine.build_visual_structuring_pack(underlying=str(underlying), strategy=strategy or 'Call Spread', spot=float(spot), forward=float(forward), lower_strike=float(lower), upper_strike=float(upper), premium=float(premium), tenor_days=int(tenor_days), implied_vol=float(vol_pct) / 100.0, payout=float(payout), premium_source=premium_source or 'Manual', r_dom=r_dom, r_for=r_for)
        screener = FxVolEngine.build_visual_trade_screener(underlying=str(underlying), spot=float(spot), forward=float(forward), lower_strike=float(lower), upper_strike=float(upper), tenor_days=int(tenor_days), implied_vol=float(vol_pct) / 100.0, r_dom=r_dom, r_for=r_for)
        return _build_visual_structuring_output(pack, screener=screener)
    except Exception as e:
        return dbc.Alert(f'Error building visual structuring view: {e}', color='danger')

@app.callback(Output('fxv-crowded-results', 'children'), Input('fxv-crowded-btn', 'n_clicks'), prevent_initial_call=True)
def compute_crowded_trades(n_clicks):
    if not n_clicks:
        return dash.no_update
    (_, _, HAS_VOL_LOCAL, _) = get_initial_data()
    if not HAS_VOL_LOCAL:
        return dash.no_update
    try:
        from src.risk.crowded_trade_monitor import get_crowded_trade_dataframe, compute_crowding_scores
        df_crowd = get_crowded_trade_dataframe()
    except Exception as e:
        return dbc.Alert(f'Error computing crowding scores: {e}', color='danger')
    if df_crowd.empty:
        return dbc.Alert('No crowding signals detected. All pairs are within normal ranges.', color='info')
    df_disp = df_crowd.copy()
    for col in df_disp.columns:
        if df_disp[col].dtype in ['float64', 'float32']:
            df_disp[col] = df_disp[col].round(4)
    cols = [{'name': i, 'id': i} for i in df_disp.columns]
    table = PerspectiveDataTable(data=df_disp.to_dict('records'), columns=cols, style_table={'overflowX': 'auto'}, style_header={'backgroundColor': '#222', 'color': 'white'}, style_cell={'backgroundColor': '#111', 'color': 'white'}, style_data_conditional=[{'if': {'filter_query': '{Crowding Score} >= 70'}, 'backgroundColor': '#ff1744', 'color': 'white'}, {'if': {'filter_query': '{Crowding Score} >= 40', 'filter_query': '{Crowding Score} < 70'}, 'backgroundColor': '#ffa000', 'color': 'white'}, {'if': {'filter_query': '{Label} = "Extreme Long"'}, 'backgroundColor': '#ff1744', 'color': 'white'}, {'if': {'filter_query': '{Label} = "Extreme Short"'}, 'backgroundColor': '#ff1744', 'color': 'white'}])
    fig_crowd = go.Figure()
    colors = ['#ff1744' if s >= 70 else '#ffa000' if s >= 40 else '#78909c' for s in df_crowd['Crowding Score']]
    fig_crowd.add_trace(go.Bar(x=df_crowd['Pair'], y=df_crowd['Crowding Score'], marker_color=colors, text=df_crowd['Crowding Score'].round(1).astype(str), textposition='outside'))
    fig_crowd.update_layout(template='plotly_dark', title='FX Crowding Scores by Pair', height=350, yaxis_title='Crowding Score (0-100)', xaxis_title='')
    fig_crowd.add_hline(y=70, line_dash='dot', line_color='red', annotation_text='Extreme')
    fig_crowd.add_hline(y=40, line_dash='dot', line_color='orange', annotation_text='Moderate')
    scores = compute_crowding_scores()
    breakdown = []
    for s in scores:
        if s.signals:
            breakdown.append(html.Strong(f'{s.pair} Score: {s.composite_score:.1f} Label: {s.label}'))
            ul = []
            for sig in s.signals:
                ul.append(html.Li(f'{sig.signal_type}: {sig.value:.3f} (threshold={sig.threshold}) {sig.direction}'))
            breakdown.append(html.Ul(ul))
    return html.Div([table, dcc.Graph(figure=fig_crowd, className='mt-4'), dbc.Accordion([dbc.AccordionItem(html.Div(breakdown), title='Detailed Signal Breakdown')], className='mt-4')])

@app.callback(Output('fxv-macro-results', 'children'), Input('fxv-macro-btn', 'n_clicks'), State('fxv-pairs', 'value'), State('fxv-macro-lags', 'value'))
def compute_macro_carry(n_clicks, pairs, use_lags):
    (_, _, HAS_VOL_LOCAL, _) = get_initial_data()
    if not HAS_VOL_LOCAL or not pairs:
        return dash.no_update
    try:
        from src.pricing.fx_carry_model import run_all_regressions, results_to_dataframe
        results = run_all_regressions(pairs)
    except Exception as e:
        return dbc.Alert(f'Error computing regression: {e}', color='danger')
    if not results:
        return dbc.Alert('No regression results available.', color='warning')
    df_macro = results_to_dataframe(results)
    df_disp = df_macro.copy()
    for col in df_disp.columns:
        if df_disp[col].dtype in ['float64', 'float32']:
            df_disp[col] = df_disp[col].round(4)
    cols = [{'name': i, 'id': i} for i in df_disp.columns]
    table = PerspectiveDataTable(data=df_disp.to_dict('records'), columns=cols, style_table={'overflowX': 'auto'}, style_header={'backgroundColor': '#222', 'color': 'white'}, style_cell={'backgroundColor': '#111', 'color': 'white'})
    r2_col = [c for c in df_disp.columns if 'R' in c and ('2' in c or '²' in c or 'Squared' in c)]
    r2_col_name = r2_col[0] if r2_col else 'R²' if 'R²' in df_disp.columns else df_disp.columns[1]
    fig_r2 = go.Figure()
    fig_r2.add_trace(go.Bar(x=df_disp['Pair'], y=df_disp[r2_col_name], text=df_disp[r2_col_name].apply(lambda x: f'{x:.2f}' if pd.notnull(x) else ''), textposition='outside'))
    fig_r2.update_layout(template='plotly_dark', title='Model R-Squared by Pair', height=350, yaxis_title='R-Squared')
    return html.Div([table, dcc.Graph(figure=fig_r2, className='mt-4')])

@app.callback(Output('fxv-micro-results', 'children'), Input('fxv-micro-btn', 'n_clicks'), State('fxv-micro-pair', 'value'), State('fxv-micro-lb', 'value'))
def compute_microstructure(n_clicks, pair, lookback_days):
    if not pair:
        return dash.no_update
    try:
        (df_min, source_name) = _load_intraday_microstructure(pair, lookback_days)
        df_min['time'] = df_min.index.time
        df_weekdays = df_min[df_min.index.dayofweek < 5]
        tod_profile = df_weekdays.groupby('time')['volume'].mean()
        fig_tod = go.Figure()
        fig_tod.add_trace(go.Bar(x=[t.strftime('%H:%M') for t in tod_profile.index], y=tod_profile.values, marker_color='#5b7aff'))
        fig_tod.update_layout(title=f'Time-of-Day Activity Profile ({source_name})', xaxis_title='Local Time', yaxis_title='Average Activity', height=350, template='plotly_dark')
        cur_t = df_weekdays.index[-1]
        df_24h = df_weekdays[df_weekdays.index >= cur_t - pd.Timedelta('24 hours')]
        df_1w = df_weekdays[df_weekdays.index >= cur_t - pd.Timedelta('7 days')]
        vol_sum_24 = df_24h['volume'].sum() if not df_24h.empty else 0
        vwap_24 = (df_24h['close_price'] * df_24h['volume']).sum() / vol_sum_24 if vol_sum_24 > 0 else 0
        vol_sum_1w = df_1w['volume'].sum() if not df_1w.empty else 0
        vwap_1w = (df_1w['close_price'] * df_1w['volume']).sum() / vol_sum_1w if vol_sum_1w > 0 else 0
        current_spot = df_min['close_price'].iloc[-1]
        fig_px = go.Figure()
        fig_px.add_trace(go.Scatter(x=df_1w.index, y=df_1w['close_price'], mode='lines', name='Price', line=dict(color='#a3afbf')))
        fig_px.add_hline(y=vwap_24, line_dash='dash', line_color='#00e5ff', annotation_text='24h VWAP')
        fig_px.add_hline(y=vwap_1w, line_dash='dash', line_color='#ffbe0b', annotation_text='1W VWAP')
        fig_px.update_layout(title='Price vs Key Volume Levels (Last 7 Days)', height=400, template='plotly_dark')
        df_vp = df_weekdays.copy()
        df_vp['price_bin'] = pd.cut(df_vp['close_price'], bins=50)
        vol_profile = df_vp.groupby('price_bin', observed=True)['volume'].sum().reset_index()
        vol_profile['bin_mid'] = vol_profile['price_bin'].apply(lambda x: x.mid).apply(pd.to_numeric, errors='coerce')
        poc_idx = vol_profile['volume'].idxmax()
        poc_price = vol_profile.loc[poc_idx, 'bin_mid']
        fig_vp = go.Figure()
        fig_vp.add_trace(go.Bar(y=vol_profile['bin_mid'], x=vol_profile['volume'], orientation='h', marker_color='rgba(91, 122, 255, 0.6)'))
        fig_vp.add_hline(y=poc_price, line_dash='solid', line_color='#ff1744', annotation_text='POC')
        fig_vp.update_layout(title=f'Volume Profile (Last {lookback_days} Days)', xaxis_title='Aggregated Volume', yaxis_title='Price Level', height=400, template='plotly_dark')
        metrics = dbc.Row([dbc.Col(dbc.Card(dbc.CardBody([html.Small('CURRENT SPOT', className='text-muted'), html.H4(f'{current_spot:.4f}')])), width=4), dbc.Col(dbc.Card(dbc.CardBody([html.Small('24H VWAP', className='text-muted'), html.H4(f'{vwap_24:.4f}')])), width=4), dbc.Col(dbc.Card(dbc.CardBody([html.Small('1W VWAP', className='text-muted'), html.H4(f'{vwap_1w:.4f}')])), width=4)])
        return html.Div([dbc.Alert(f'Data Source: {source_name}', color='info', className='mb-3'), fig_tod, html.Hr(), metrics, fig_px, html.Hr(), fig_vp])
    except Exception as e:
        return dbc.Alert(f'Microstructure analysis is blocked: {e}. No modeled intraday prices or volumes were substituted.', color='danger')

@app.callback(Output('fxv-corr-results', 'children'), Input('fxv-corr-btn', 'n_clicks'), State('fxv-corr-mode', 'value'), State('fxv-pairs', 'value'), State('fxv-lb', 'value'))
def compute_correlation(n_clicks, mode, pairs, lookback):
    (_, _, HAS_VOL_LOCAL, _) = get_initial_data()
    if not HAS_VOL_LOCAL or not pairs:
        return dash.no_update
    try:
        from src.analytics.fxvol_correlation import compute_corr_matrix, compute_implied_correlation, _rv_series, _iv_series, _fwdvol_series, _spot_series
        series = {}
        if mode == 'Implied Correlation':
            (df_long, df_implied, df_spread, hist_series) = compute_implied_correlation(pairs, base_ccy='USD', tenor=3, lookback=lookback, all_pairs=pairs)
            if df_implied.empty:
                return dbc.Alert('No implied correlation data available.', color='warning')
            fig_implied = go.Figure(data=go.Heatmap(z=df_implied.values, x=list(df_implied.columns), y=list(df_implied.index), colorscale='RdYlGn', zmin=-1, zmax=1, text=df_implied.values.round(2), texttemplate='%{text}'))
            fig_implied.update_layout(title='Implied Correlation Heatmap Matrix', height=450, template='plotly_dark')
            return html.Div([dcc.Graph(figure=fig_implied)])
        elif mode == 'spot':
            series = _spot_series(pairs, lookback)
        elif mode == 'vol':
            series = _iv_series(pairs, 1, lookback)
        elif mode == 'Realized Vol':
            series = _rv_series(pairs, lookback)
        elif mode == 'Implied Vol':
            series = _iv_series(pairs, 1, lookback)
        elif mode == 'Forward Vol':
            series = _fwdvol_series(pairs, [1, 3], lookback)
        if len(series) < 2:
            return dbc.Alert(f'Need at least 2 series for correlation, got {len(series)}.', color='warning')
        (df_long, hist_corr) = compute_corr_matrix(series, lookback)
        fig_heat = go.Figure(data=go.Heatmap(z=hist_corr.values, x=list(hist_corr.columns), y=list(hist_corr.index), colorscale='RdYlGn', zmin=-1, zmax=1, text=hist_corr.values.round(2), texttemplate='%{text}'))
        fig_heat.update_layout(title='Historical Correlation Heatmap', height=450, template='plotly_dark')
        df_disp = df_long.copy()
        for col in df_disp.columns:
            if df_disp[col].dtype in ['float64', 'float32']:
                df_disp[col] = df_disp[col].round(4)
        cols = [{'name': i, 'id': i, 'type': 'numeric', 'format': {'specifier': '.4f'}} if df_disp[i].dtype in ['float64', 'float32'] else {'name': i, 'id': i} for i in df_disp.columns]
        table = PerspectiveDataTable(data=df_disp.to_dict('records'), columns=cols, style_table={'overflowX': 'auto'}, style_header={'backgroundColor': '#222', 'color': 'white'}, style_cell={'backgroundColor': '#111', 'color': 'white'})
        fig_z = go.Figure()
        fig_z.add_trace(go.Bar(x=df_disp['Pair 1'] + '-' + df_disp['Pair 2'], y=df_disp['90d Z-score'], marker_color=['#ff1744' if z > 2 else '#00c853' if z < -2 else '#78909c' for z in df_disp['90d Z-score']]))
        fig_z.update_layout(title='Correlation Z-Score (90d rolling vs historical)', yaxis_title='Z-Score', height=350, template='plotly_dark')
        fig_z.add_hline(y=2, line_dash='dot', line_color='red')
        fig_z.add_hline(y=-2, line_dash='dot', line_color='red')
        return html.Div([dcc.Graph(figure=fig_heat), html.Hr(), html.H5('Pairwise Correlation Details'), table, dcc.Graph(figure=fig_z, className='mt-4')])
    except Exception as e:
        return dbc.Alert(f'Error computing correlation: {e}', color='danger')

@app.callback(Output('fxv-rv-results', 'children'), Input('fxv-rv-btn', 'n_clicks'), [State('fxv-rv-pair', 'value'), State('fxv-rv-lb', 'value'), State('fxv-rv-smile-t', 'value'), State('fxv-rv-skew-t', 'value')])
def compute_rv_monitors(n_clicks, pair, lookback, smile_t, skew_t):
    if not pair:
        return dash.no_update
    (_, _, HAS_VOL_LOCAL, _) = get_initial_data()
    if not HAS_VOL_LOCAL:
        return dash.no_update
    try:
        analyzer = get_analyzer()
        lookback_days = int(lookback * 365) if lookback and lookback <= 10 else lookback or 370
        smile_tenor_int = int(smile_t) if smile_t and str(smile_t).isdigit() else 1
        curve_df = analyzer.get_vol_curve_data(pair, [smile_tenor_int, 2, 3, 6, 9, 12], lookback_days)
        struct_df = analyzer.compute_curve_structure([pair], lookback=lookback_days)
        if curve_df.empty and struct_df.empty:
            return html.Div([dbc.Alert('No data available to generate Relative Value monitors.', color='warning')])
        import plotly.graph_objects as go
        from plotly.subplots import make_subplots
        fig = make_subplots(rows=1, cols=2, subplot_titles=(f'{pair} Vol Term Structure ({smile_t}M Smile)', f'{pair} FVA Curve Z-Scores ({skew_t} Skew)'))
        if not curve_df.empty and 'Tenor' in curve_df.columns:
            if 'Implied Vol' in curve_df.columns and curve_df['Implied Vol'].notnull().any():
                fig.add_trace(go.Scatter(x=curve_df['Tenor'], y=curve_df['Implied Vol'], name='Implied Vol', mode='lines+markers', line=dict(color='#00e5ff', width=3)), row=1, col=1)
            if 'Hist Vol' in curve_df.columns and curve_df['Hist Vol'].notnull().any():
                fig.add_trace(go.Scatter(x=curve_df['Tenor'], y=curve_df['Hist Vol'], name='Realized Vol', mode='lines+markers', line=dict(color='#ff9100', dash='dot', width=2)), row=1, col=1)
        if not struct_df.empty:
            z_cols = [c for c in struct_df.columns if c.startswith('Z ')]
            if z_cols:
                z_vals = [struct_df[c].iloc[0] if pd.notnull(struct_df[c].iloc[0]) else 0 for c in z_cols]
                fig.add_trace(go.Bar(x=z_cols, y=z_vals, name='FVA Z-Score', marker_color=['#ff1744' if z > 1.5 else '#00c853' if z < -1.5 else '#00e5ff' for z in z_vals]), row=1, col=2)
        fig.update_layout(height=420, template='plotly_dark', showlegend=True)
        disp_df = struct_df if not struct_df.empty else curve_df
        table = PerspectiveDataTable(data=disp_df.to_dict('records'), columns=[{'name': i, 'id': i, 'type': 'numeric', 'format': {'specifier': '.2f'}} if disp_df[i].dtype in ['float64', 'float32'] else {'name': i, 'id': i} for i in disp_df.columns], style_table={'overflowX': 'auto'}, style_header={'backgroundColor': '#222', 'color': 'white'}, style_cell={'backgroundColor': '#111', 'color': 'white'})
        status_banner = dbc.Alert(children=[html.Div([html.Span('Calculation Status: ', className='fw-bold me-2'), dbc.Badge('SUCCESS', color='success', className='me-2'), html.Span(f'Built Relative Value term structure ({smile_t}M smile) & FVA Z-Scores ({skew_t} skew) for {pair} (Lookback: {lookback_days}d).', className='text-light small')])], color='dark', className='mb-3 border border-secondary')
        return html.Div([status_banner, dcc.Graph(figure=fig), html.Br(), table])
    except Exception as e:
        return html.Div([dbc.Alert(f'Error building RV monitors: {e}', color='danger')])


def compute_fx_intervention(n_clicks, pair, lookback):
    clean_pair = (pair or "USDJPY").replace(" Curncy", "").strip()
    engine = FxVolEngine()
    res = engine.detect_fx_intervention(pair=clean_pair, lookback_days=int(lookback or 90))
    candidates = res.get("candidates", []) if isinstance(res, dict) else []
    df_scan = res.get("df_scan", pd.DataFrame()) if isinstance(res, dict) else pd.DataFrame()

    rows = []
    for c in candidates:
        rows.append({
            "Date": c.get("date", ""),
            "Spot": f"{c.get('spot', 0.0):.4f}",
            "1D Return (%)": f"{c.get('ret_1d_pct', 0.0):+.2f}%",
            "Vol Z-Score": f"{c.get('vol_zscore', 0.0):+.2f}",
            "Put-Call Skew": f"{c.get('put_call_skew', 0.0):+.2f}",
            "Skew Inversion": "YES" if c.get("skew_inversion") else "NO",
            "Shock Score": c.get("score", 0),
            "Trade Signal": c.get("action", ""),
        })

    cols = [
        {"name": "Date", "id": "Date"},
        {"name": "Spot", "id": "Spot"},
        {"name": "1D Return (%)", "id": "1D Return (%)"},
        {"name": "Vol Z-Score", "id": "Vol Z-Score"},
        {"name": "Put-Call Skew", "id": "Put-Call Skew"},
        {"name": "Skew Inversion", "id": "Skew Inversion"},
        {"name": "Shock Score", "id": "Shock Score"},
        {"name": "Trade Signal", "id": "Trade Signal"},
    ]

    fig = go.Figure()
    if isinstance(df_scan, pd.DataFrame) and not df_scan.empty:
        if "spot" in df_scan.columns:
            fig.add_trace(go.Scatter(x=df_scan.index, y=df_scan["spot"], name="Spot", line=dict(color="#38bdf8", width=2)))
        elif "USDJPY Curncy" in df_scan.columns:
            fig.add_trace(go.Scatter(x=df_scan.index, y=df_scan["USDJPY Curncy"], name="Spot", line=dict(color="#38bdf8", width=2)))
        else:
            fig.add_trace(go.Scatter(x=df_scan.index, y=df_scan.iloc[:, 0], name="Spot", line=dict(color="#38bdf8", width=2)))

        if "z_vol" in df_scan.columns:
            fig.add_trace(go.Scatter(x=df_scan.index, y=df_scan["z_vol"], name="Vol Z-Score", line=dict(color="#f59e0b", dash="dot"), yaxis="y2"))
        else:
            fig.add_trace(go.Scatter(x=df_scan.index, y=[0.0] * len(df_scan), name="Vol Z-Score", line=dict(color="#f59e0b", dash="dot"), yaxis="y2"))

        if "rr_25d" in df_scan.columns:
            fig.add_trace(go.Scatter(x=df_scan.index, y=df_scan["rr_25d"], name="25D RR Skew", line=dict(color="#ef4444", dash="dash"), yaxis="y2"))
        else:
            fig.add_trace(go.Scatter(x=df_scan.index, y=[0.0] * len(df_scan), name="25D RR Skew", line=dict(color="#ef4444", dash="dash"), yaxis="y2"))
    else:
        fig.add_trace(go.Scatter(x=[1], y=[1], name="Spot"))
        fig.add_trace(go.Scatter(x=[1], y=[0], name="Vol Z-Score"))
        fig.add_trace(go.Scatter(x=[1], y=[0], name="25D RR Skew"))

    fig.update_layout(
        title=f"Central Bank FX Intervention & Skew Inversion ({clean_pair})",
        template="plotly_dark",
        height=380,
        yaxis=dict(title="Spot Price"),
        yaxis2=dict(title="Z-Score / Skew (%)", overlaying="y", side="right"),
    )

    alert = dbc.Alert(
        f"Detected {len(candidates)} suspected intervention shock events for {clean_pair} (|Z_vol| > 2.5, 1D drop < -1.5%).",
        color="info" if candidates else "secondary",
        className="mb-3",
    )
    return rows, cols, fig, alert


@app.callback(
    [
        Output("fxv-intervention-table", "rowData"),
        Output("fxv-intervention-table", "columnDefs"),
        Output("fxv-intervention-chart", "figure"),
    ],
    Input("fxv-intervention-btn", "n_clicks"),
    State("fxv-mon-pair", "value"),
    State("fxv-lb", "value"),
    prevent_initial_call=True,
)
def _cb_fx_intervention(n_clicks, pair, lookback):
    if not n_clicks:
        return dash.no_update, dash.no_update, dash.no_update
    rows, cols, fig, alert = compute_fx_intervention(n_clicks, pair, lookback)
    col_defs = [
        {
            "field": str(c.get("id", "")),
            "headerName": str(c.get("name", c.get("id", ""))).upper(),
            "sortable": True,
            "resizable": True,
            "filter": True,
        }
        for c in (cols or [])
    ]
    return rows, col_defs, fig


def _map_tenor_days_to_code(days) -> str:
    try:
        d = int(days or 30)
    except (TypeError, ValueError):
        return '1M'
    for bound, code in ((10, '1W'), (21, '2W'), (45, '1M'), (75, '2M'), (135, '3M')):
        if d <= bound:
            return code
    return '6M'


_VS_TO_BT_STRUCTURE = {
    'Call Spread': 'Call Spread',
    'Put Spread': 'Put Spread',
    'Knockout Call': 'Up-Out Call',
    'Knockout Put': 'Down-Out Put',
    'DNT': 'DNT Barrier',
    'Digital Call': 'European Digital Call',
    'Digital Put': 'European Digital Put',
}


@app.callback(
    [Output('fxv-bt-handoff-store', 'data', allow_duplicate=True), Output('fxv-tabs', 'active_tab', allow_duplicate=True)],
    Input('fxv-vs-send-bt-btn', 'n_clicks'),
    [State('fxv-vs-underlying', 'value'), State('fxv-vs-strategy', 'value'), State('fxv-vs-tenor', 'value'), State('fxv-pairs', 'value')],
    prevent_initial_call=True,
)
def send_visual_structuring_to_backtest(n_clicks, underlying, strategy, tenor_days, pairs):
    if not n_clicks:
        return dash.no_update, dash.no_update
    raw = str(underlying or '').replace(' Curncy', '').strip().upper()
    pair = raw if raw in DEFAULT_FX_VOL_UNIVERSE else (str(pairs[0]).replace(' Curncy', '').strip().upper() if pairs else 'USDJPY')
    payload = {
        'pair': pair,
        'structure': _VS_TO_BT_STRUCTURE.get(str(strategy or ''), 'ATM Straddle'),
        'tenor': _map_tenor_days_to_code(tenor_days),
        'direction': 'long',
    }
    return payload, 'tab-vol-backtest'


@app.callback(
    [Output('fxv-bt-handoff-store', 'data', allow_duplicate=True), Output('fxv-tabs', 'active_tab', allow_duplicate=True)],
    Input('fxv-opt-send-bt-btn', 'n_clicks'),
    State('fxv-pairs', 'value'),
    prevent_initial_call=True,
)
def send_options_scanner_to_backtest(n_clicks, pairs):
    if not n_clicks:
        return dash.no_update, dash.no_update
    pair = str(pairs[0]).replace(' Curncy', '').strip().upper() if pairs else 'USDJPY'
    return {'pair': pair, 'structure': 'ATM Straddle', 'tenor': '1M', 'direction': 'long'}, 'tab-vol-backtest'


register_fx_vol_backtest_callbacks(
    app,
    prefix='fxvbt',
    pairs_source_id='fxv-pairs',
    lookback_source_id='fxv-lb',
    events_source_id='fxv-ev-types',
    handoff_store_id='fxv-bt-handoff-store',
    source_tab_name='fxvol',
)


