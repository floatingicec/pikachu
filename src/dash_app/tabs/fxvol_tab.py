from src.dash_app.components.perspective_grid import PerspectiveDataTable
from src.dash_app.components.ag_grid import create_ag_grid
from src.dash_app.components.fx_vol_backtest_panel import (
    DEFAULT_FX_VOL_UNIVERSE,
    build_fx_vol_backtest_panel,
    register_fx_vol_backtest_callbacks,
)
from src.dash_app.components.bimodal_event_vol_view import (
    build_bimodal_event_layout,
    register_bimodal_event_callbacks,
)
from src.core.economic_calendar import ASIA_CB_EVENT_TYPES, KNOWN_EVENT_TYPES
from src.core.copilot_commands import DESK_COMMAND_SPECS, consume_copilot_page_command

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
from src.dash_app.app import app, background_callback_manager, cache
from src.dash_app.utils import apply_plotly_theme, add_event_labels, ALL_EVENT_TYPES, DEFAULT_EVENT_TYPES, _EVENT_EMOJI
from src.analytics.engines.fxvol_engine import FxVolEngine

def _intraday_symbol_candidates(pair):
    from src.analytics.engines.fx_microstructure_engine import intraday_symbol_candidates
    return intraday_symbol_candidates(pair)


def _load_intraday_microstructure(pair, lookback_days, *, data_access=None, now=None, force_refresh=False):
    from src.analytics.engines.fx_microstructure_engine import load_intraday_microstructure_data
    auto_ref = bool(data_access is None and now is None)
    df, meta = load_intraday_microstructure_data(
        pair,
        lookback_days=int(lookback_days or 30),
        data_access=data_access,
        now=now,
        auto_refresh=auto_ref,
        force_refresh=bool(force_refresh),
    )
    df.attrs['microstructure_meta'] = dict(meta)
    return (df, str(meta.get('source_name', 'Unified DAO: market.intraday.recent')))


def _format_fx_micro_price(pair, price):
    val = float(price)
    if not math.isfinite(val):
        return 'N/A'
    if abs(val) >= 200.0:
        return f'{val:,.2f}'
    if abs(val) >= 20.0:
        return f'{val:.3f}'
    return f'{val:.4f}'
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
        ])])], className='mb-2', style={'position': 'relative', 'zIndex': 1050}), dbc.Card([dbc.CardBody([dbc.Row([dbc.Col([html.Span('EVENT MARKERS', className='stitch-metric-label me-2'), dbc.Switch(id='fxv-ev-show', value=True, label='Show', className='d-inline-flex align-items-center mb-0')], width='auto', className='d-flex align-items-center gap-2'), dbc.Col([dbc.Collapse(dcc.Dropdown(id='fxv-ev-types', options=[{'label': str(t), 'value': t} for t in list(dict.fromkeys(list(ALL_EVENT_TYPES) + [k for k in KNOWN_EVENT_TYPES if k != 'CUSTOM']))], value=DEFAULT_EVENT_TYPES, multi=True, placeholder='Select macro / CB event markers...'), id='fxv-ev-collapse', is_open=True)], className='flex-grow-1', style={'minWidth': '240px'}), dbc.Col([dbc.Button('G10 CBs', id='fxv-ev-preset-cb', size='sm', color='secondary', outline=True, className='me-1'), dbc.Button('Asia CBs', id='fxv-ev-preset-asia', size='sm', color='secondary', outline=True, className='me-1'), dbc.Button('US Data', id='fxv-ev-preset-us', size='sm', color='secondary', outline=True, className='me-1'), dbc.Button('Clear', id='fxv-ev-preset-clear', size='sm', color='secondary', outline=True)], width='auto', className='d-flex align-items-center')], align='center', className='g-2')], className='py-2 px-3')], className='mb-3', style={'position': 'relative', 'zIndex': 1040}), dcc.Store(id='fxv-bt-handoff-store', storage_type='session'), dcc.Store(id='fxv-vs-handoff-store', storage_type='session'), html.Div(id='fxv-copilot-focus-banner', className='mb-2'), dbc.Tabs([dbc.Tab(label='Vol Monitor', tab_id='tab-vol-mon'), dbc.Tab(label='RV Monitors', tab_id='tab-rv-mon'), dbc.Tab(label='Vol-Carry', tab_id='tab-vol-carry'), dbc.Tab(label='Vol Cone', tab_id='tab-vol-cone'), dbc.Tab(label='Correlation', tab_id='tab-correlation'), dbc.Tab(label='Options Scanners', tab_id='tab-options-scanners'), dbc.Tab(label='Visual Structuring', tab_id='tab-visual-structuring'), dbc.Tab(label='Vol Backtest', tab_id='tab-vol-backtest'), dbc.Tab(label='Macro Carry Model', tab_id='tab-macro-carry'), dbc.Tab(label='Microstructure', tab_id='tab-microstructure'), dbc.Tab(label='Crowded Trades', tab_id='tab-crowded-trades'), dbc.Tab(label='🎯 Event Risk (Bimodal Vol)', tab_id='tab-bimodal-event')], id='fxv-tabs', active_tab='tab-vol-mon'), html.Button(id='fxv-hidden-btn', style={'display': 'none'}), dcc.Loading(html.Div(id='fxv-tab-content', className='mt-3', children=None), target_components={'fxv-tab-content': 'children'}, overlay_style={'visibility': 'visible', 'opacity': 0.5})])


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


@app.callback(
    Output('fxv-tabs', 'active_tab', allow_duplicate=True),
    Output('fxv-pairs', 'value', allow_duplicate=True),
    Output('fxv-copilot-focus-banner', 'children'),
    [Input('copilot-page-command', 'data'), Input('url', 'pathname')],
    [State('fxv-pairs', 'value'), State('fxv-pairs', 'options')],
    prevent_initial_call=True,
)
def apply_fxvol_copilot_command(cmd, pathname, current_pairs, pair_opts):
    """Apply typed Copilot focus command (subtab, pair, tenor) on /fxvol."""
    norm_path = str(pathname or '').strip().lower().rstrip('/') or '/'
    if norm_path != '/fxvol':
        return dash.no_update, dash.no_update, dash.no_update
    parsed = consume_copilot_page_command(cmd, '/fxvol')
    if parsed is None:
        return dash.no_update, dash.no_update, dash.no_update
    subtab = parsed.get('subtab')
    tab_val = subtab if subtab in DESK_COMMAND_SPECS['/fxvol']['subtabs'] else dash.no_update
    params = parsed.get('params') or {}
    pair = str(params.get('pair') or '').strip()
    tenor = str(params.get('tenor') or '').strip()
    pairs_val = dash.no_update
    if pair:
        norm_key = ''.join(ch for ch in pair.upper().replace('CURNCY', '') if ch.isalnum())
        matched = next(
            (o['value'] for o in (pair_opts or []) if isinstance(o, dict) and o.get('value') is not None
             and (str(o['value']).strip().upper() == pair.upper()
                  or ''.join(ch for ch in str(o['value']).upper().replace('CURNCY', '') if ch.isalnum()) == norm_key)),
            None,
        )
        pairs_val = [matched] if matched is not None else [pair]
    parts = ([f'Pair {pair}'] if pair else []) + ([f'Tenor {tenor}'] if tenor else [])
    banner = (
        dbc.Alert(f"Copilot Focus: {' · '.join(parts)}", color='dark', className='py-1 px-3 mb-0 small border border-info')
        if parts else dash.no_update
    )
    return tab_val, pairs_val, banner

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


def _resolve_tenor_axis(
    tenors: list[str],
    t_vals: list[float],
    tenor_scale: str = "sqrt_t",
) -> tuple[list[float], str, str]:
    """Map tenor labels and year-fractions to numeric Y-axis coordinates.

    Supports:
    - ``sqrt_t`` (default): diffusive vol-time ``sqrt(T)`` so front-end tenors remain readable while scaling with ``sigma * sqrt(T)``.
    - ``linear_t``: calendar time-to-expiry in years ``T``.
    - ``uniform``: evenly spaced categorical indices ``0, 1, ..., N-1``.
    """
    scale = str(tenor_scale or "sqrt_t").strip().lower()
    clean_t = [max(float(tv), 1.0 / 365.0) for tv in t_vals]
    if scale == "linear_t":
        return [round(tv, 6) for tv in clean_t], "Tenor (Years, Linear T)", "Linear T"
    if scale == "uniform":
        return [float(i) for i in range(len(tenors))], "Tenor (Uniform)", "Uniform"
    return [round(math.sqrt(tv), 6) for tv in clean_t], "Tenor (√T Vol-Time)", "√T Vol-Time"


def _build_3d_vol_surface(pair: str = "EURUSD", tenor_scale: str = "sqrt_t") -> go.Figure:
    """Build an interactive 3D Arbitrage-Free SVI Volatility Surface (Delta x Tenor x IV%)."""
    clean_pair = str(pair or "EURUSD").replace(' Curncy', '').strip().upper()
    try:
        grid = FxVolEngine.build_3d_svi_grid(clean_pair, n_deltas=25)
        if not grid or grid.get("data_status") != "VALID":
            fig_empty = go.Figure()
            fig_empty.add_annotation(
                text=f"3D Volatility Surface unavailable for {clean_pair}.",
                xref="paper", yref="paper", x=0.5, y=0.5, showarrow=False,
                font=dict(color="#ffbe0b", size=14),
            )
            fig_empty.update_layout(title=f"{clean_pair} 3D Implied Volatility Surface (Unavailable)", height=460)
            return apply_plotly_theme(fig_empty)

        tenors = [str(t) for t in grid["tenors"]]
        t_vals = [float(tv) for tv in grid.get("t_vals", [])]
        if len(t_vals) != len(tenors):
            t_vals = [(i + 1) / 12.0 for i in range(len(tenors))]
        deltas = [str(d) for d in grid["deltas"]]
        z_arr = np.asarray(grid["iv_matrix"], dtype=float)
        if z_arr.ndim != 2 or z_arr.shape[0] < 2 or z_arr.shape[1] < 2 or not np.isfinite(z_arr).all():
            raise ValueError(f"Invalid SVI 3D grid matrix shape={z_arr.shape}")

        y_coords, y_axis_title, scale_label = _resolve_tenor_axis(tenors, t_vals, tenor_scale=tenor_scale)
        hover_tenors = [
            [f"{lbl} ({int(round(tv * 365.0))}d)" for _ in deltas]
            for lbl, tv in zip(tenors, t_vals)
        ]

        z_list = [[round(float(v), 4) for v in row] for row in z_arr]
        fig = go.Figure(
            data=[
                go.Surface(
                    x=deltas,
                    y=y_coords,
                    z=z_list,
                    customdata=hover_tenors,
                    colorscale="Viridis",
                    colorbar=dict(title="IV (%)", thickness=14, len=0.75),
                    contours=dict(
                        z=dict(
                            show=True,
                            usecolormap=True,
                            highlightcolor="#00f5d4",
                            project_z=True,
                        )
                    ),
                    hovertemplate="Tenor: %{customdata}<br>Delta: %{x}<br>Implied Vol: %{z:.2f}%<extra></extra>",
                    name=f"{clean_pair} SVI 3D Surface",
                )
            ]
        )
        fig.update_layout(
            title=dict(text=f"{clean_pair} Arbitrage-Free SVI 3D Volatility Surface (Delta × Tenor · {scale_label})", x=0.02),
            height=520,
            margin=dict(l=10, r=10, t=55, b=15),
            scene=dict(
                xaxis=dict(title="Delta Strike", gridcolor="#263042", backgroundcolor="rgba(12,16,26,0.85)"),
                yaxis=dict(
                    title=y_axis_title,
                    tickmode="array",
                    tickvals=y_coords,
                    ticktext=tenors,
                    gridcolor="#263042",
                    backgroundcolor="rgba(12,16,26,0.85)",
                ),
                zaxis=dict(title="Implied Vol (%)", gridcolor="#263042", backgroundcolor="rgba(12,16,26,0.85)"),
                camera=dict(eye=dict(x=1.55, y=-1.65, z=0.85)),
            ),
        )
        return apply_plotly_theme(fig)
    except Exception as exc:
        fig_err = go.Figure()
        fig_err.add_annotation(
            text=f"3D Volatility Surface unavailable for {clean_pair}: {exc}",
            xref="paper", yref="paper", x=0.5, y=0.5, showarrow=False,
            font=dict(color="#ffbe0b", size=13),
        )
        fig_err.update_layout(title=f"{clean_pair} 3D Implied Volatility Surface", height=460)
        return apply_plotly_theme(fig_err)


_NOARB_STRIP_CACHE: dict[tuple[str, str], tuple[float, object]] = {}
_NOARB_STRIP_TTL_SEC = 300.0


def _build_surface_noarb_strip(pair: str = "EURUSD"):
    """Live Layer 1 static no-arbitrage (Butterfly + Calendar) & JointCalendar FX dates strip."""
    import time as _time
    from datetime import date as _date
    clean_pair = (pair or "EURUSD").replace(" Curncy", "").replace("/", "").strip().upper()
    cache_key = (clean_pair, _date.today().isoformat())
    hit = _NOARB_STRIP_CACHE.get(cache_key)
    if hit is not None and (_time.monotonic() - hit[0]) < _NOARB_STRIP_TTL_SEC:
        return hit[1]
    try:
        from src.pricing.common.calendars import fx_value_dates, split_fx_pair
        from src.pricing.common.market_env import MarketEnvironment
        from src.pricing.common.vol_arbitrage import validate_vol_surface_arbitrage
        from src.pricing.fx_sabr_slv_pricer import calibrate_fx_sabr_smile

        base, quote = split_fx_pair(clean_pair)
        dates_3m = fx_value_dates(clean_pair, 3)
        cal_badge = dbc.Badge(
            f"📅 {dates_3m['calendar_name']} · Spot {dates_3m['spot_date']} · 3M Exp {dates_3m['expiry_date']} · Deliv {dates_3m['delivery_date']}",
            color="dark",
            className="p-2 border border-secondary text-light",
        )

        ccy_curve_map = {
            "USD": ("USD_SOFR_OIS", "USD-OIS"),
            "EUR": ("EUR-OIS",),
            "JPY": ("JPY-OIS",),
            "GBP": ("GBP-OIS",),
            "SGD": ("SGD-OIS", "SGD-OFFSHORE"),
            "AUD": ("AUD-OIS",),
            "CNH": ("CNH-OFFSHORE",),
            "CNY": ("CNH-OFFSHORE",),
        }
        relevant_curves = tuple(dict.fromkeys(
            ccy_curve_map.get(base, ()) + ccy_curve_map.get(quote, ()) + ("USD_SOFR_OIS", "USD-OIS")
        ))
        env = MarketEnvironment.from_dao(
            pairs=(clean_pair,),
            tenor_months=(1, 3, 6, 12),
            curve_keys=relevant_curves,
            commodities=(),
            allow_ingest=False,
        )
        spot = env.get_fx_spot(clean_pair)
        slices = []
        if spot and spot > 0:
            for m in (1, 3, 6, 12):
                sm_d = env.get_fx_smile(clean_pair, m)
                if not sm_d or "atm" not in sm_d:
                    continue
                d_m = fx_value_dates(clean_pair, m, env.as_of_date)
                tau = float(d_m["tau_exp"])
                rd = env.get_rate(quote, tau)
                rf = env.get_rate(base, tau)
                if rd is None or rf is None:
                    rd = rd if rd is not None else 0.04
                    rf = rf if rf is not None else 0.03
                sm = calibrate_fx_sabr_smile(
                    pair=clean_pair,
                    spot=spot,
                    tau=tau,
                    rd=rd,
                    rf=rf,
                    atm=float(sm_d["atm"]),
                    rr25=float(sm_d.get("rr25", 0.0)),
                    bf25=float(sm_d.get("bf25", 0.0)),
                    rr10=sm_d.get("rr10"),
                    bf10=sm_d.get("bf10"),
                )
                slices.append((sm.tau, sm.forward, lambda ks, _sm=sm: np.array([_sm.vol(float(k)) for k in ks])))

        if not slices:
            return html.Div(
                [
                    dbc.Badge(f"No-Arb Check: {clean_pair} multi-tenor smile quotes unavailable", color="secondary", className="me-2 p-2"),
                    cal_badge,
                ],
                className="d-flex align-items-center flex-wrap gap-1",
            )

        rep = validate_vol_surface_arbitrage(slices)
        bf_label = (
            f"Butterfly No-Arb: ✅ PASS (min g={rep.min_butterfly_density:.4f}, {len(slices)} tenors)"
            if rep.butterfly_ok
            else f"Butterfly No-Arb: ⚠️ {len(rep.butterfly_violations)} violation(s) (min g={rep.min_butterfly_density:.4f})"
        )
        cal_arb_label = (
            f"Calendar No-Arb: ✅ PASS (min Δw={rep.min_calendar_dw:+.5f})"
            if rep.calendar_ok
            else f"Calendar No-Arb: ⚠️ {len(rep.calendar_violations)} inversion(s) (min Δw={rep.min_calendar_dw:+.5f})"
        )
        strip = html.Div(
            [
                dbc.Badge(bf_label, color="success" if rep.butterfly_ok else "warning", className="me-2 p-2 fw-semibold"),
                dbc.Badge(cal_arb_label, color="success" if rep.calendar_ok else "warning", className="me-2 p-2 fw-semibold"),
                cal_badge,
            ],
            className="d-flex align-items-center flex-wrap gap-1",
        )
        _NOARB_STRIP_CACHE[cache_key] = (_time.monotonic(), strip)
        return strip
    except Exception as exc:
        logger.debug("No-arb surface diagnostic skipped for %s: %s", clean_pair, exc)
        return html.Div()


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
        fig_3d = _build_3d_vol_surface(init_pair)
        fig_bench = _build_default_vol_surface(init_pair)
        greeks_panel = _build_surface_greeks_panel(init_pair)
        noarb_strip = _build_surface_noarb_strip(init_pair)
        init_results = html.Div()
        try:
            init_results = _render_vol_mon_results(1, pairs, lookback or 365, init_pair, False, [], align_by='entry')
        except Exception:
            pass

        return html.Div([
            html.H5('Volatility Monitor'),
            html.P('Interactive 3D Gatheral SVI volatility surface, 2D skew decomposition, and implied vs. realized volatility across tenors.', className='text-muted'),
            dbc.Row([
                dbc.Col([
                    dbc.Badge("Arbitrage-Free SVI (Breeden-Litzenberger Verified)", color="success", className="me-2 p-2 fw-bold"),
                    dbc.Badge("Castagna & Mercurio Skew Decomposition", color="secondary", className="p-2"),
                ], md=7, className="d-flex align-items-center flex-wrap gap-1"),
                dbc.Col([
                    html.Span("Tenor Axis Scale:", className="small text-muted me-2 fw-bold"),
                    dbc.RadioItems(
                        id="fxv-3d-tenor-scale",
                        options=[
                            {"label": "√T (Vol-Time)", "value": "sqrt_t"},
                            {"label": "Linear T (Years)", "value": "linear_t"},
                            {"label": "Uniform", "value": "uniform"},
                        ],
                        value="sqrt_t",
                        inline=True,
                        className="small d-inline-flex gap-2 mb-0",
                    ),
                ], md=5, className="d-flex align-items-center justify-content-md-end mt-2 mt-md-0"),
            ], className="mb-2 align-items-center"),
            html.Div(id='fxv-noarb-strip', children=noarb_strip, className='mb-2'),
            dcc.Graph(id='fxv-3d-surface-graph', figure=fig_3d, className='mb-3'),
            dcc.Graph(id='fxv-bench-term-structure', figure=fig_bench, className='mb-3'),
            html.Div(id='fxv-greeks-panel', children=greeks_panel),
            dbc.Row([
                dbc.Col([html.Label('Tenor'), dcc.Dropdown(id='fxv-mon-tenor', options=[{'label': f'{x}M', 'value': x} for x in [1, 2, 3, 6, 9, 12, 18, 24]], value=1, className='text-light mb-2')], md=2, sm=6),
                dbc.Col([html.Label('Pair for Chart'), dcc.Dropdown(id='fxv-mon-pair', options=[{'label': p, 'value': p} for p in pairs], value=init_pair, className='text-light mb-2')], md=2, sm=6),
                dbc.Col([
                    html.Label('Realization X-Axis', className='d-block small text-muted'),
                    dbc.RadioItems(
                        id='fxv-mon-align',
                        options=[
                            {'label': 'Trade Date (t)', 'value': 'entry'},
                            {'label': 'Expiry Date (T)', 'value': 'expiry'},
                        ],
                        value='entry',
                        inline=True,
                        className='small mt-1 mb-2',
                    ),
                ], md=3, sm=12),
                dbc.Col([
                    html.Label('Realization Metric (Backtest Engine)', className='d-block small text-muted'),
                    dbc.RadioItems(
                        id='fxv-mon-metric',
                        options=[
                            {'label': 'RMS RV (Var Swap)', 'value': 'rms'},
                            {'label': 'Gamma-Weighted (Hedged Straddle)', 'value': 'gamma_weighted'},
                            {'label': 'Unhedged Straddle (Move vs BE)', 'value': 'unhedged_straddle'},
                        ],
                        value='rms',
                        inline=True,
                        className='small mt-1 mb-2',
                    ),
                ], md=5, sm=12),
            ], className='g-2 align-items-center mb-2'),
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
            init_opt = compute_options_scanners(1, pairs, 'delta_25', '3M', 'all')
        except Exception:
            pass
        grid_pairs = list(pairs) if pairs else ['EURUSD', 'USDJPY', 'GBPUSD', 'AUDUSD', 'USDCNH', 'USDSGD', 'USDKRW', 'USDCAD']
        default_gp = grid_pairs[0]
        # Lazy-load single-pair exotics grid via callback on mount (eliminates double cold-start on tab open)
        init_grid = html.Div(
            dbc.Alert('Loading single-pair exotics grid… Click any idea above to drill straight in.', color='secondary', className='py-2 small mb-2')
        )
        exotics_grid_panel = html.Div([
            html.Hr(className='my-3'),
            dbc.Card(
                dbc.CardBody([
                    dbc.Row([
                        dbc.Col([
                            html.H5('Digital & ERKO Strike × Barrier Structuring & Survival Grid (5-Pt Spline-SABR / 65-35 TS-SLV)', className='mb-0 text-info'),
                            html.Small(
                                '5-Pillar Residual-Spline SABR (10P/25P/ATM/25C/10C) Breeden-Litzenberger & 65/35 Multi-Tenor Term-Structure Dupire-SLV '
                                'with intraday OHLC barrier monitoring, discounted Bid/Ask edge, and causal regime conditioning.',
                                className='text-muted',
                            ),
                        ], width=12, className='mb-3'),
                        dbc.Col([
                            html.Label('Pair', className='small fw-semibold mb-1'),
                            dcc.Dropdown(
                                id='fxv-exotic-grid-pair',
                                options=[{'label': p, 'value': p} for p in grid_pairs],
                                value=default_gp,
                                clearable=False,
                                className='text-light',
                            ),
                        ], md=2, sm=6),
                        dbc.Col([
                            html.Label('Direction', className='small fw-semibold mb-1'),
                            dcc.Dropdown(
                                id='fxv-exotic-grid-side',
                                options=[
                                    {'label': 'Base CALL (Upside)', 'value': 'CALL'},
                                    {'label': 'Base PUT (Downside)', 'value': 'PUT'},
                                ],
                                value='CALL',
                                clearable=False,
                                className='text-light',
                            ),
                        ], md=2, sm=6),
                        dbc.Col([
                            html.Label('ERKO Tenor', className='small fw-semibold mb-1'),
                            dcc.Dropdown(
                                id='fxv-exotic-grid-tenor',
                                options=[
                                    {'label': '1M', 'value': 1},
                                    {'label': '2M', 'value': 2},
                                    {'label': '3M', 'value': 3},
                                    {'label': '6M', 'value': 6},
                                    {'label': '1Y', 'value': 12},
                                ],
                                value=3,
                                clearable=False,
                                className='text-light',
                            ),
                        ], md=1, sm=4),
                        dbc.Col([
                            html.Label('Lookback', className='small fw-semibold mb-1'),
                            dcc.Dropdown(
                                id='fxv-exotic-grid-lookback',
                                options=[
                                    {'label': '1Y', 'value': 1},
                                    {'label': '3Y', 'value': 3},
                                    {'label': '5Y', 'value': 5},
                                ],
                                value=3,
                                clearable=False,
                                className='text-light',
                            ),
                        ], md=1, sm=4),
                        dbc.Col([
                            html.Label('Regime Filter', className='small fw-semibold mb-1'),
                            dcc.Dropdown(
                                id='fxv-exotic-grid-regime',
                                options=[
                                    {'label': 'All History', 'value': 'all'},
                                    {'label': 'Vol Match', 'value': 'vol_match'},
                                    {'label': 'Trend Match', 'value': 'trend_match'},
                                    {'label': 'Low Vol', 'value': 'low_vol'},
                                    {'label': 'High Vol', 'value': 'high_vol'},
                                ],
                                value='all',
                                clearable=False,
                                className='text-light',
                            ),
                        ], md=2, sm=4),
                        dbc.Col([
                            html.Label('Digital Payout', className='small fw-semibold mb-1'),
                            dcc.Dropdown(
                                id='fxv-exotic-grid-payout',
                                options=[
                                    {'label': 'USD (UBS Std)', 'value': 'USD'},
                                    {'label': 'Base Ccy', 'value': 'BASE'},
                                    {'label': 'Quote Ccy', 'value': 'QUOTE'},
                                ],
                                value='USD',
                                clearable=False,
                                className='text-light',
                            ),
                        ], md=2, sm=6),
                        dbc.Col([
                            html.Label('Grid Color Metric', className='small fw-semibold mb-1'),
                            dcc.Dropdown(
                                id='fxv-exotic-grid-metric',
                                options=[
                                    {'label': 'Max Payout Multiple (x)', 'value': 'max_payout_x'},
                                    {'label': 'ERKO Premium (%)', 'value': 'premium_pct'},
                                    {'label': 'RKO (TS-SLV) Premium (%)', 'value': 'rko_premium_pct'},
                                    {'label': 'Hist. Survival / Win Rate (%)', 'value': 'hist_survival_pct'},
                                    {'label': 'Sweet-Spot Hit (ERKO) / Edge (Dig)', 'value': 'sweet_or_edge'},
                                    {'label': 'Net Long Edge (vs Ask, %)', 'value': 'long_edge'},
                                    {'label': 'Net Short Edge (vs Bid, %)', 'value': 'short_edge'},
                                    {'label': 'ERKO Historical ROI (%)', 'value': 'hist_roi_pct'},
                                    {'label': 'RKO Historical ROI (%)', 'value': 'rko_hist_roi_pct'},
                                ],
                                value='max_payout_x',
                                clearable=False,
                                className='text-light',
                            ),
                        ], md=2, sm=6),
                        dbc.Col([
                            html.Label('Strike Step (%)', className='small fw-semibold mb-1'),
                            dbc.Input(
                                id='fxv-exotic-grid-strike-step',
                                type='number',
                                min=0.1,
                                max=5.0,
                                step=0.1,
                                value=0.5,
                                debounce=True,
                                size='sm',
                                className='bg-dark text-light border-secondary',
                            ),
                        ], md=2, sm=6),
                        dbc.Col([
                            html.Label('Barrier Step (%)', className='small fw-semibold mb-1'),
                            dbc.Input(
                                id='fxv-exotic-grid-barrier-step',
                                type='number',
                                min=0.1,
                                max=5.0,
                                step=0.1,
                                value=0.5,
                                debounce=True,
                                size='sm',
                                className='bg-dark text-light border-secondary',
                            ),
                        ], md=2, sm=6),
                    ], className='g-2 align-items-end'),
                ], className='py-3 px-3'),
                className='bg-dark border-info mb-3',
            ),
            dcc.Loading(html.Div(id='fxv-exotic-grid-output', children=init_grid)),
        ])
        touch_dnt_panel = html.Div([
            dbc.Card(
                dbc.CardBody([
                    dbc.Row([
                        dbc.Col([
                            html.H5('One-Touch / No-Touch & Double No-Touch (DNT) Grids (Multi-Tenor TS-SLV)', className='mb-0 text-info'),
                            html.Small(
                                '50/50 Multi-Tenor Dupire-SLV continuous One-Touch / No-Touch & Survival-Weighted Vanna-Volga DNT corridors '
                                'with intraday OHLC path-touch, Bid/Ask edge, and causal regime conditioning.',
                                className='text-muted',
                            ),
                        ], width=12, className='mb-3'),
                        dbc.Col([
                            html.Label('Pair', className='small fw-semibold mb-1'),
                            dcc.Dropdown(
                                id='fxv-touch-pair',
                                options=[{'label': p, 'value': p} for p in grid_pairs],
                                value=default_gp,
                                clearable=False,
                                className='text-light',
                            ),
                        ], md=2, sm=6),
                        dbc.Col([
                            html.Label('Touch Side', className='small fw-semibold mb-1'),
                            dcc.Dropdown(
                                id='fxv-touch-dir',
                                options=[
                                    {'label': 'UP (Above Spot)', 'value': 'UP'},
                                    {'label': 'DOWN (Below Spot)', 'value': 'DOWN'},
                                ],
                                value='UP',
                                clearable=False,
                                className='text-light',
                            ),
                        ], md=2, sm=6),
                        dbc.Col([
                            html.Label('DNT Tenor', className='small fw-semibold mb-1'),
                            dcc.Dropdown(
                                id='fxv-touch-tenor',
                                options=[
                                    {'label': '1M', 'value': 1},
                                    {'label': '2M', 'value': 2},
                                    {'label': '3M (Default)', 'value': 3},
                                    {'label': '6M', 'value': 6},
                                    {'label': '1Y', 'value': 12},
                                ],
                                value=3,
                                clearable=False,
                                className='text-light',
                            ),
                        ], md=1, sm=4),
                        dbc.Col([
                            html.Label('Lookback', className='small fw-semibold mb-1'),
                            dcc.Dropdown(
                                id='fxv-touch-lookback',
                                options=[
                                    {'label': '1Y', 'value': 1},
                                    {'label': '3Y', 'value': 3},
                                    {'label': '5Y', 'value': 5},
                                ],
                                value=3,
                                clearable=False,
                                className='text-light',
                            ),
                        ], md=1, sm=4),
                        dbc.Col([
                            html.Label('Regime', className='small fw-semibold mb-1'),
                            dcc.Dropdown(
                                id='fxv-touch-regime',
                                options=[
                                    {'label': 'All History', 'value': 'all'},
                                    {'label': 'Vol Match', 'value': 'vol_match'},
                                    {'label': 'Trend Match', 'value': 'trend_match'},
                                    {'label': 'Low Vol', 'value': 'low_vol'},
                                    {'label': 'High Vol', 'value': 'high_vol'},
                                ],
                                value='all',
                                clearable=False,
                                className='text-light',
                            ),
                        ], md=2, sm=4),
                        dbc.Col([
                            html.Label('Payout Ccy', className='small fw-semibold mb-1'),
                            dcc.Dropdown(
                                id='fxv-touch-payout',
                                options=[
                                    {'label': 'Base (UBS Std)', 'value': 'BASE'},
                                    {'label': 'USD', 'value': 'USD'},
                                    {'label': 'Quote Ccy', 'value': 'QUOTE'},
                                ],
                                value='BASE',
                                clearable=False,
                                className='text-light',
                            ),
                        ], md=2, sm=6),
                        dbc.Col([
                            html.Label('Grid Color Metric', className='small fw-semibold mb-1'),
                            dcc.Dropdown(
                                id='fxv-touch-metric',
                                options=[
                                    {'label': 'Max Payout Multiple (x)', 'value': 'max_payout_x'},
                                    {'label': 'Option Premium (%)', 'value': 'premium_pct'},
                                    {'label': 'Hist. Touch / DNT Surv (%)', 'value': 'hist_prob'},
                                    {'label': 'Discounted Edge vs Mid (%)', 'value': 'edge_pct'},
                                    {'label': 'Net Long Edge (vs Ask, %)', 'value': 'long_edge'},
                                    {'label': 'Net Short Edge (vs Bid, %)', 'value': 'short_edge'},
                                    {'label': 'Historical ROI (%)', 'value': 'roi_pct'},
                                ],
                                value='max_payout_x',
                                clearable=False,
                                className='text-light',
                            ),
                        ], md=2, sm=6),
                    ], className='g-2 align-items-end'),
                ], className='py-3 px-3'),
                className='bg-dark border-info mb-3',
            ),
            dcc.Loading(html.Div(id='fxv-touch-dnt-output')),
        ])
        default_dd2 = 'USDJPY' if default_gp != 'USDJPY' else 'EURUSD'
        dual_digital_panel = html.Div([
            dbc.Card(
                dbc.CardBody([
                    dbc.Row([
                        dbc.Col([
                            html.H5('Dual Digital (2-Pair Correlation) Pricer & Joint-Hit Matrix', className='mb-0 text-info'),
                            html.Small(
                                'Common USD-measure 5-Pillar SABR Breeden-Litzenberger marginals joined via exact Bivariate Gaussian Copula: '
                                'inspect Cega, Correlation Ladder, 5×5 Joint Payout Matrix, and Empirical Joint-Hit Rate.',
                                className='text-muted',
                            ),
                        ], width=12, className='mb-3'),
                        dbc.Col([
                            html.Label('Pair 1', className='small fw-semibold mb-1'),
                            dcc.Dropdown(id='fxv-dd-pair1', options=[{'label': p, 'value': p} for p in grid_pairs], value=default_gp, clearable=False, className='text-light'),
                        ], md=2, sm=6),
                        dbc.Col([
                            html.Label('Dir 1 / OTM %', className='small fw-semibold mb-1'),
                            dbc.InputGroup([
                                dcc.Dropdown(
                                    id='fxv-dd-dir1',
                                    options=[{'label': 'CALL', 'value': 'CALL'}, {'label': 'PUT', 'value': 'PUT'}],
                                    value='CALL',
                                    clearable=False,
                                    style={'width': '55%'},
                                    className='text-light',
                                ),
                                dbc.Input(id='fxv-dd-otm1', type='number', value=2.0, min=0.0, max=15.0, step=0.5, style={'width': '45%'}),
                            ], size='sm'),
                        ], md=2, sm=6),
                        dbc.Col([
                            html.Label('Pair 2', className='small fw-semibold mb-1'),
                            dcc.Dropdown(id='fxv-dd-pair2', options=[{'label': p, 'value': p} for p in grid_pairs], value=default_dd2, clearable=False, className='text-light'),
                        ], md=2, sm=6),
                        dbc.Col([
                            html.Label('Dir 2 / OTM %', className='small fw-semibold mb-1'),
                            dbc.InputGroup([
                                dcc.Dropdown(
                                    id='fxv-dd-dir2',
                                    options=[{'label': 'CALL', 'value': 'CALL'}, {'label': 'PUT', 'value': 'PUT'}],
                                    value='PUT',
                                    clearable=False,
                                    style={'width': '55%'},
                                    className='text-light',
                                ),
                                dbc.Input(id='fxv-dd-otm2', type='number', value=2.0, min=0.0, max=15.0, step=0.5, style={'width': '45%'}),
                            ], size='sm'),
                        ], md=2, sm=6),
                        dbc.Col([
                            html.Label('Tenor', className='small fw-semibold mb-1'),
                            dcc.Dropdown(
                                id='fxv-dd-tenor',
                                options=[{'label': '1M', 'value': 1}, {'label': '2M', 'value': 2}, {'label': '3M', 'value': 3}, {'label': '6M', 'value': 6}, {'label': '1Y', 'value': 12}],
                                value=3,
                                clearable=False,
                                className='text-light',
                            ),
                        ], md=1, sm=4),
                        dbc.Col([
                            html.Label('Corr Source', className='small fw-semibold mb-1'),
                            dcc.Dropdown(
                                id='fxv-dd-corr-mode',
                                options=[
                                    {'label': 'Empirical 1Y', 'value': 'emp_1y'},
                                    {'label': 'Empirical 3M', 'value': 'emp_3m'},
                                    {'label': 'Custom ρ', 'value': 'custom'},
                                ],
                                value='emp_1y',
                                clearable=False,
                                className='text-light',
                            ),
                        ], md=1, sm=4),
                        dbc.Col([
                            html.Label('Custom ρ (-0.9 to +0.9)', className='small fw-semibold mb-1'),
                            dbc.Input(id='fxv-dd-corr-val', type='number', value=-0.45, min=-0.95, max=0.95, step=0.05, size='sm'),
                        ], md=2, sm=4),
                    ], className='g-2 align-items-end'),
                ], className='py-3 px-3'),
                className='bg-dark border-info mb-3',
            ),
            dcc.Loading(html.Div(id='fxv-dual-digital-output')),
        ])
        vanilla_spreads_panel = html.Div([
            dbc.Card(
                dbc.CardBody([
                    dbc.Row([
                        dbc.Col([
                            html.H5('Vanilla Call Spread & Put Spread Structuring Grids (5-Pt Spline-SABR)', className='mb-0 text-info'),
                            html.Small(
                                'Long K1 / Short K2 capped directional spreads priced off the live 5-pillar SABR smile with dealer Bid/Ask, '
                                'discount vs outright vanilla, signed 1M roll-down, breakeven, and discounted regime-conditioned historical ROI.',
                                className='text-muted',
                            ),
                        ], width=12, className='mb-3'),
                        dbc.Col([
                            html.Label('Pair', className='small fw-semibold mb-1'),
                            dcc.Dropdown(
                                id='fxv-vspr-pair',
                                options=[{'label': p, 'value': p} for p in grid_pairs],
                                value=default_gp,
                                clearable=False,
                                className='text-light',
                            ),
                        ], md=2, sm=6),
                        dbc.Col([
                            html.Label('Tenor', className='small fw-semibold mb-1'),
                            dcc.Dropdown(
                                id='fxv-vspr-tenor',
                                options=[
                                    {'label': '1M', 'value': 1},
                                    {'label': '2M', 'value': 2},
                                    {'label': '3M (Default)', 'value': 3},
                                    {'label': '6M', 'value': 6},
                                    {'label': '1Y', 'value': 12},
                                ],
                                value=3,
                                clearable=False,
                                className='text-light',
                            ),
                        ], md=2, sm=6),
                        dbc.Col([
                            html.Label('Lookback', className='small fw-semibold mb-1'),
                            dcc.Dropdown(
                                id='fxv-vspr-lookback',
                                options=[
                                    {'label': '1Y', 'value': 1},
                                    {'label': '3Y', 'value': 3},
                                    {'label': '5Y', 'value': 5},
                                ],
                                value=3,
                                clearable=False,
                                className='text-light',
                            ),
                        ], md=1, sm=4),
                        dbc.Col([
                            html.Label('Regime Filter', className='small fw-semibold mb-1'),
                            dcc.Dropdown(
                                id='fxv-vspr-regime',
                                options=[
                                    {'label': 'All History', 'value': 'all'},
                                    {'label': 'Vol Match', 'value': 'vol_match'},
                                    {'label': 'Trend Match', 'value': 'trend_match'},
                                    {'label': 'Low Vol', 'value': 'low_vol'},
                                    {'label': 'High Vol', 'value': 'high_vol'},
                                ],
                                value='all',
                                clearable=False,
                                className='text-light',
                            ),
                        ], md=2, sm=4),
                        dbc.Col([
                            html.Label('Grid Color Metric', className='small fw-semibold mb-1'),
                            dcc.Dropdown(
                                id='fxv-vspr-metric',
                                options=[
                                    {'label': 'Max Payout Multiple (x)', 'value': 'max_payout_x'},
                                    {'label': 'Spread Premium (% Notional)', 'value': 'premium_pct'},
                                    {'label': 'Discount vs Outright Vanilla (%)', 'value': 'discount_pct'},
                                    {'label': 'Hist. Prob of Profit (%)', 'value': 'prob_profit_pct'},
                                    {'label': 'Hist. Max Payout Hit (%)', 'value': 'max_pay_hit_pct'},
                                    {'label': 'Net Long Edge (vs Ask, %)', 'value': 'long_edge'},
                                    {'label': 'Net Short Edge (vs Bid, %)', 'value': 'short_edge'},
                                    {'label': 'Historical Realized ROI (%)', 'value': 'hist_roi_pct'},
                                    {'label': 'Signed 1M Roll-Down (%)', 'value': 'roll_1m_pct'},
                                ],
                                value='max_payout_x',
                                clearable=False,
                                className='text-light',
                            ),
                        ], md=3, sm=4),
                        dbc.Col([
                            html.Label('K1 Step (%)', className='small fw-semibold mb-1'),
                            dbc.Input(
                                id='fxv-vspr-k1-step',
                                type='number', min=0.1, max=5.0, step=0.1, value=0.5, debounce=True, size='sm',
                                className='bg-dark text-light border-secondary',
                            ),
                        ], md=1, sm=6),
                        dbc.Col([
                            html.Label('Cap Step (%)', className='small fw-semibold mb-1'),
                            dbc.Input(
                                id='fxv-vspr-k2-step',
                                type='number', min=0.1, max=5.0, step=0.1, value=0.5, debounce=True, size='sm',
                                className='bg-dark text-light border-secondary',
                            ),
                        ], md=1, sm=6),
                    ], className='g-2 align-items-end'),
                ], className='py-3 px-3'),
                className='bg-dark border-info mb-3',
            ),
            dcc.Loading(html.Div(id='fxv-van-spread-output')),
        ])
        exotics_suite_tabs = dbc.Tabs(
            [
                dbc.Tab(exotics_grid_panel, label='ERKO / RKO & Digital Grids', tab_id='fxv-suite-erko-dig'),
                dbc.Tab(vanilla_spreads_panel, label='Vanilla Call & Put Spreads', tab_id='fxv-suite-van-spreads'),
                dbc.Tab(touch_dnt_panel, label='One-Touch / No-Touch & DNT', tab_id='fxv-suite-touch-dnt'),
                dbc.Tab(dual_digital_panel, label='Dual Digital (2-Pair Corr)', tab_id='fxv-suite-dual-dig'),
            ],
            id='fxv-exotics-suite-tabs',
            active_tab='fxv-suite-erko-dig',
            className='mt-2 mb-2',
        )
        scanner_controls = dbc.Card(
            dbc.CardBody([
                dbc.Row([
                    dbc.Col([
                        html.Label('Strike Convention', className='small fw-semibold mb-1'),
                        dcc.Dropdown(
                            id='fxv-opt-strike-mode',
                            options=[
                                {'label': '25D Strike / 10D KO (Default)', 'value': 'delta_25'},
                                {'label': '15D Strike / 5D KO', 'value': 'delta_15'},
                                {'label': '25D Strike / 15D KO (Tight)', 'value': 'delta_25_15_ko'},
                                {'label': 'Vol-Scaled (0.75σ / 1.5σ)', 'value': 'sigma'},
                                {'label': 'Fixed % OTM (Legacy)', 'value': 'fixed_pct'},
                            ],
                            value='delta_25',
                            clearable=False,
                            className='text-light',
                        ),
                    ], md=3, sm=6),
                    dbc.Col([
                        html.Label('Idea Tenor', className='small fw-semibold mb-1'),
                        dcc.Dropdown(
                            id='fxv-opt-idea-tenor',
                            options=[
                                {'label': '1M', 'value': '1M'},
                                {'label': '3M (Default)', 'value': '3M'},
                                {'label': '6M', 'value': '6M'},
                                {'label': '1Y', 'value': '1Y'},
                            ],
                            value='3M',
                            clearable=False,
                            className='text-light',
                        ),
                    ], md=2, sm=6),
                    dbc.Col([
                        html.Label('Historical Regime', className='small fw-semibold mb-1'),
                        dcc.Dropdown(
                            id='fxv-opt-regime',
                            options=[
                                {'label': 'All History', 'value': 'all'},
                                {'label': 'Vol Regime Match', 'value': 'vol_match'},
                                {'label': 'Trend Match (20D)', 'value': 'trend_match'},
                                {'label': 'Low Vol Tercile', 'value': 'low_vol'},
                                {'label': 'High Vol Tercile', 'value': 'high_vol'},
                            ],
                            value='all',
                            clearable=False,
                            className='text-light',
                        ),
                    ], md=2, sm=6),
                    dbc.Col([
                        html.Label('\u00a0', className='d-block small mb-1'),
                        html.Div([
                            dbc.Button('Run Options & Idea Scanner', id='fxv-options-btn', color='primary', size='sm', className='me-2'),
                            dbc.Button('Send to Vol Backtest', id='fxv-opt-send-bt-btn', color='info', outline=True, size='sm', className='me-2'),
                            dbc.Button('🔄 Refresh Live Smile', id='fxv-smile-refresh-btn', color='success', outline=True, size='sm', className='me-2'),
                            html.Span(id='fxv-smile-refresh-status', className='small text-muted align-middle'),
                        ], className='d-flex flex-wrap align-items-center gap-1'),
                    ], md=5, sm=12),
                ], className='g-2 align-items-end'),
            ], className='py-2 px-3'),
            className='bg-dark border-primary mb-3',
        )
        workspace_tabs = dbc.Tabs(
            [
                dbc.Tab(
                    dcc.Loading(html.Div(children=init_opt, id='fxv-options-results')),
                    label='🎯 Trade Ideas & Decision Maps',
                    tab_id='ws-ideas-maps',
                    className='pt-2',
                ),
                dbc.Tab(
                    html.Div([
                        html.Small(
                            'Single-pair interactive heatmaps (ERKO, RKO, Vanilla Call & Put Spreads, Digital, One-Touch / No-Touch, DNT & Dual Digital). '
                            'Click "Drill Into Exotics Grid" on any Trade Idea row to jump straight here with pair, side, and tenor pre-loaded.',
                            className='text-muted d-block mb-2',
                        ),
                        exotics_suite_tabs,
                    ]),
                    label='📊 ERKO / RKO / Spreads / Digital / DNT Grids',
                    tab_id='ws-exotics-grids',
                    className='pt-2',
                ),
            ],
            id='fxv-opt-workspace-tabs',
            active_tab='ws-ideas-maps',
            className='mb-3',
        )
        return html.Div([
            html.H5('FX Options Scanners — Trade-Idea Funnel & Exotics Structuring Suite'),
            html.P(
                'Switch between Cross-Pair Trade Ideas & Decision Maps and the Single-Pair ERKO / RKO / Digital / Touch / DNT Heatmap Grids right at the top.',
                className='text-muted small mb-2',
            ),
            scanner_controls,
            workspace_tabs,
        ])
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
        default_pair = pairs[0] if pairs else 'EURUSD'
        try:
            init_micro = compute_microstructure(1, default_pair, 30)
        except Exception:
            pass
        return html.Div([
            html.H5('Microstructure (Liquidity, Interactive VWAP & Order Book)'),
            html.P(
                'Intraday FX liquidity profile, interactive Anchored / Rolling VWAP with ±1σ/±2σ bands, and synced volume profile. '
                'Drag/zoom the price chart to measure any VWAP window, or click any bar to drop an Anchored VWAP.',
                className='text-muted mb-3',
            ),
            dbc.Row([
                dbc.Col([
                    html.Label('Select Pair', className='small fw-semibold'),
                    dcc.Dropdown(
                        id='fxv-micro-pair',
                        options=[{'label': p, 'value': p} for p in pairs],
                        value=default_pair,
                        clearable=False,
                        className='text-light mb-2',
                    ),
                ], md=3, sm=6),
                dbc.Col([
                    html.Label('Lookback Days', className='small fw-semibold'),
                    dbc.Input(id='fxv-micro-lb', type='number', value=30, min=1, max=90, size='sm'),
                ], md=2, sm=6),
                dbc.Col([
                    html.Label('VWAP Window Preset', className='small fw-semibold'),
                    dcc.Dropdown(
                        id='fxv-micro-vwap-preset',
                        options=[
                            {'label': '4H Rolling', 'value': '4H'},
                            {'label': '24H Rolling', 'value': '24H'},
                            {'label': 'Session Open (SGT)', 'value': 'SESSION'},
                            {'label': '3D Rolling', 'value': '3D'},
                            {'label': '1W Rolling (Default)', 'value': '1W'},
                            {'label': '2W Rolling', 'value': '2W'},
                            {'label': 'Full Lookback', 'value': 'FULL'},
                            {'label': 'Custom Hours', 'value': 'CUSTOM'},
                        ],
                        value='1W',
                        clearable=False,
                        className='text-light mb-2',
                    ),
                ], md=3, sm=6),
                dbc.Col([
                    html.Label('Custom Hours', className='small fw-semibold'),
                    dbc.Input(id='fxv-micro-custom-hrs', type='number', value=48, min=1, max=2160, step=1, size='sm'),
                ], md=1, sm=6),
                dbc.Col([
                    html.Label('\u00a0', className='d-block small'),
                    dbc.Button('📊 Analyze', id='fxv-micro-btn', color='primary', size='sm', className='me-1 mb-2'),
                    dbc.Button('🔄 Live Bars', id='fxv-micro-refresh-btn', color='outline-info', size='sm', className='me-1 mb-2'),
                    dbc.Button('↺ Reset', id='fxv-micro-reset-anchor-btn', color='outline-secondary', size='sm', className='mb-2'),
                ], md=3, sm=12),
            ], className='g-2 align-items-end mb-2'),
            dbc.Row([
                dbc.Col([
                    dbc.Switch(
                        id='fxv-micro-vwap-bands',
                        label='Show ±1σ / ±2σ VWAP Bands',
                        value=True,
                        className='small',
                    ),
                ], width='auto'),
                dbc.Col([
                    dbc.Switch(
                        id='fxv-micro-sync-vp',
                        label='Sync Volume Profile to Active VWAP Window',
                        value=True,
                        className='small',
                    ),
                ], width='auto'),
            ], className='mb-3 g-3'),
            dcc.Store(id='fxv-micro-anchor-store', data={'anchor_time': None, 'window_start': None, 'window_end': None, 'mode': 'preset'}),
            dcc.Loading(html.Div(children=init_micro, id='fxv-micro-results')),
        ])
    elif active_tab == 'tab-crowded-trades':
        init_crowd = html.Div()
        try:
            init_crowd = compute_crowded_trades(1)
        except Exception:
            pass
        return html.Div([html.H5('Crowded Trades Monitor'), html.P('Assess extreme positioning based on historical z-scores and momentum.', className='text-muted'), dbc.Button('📊 Scan Positioning', id='fxv-crowded-btn', color='primary', className='mb-3'), dcc.Loading(html.Div(children=init_crowd, id='fxv-crowded-results'))])
    elif active_tab == 'tab-bimodal-event':
        default_p = pairs[0] if pairs else 'EURUSD'
        return build_bimodal_event_layout(default_pair=default_p)
    elif active_tab == 'tab-correlation':
        init_corr = html.Div()
        try:
            init_corr = compute_correlation(1, 'spot', pairs, lookback or 1)
        except Exception:
            pass
        return html.Div([html.H5('Correlation Matrix'), dbc.Row([dbc.Col([html.Label('Metric'), dcc.Dropdown(id='fxv-corr-mode', options=[{'label': 'Spot Returns', 'value': 'spot'}, {'label': 'Implied Vol Changes', 'value': 'vol'}], value='spot', className='text-light mb-3')], width=4)]), dbc.Button('📊 Compute Correlation', id='fxv-corr-btn', color='primary', className='mb-3'), dcc.Loading(html.Div(children=init_corr, id='fxv-corr-results'))])
    return html.Div()

@app.callback(
    [
        Output('fxv-3d-surface-graph', 'figure'),
        Output('fxv-bench-term-structure', 'figure'),
        Output('fxv-greeks-panel', 'children'),
    ],
    [
        Input('fxv-mon-pair', 'value'),
        Input('fxv-3d-tenor-scale', 'value'),
    ],
    prevent_initial_call=True,
)
def update_vol_mon_benchmark(selected_pair, tenor_scale='sqrt_t'):
    if not selected_pair:
        return dash.no_update, dash.no_update, dash.no_update
    scale = tenor_scale or 'sqrt_t'
    triggered_id = None
    try:
        if callback_context and callback_context.triggered:
            triggered_id = callback_context.triggered[0]['prop_id'].split('.')[0]
    except Exception:
        triggered_id = None
    if triggered_id == 'fxv-3d-tenor-scale':
        return (
            _build_3d_vol_surface(selected_pair, tenor_scale=scale),
            dash.no_update,
            dash.no_update,
        )
    return (
        _build_3d_vol_surface(selected_pair, tenor_scale=scale),
        _build_default_vol_surface(selected_pair),
        _build_surface_greeks_panel(selected_pair),
    )


@app.callback(
    Output('fxv-noarb-strip', 'children'),
    Input('fxv-mon-pair', 'value'),
    prevent_initial_call=True,
)
def update_vol_mon_noarb_strip(selected_pair):
    if not selected_pair:
        return dash.no_update
    return _build_surface_noarb_strip(selected_pair)


def _safe_float_list(series: pd.Series, decimals: int = 4) -> list[float | None]:
    out: list[float | None] = []
    for v in series:
        try:
            fv = float(v)
            out.append(round(fv, decimals) if math.isfinite(fv) else None)
        except Exception:
            out.append(None)
    return out


def _build_exact_option_realization_section(
    pair: str,
    tenor,
    iv_series: pd.Series,
    spot_series: pd.Series | None,
    *,
    align_by: str = "entry",
    metric_mode: str = "rms",
    ev_show: bool = False,
    ev_types=None,
) -> tuple[go.Figure, html.Div]:
    """Build exact calendar-matched Entry IV vs Subsequent Realized Vol / Straddle chart using the FX vol backtest framework.

    Supports three metric modes:
    - ``rms`` (default): Unweighted zero-mean RMS realized vol (exact 1M Variance Swap realization) vs Entry IV.
    - ``gamma_weighted``: Garman-Kohlhagen dollar-gamma weighted realized vol (exact daily delta-hedged ATM straddle
      implied-vol equivalent) vs Entry IV, with unweighted RMS RV overlaid faintly to highlight path-dependence.
    - ``unhedged_straddle``: Terminal spot move ``|S_T / S_t - 1|`` (%) vs exact GK ATM straddle breakeven (%).
    """
    from plotly.subplots import make_subplots
    from src.backtest.fx_vol_backtest_engine import compute_exact_option_realization

    mode = str(align_by or "entry").strip().lower()
    if mode not in ("entry", "expiry"):
        mode = "entry"
    metric = str(metric_mode or "rms").strip().lower()
    if metric not in ("rms", "gamma_weighted", "unhedged_straddle"):
        metric = "rms"

    if spot_series is None or spot_series.dropna().empty or iv_series is None or iv_series.dropna().empty:
        fig_empty = go.Figure()
        fig_empty.add_annotation(
            text=f"Spot history unavailable for {pair} — cannot compute exact option-life realized vol.",
            xref="paper", yref="paper", x=0.5, y=0.5, showarrow=False,
            font=dict(color="#ffbe0b", size=13),
        )
        fig_empty.update_layout(template="plotly_dark", title=f"{pair} — Exact {tenor}M Implied vs Realized Vol", height=460)
        return fig_empty, html.Div()

    real_df, summary = compute_exact_option_realization(pair, spot_series, iv_series, tenor=tenor)
    tenor_lbl = summary.get("tenor_label", f"{tenor}M")
    if real_df.empty:
        fig_empty = go.Figure()
        fig_empty.add_annotation(
            text=f"Insufficient overlapping spot & {tenor_lbl} IV history for {pair}.",
            xref="paper", yref="paper", x=0.5, y=0.5, showarrow=False,
            font=dict(color="#ffbe0b", size=13),
        )
        fig_empty.update_layout(template="plotly_dark", title=f"{pair} — Exact {tenor_lbl} Implied vs Realized Vol", height=460)
        return fig_empty, html.Div()

    expired = real_df[real_df["is_expired"]].copy()
    unexpired = real_df[~real_df["is_expired"]].copy()

    def _hover_meta(df_part: pd.DataFrame) -> list[list[str]]:
        rows: list[list[str]] = []
        for _, r in df_part.iterrows():
            ent = pd.Timestamp(r["entry_date"]).strftime("%Y-%m-%d")
            exp_val = r["expiry_date"] if pd.notna(r["expiry_date"]) else r["expiry_target"]
            exp_s = pd.Timestamp(exp_val).strftime("%Y-%m-%d") if pd.notna(exp_val) else "N/A"
            n_td = int(r["trading_days"]) if pd.notna(r["trading_days"]) else 0
            n_cd = int(r["cal_days"]) if pd.notna(r["cal_days"]) else 0
            iv_s = f"{float(r['entry_iv_pct']):.2f}%" if pd.notna(r["entry_iv_pct"]) else "N/A"
            rv_s = f"{float(r['realized_vol_pct']):.2f}%" if pd.notna(r["realized_vol_pct"]) else "Unexpired"
            gw_s = f"{float(r['gamma_weighted_rv_pct']):.2f}%" if pd.notna(r["gamma_weighted_rv_pct"]) else "Unexpired"
            if metric == "gamma_weighted":
                diff_s = (
                    f"{float(r['gamma_rv_minus_implied']):+.2f}v (Hedged PnL {float(r['gamma_hedged_pnl_pct']):+.2f}%)"
                    if pd.notna(r["gamma_rv_minus_implied"]) and pd.notna(r["gamma_hedged_pnl_pct"])
                    else "Open"
                )
            elif metric == "unhedged_straddle":
                diff_s = f"{float(r['unhedged_pnl_pct']):+.2f}% spot" if pd.notna(r["unhedged_pnl_pct"]) else "Open"
            else:
                diff_s = f"{float(r['realized_minus_implied']):+.2f}v" if pd.notna(r["realized_minus_implied"]) else "Open"
            move_s = (
                f"{float(r['spot_move_pct']):.2f}% vs BE {float(r['be_move_pct']):.2f}%"
                if pd.notna(r["spot_move_pct"]) and pd.notna(r["be_move_pct"])
                else f"BE {float(r['be_move_pct']):.2f}%" if pd.notna(r["be_move_pct"]) else "N/A"
            )
            rows.append([ent, exp_s, f"{n_td}d / {n_cd}c", iv_s, rv_s, gw_s, diff_s, move_s])
        return rows

    fig = make_subplots(
        rows=2,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.07,
        row_heights=[0.68, 0.32],
    )

    hover_tpl = (
        "Entry: %{customdata[0]} → Expiry: %{customdata[1]} (%{customdata[2]})<br>"
        "Entry IV: %{customdata[3]} | RMS RV: %{customdata[4]} | Gamma-Wtd RV: %{customdata[5]}<br>"
        "Active Spread / PnL: %{customdata[6]}<br>"
        "Terminal Spot Move: %{customdata[7]}<extra></extra>"
    )

    if metric == "gamma_weighted":
        entry_col = "entry_iv_pct"
        real_col = "gamma_weighted_rv_pct"
        spread_col = "gamma_rv_minus_implied"
        acc_col = "accrued_gamma_rv_pct"
        entry_lbl = f"Entry {tenor_lbl} Implied Vol"
        real_lbl = f"Gamma-Weighted RV [t → Expiry] (GK Hedged Straddle)"
        spread_lbl = "Gamma-Weighted RV − Entry IV (vpts)"
        acc_lbl = f"Accrued Gamma-Wtd RV (Unexpired < {tenor_lbl})"
        y1_title = "Volatility (%)"
        y2_title = "Γ-RV − IV (vpts)"
        metric_title = "Gamma-Weighted RV (Delta-Hedged ATM Straddle)"
    elif metric == "unhedged_straddle":
        entry_col = "be_move_pct"
        real_col = "spot_move_pct"
        spread_col = "unhedged_pnl_pct"
        acc_col = "accrued_spot_move_pct"
        entry_lbl = f"ATM Straddle Breakeven ({tenor_lbl} GK Premium %)"
        real_lbl = f"Terminal Spot Move |S_T / S_t − 1| (%)"
        spread_lbl = "Unhedged Straddle PnL (Move − BE, % Spot)"
        acc_lbl = f"Accrued Spot Move to Date (Unexpired < {tenor_lbl})"
        y1_title = "Spot Move / Breakeven (%)"
        y2_title = "Move − BE (% Spot)"
        metric_title = "Unhedged ATM Straddle (Spot Move vs Breakeven)"
    else:
        entry_col = "entry_iv_pct"
        real_col = "realized_vol_pct"
        spread_col = "realized_minus_implied"
        acc_col = "accrued_rv_pct"
        entry_lbl = f"Entry {tenor_lbl} Implied Vol"
        real_lbl = f"Exact Realized Vol [t → Expiry] (RMS Var Swap)"
        spread_lbl = "Realized − Entry IV (vpts)"
        acc_lbl = f"Accrued RMS RV to Date (Unexpired < {tenor_lbl})"
        y1_title = "Volatility (%)"
        y2_title = "RV − IV (vpts)"
        metric_title = "RMS Realized Vol (Variance Swap)"

    if mode == "expiry":
        # Align settled cohorts on their exact Expiry Date T
        if metric != "unhedged_straddle":
            live_iv_clean = pd.to_numeric(iv_series, errors="coerce").dropna()
            live_x = [pd.Timestamp(d).strftime("%Y-%m-%d") for d in live_iv_clean.index]
            fig.add_trace(
                go.Scatter(
                    x=live_x,
                    y=_safe_float_list(live_iv_clean),
                    name=f"Live {tenor_lbl} IV (on Date T)",
                    mode="lines",
                    line=dict(color="rgba(0, 188, 212, 0.40)", width=1.4),
                    hovertemplate="Date: %{x}<br>Live IV: %{y:.2f}%<extra></extra>",
                ),
                row=1, col=1,
            )
        if not expired.empty:
            exp_x = [pd.Timestamp(d).strftime("%Y-%m-%d") for d in expired["expiry_date"]]
            exp_cd = _hover_meta(expired)
            fig.add_trace(
                go.Scatter(
                    x=exp_x,
                    y=_safe_float_list(expired[entry_col]),
                    customdata=exp_cd,
                    name=f"{entry_lbl} (Exact t → T)",
                    mode="lines",
                    line=dict(color="#00e5ff", width=2.2, dash="dash"),
                    hovertemplate=hover_tpl,
                ),
                row=1, col=1,
            )
            fig.add_trace(
                go.Scatter(
                    x=exp_x,
                    y=_safe_float_list(expired[real_col]),
                    customdata=exp_cd,
                    name=real_lbl,
                    mode="lines",
                    line=dict(color="#ff9800", width=2.3),
                    hovertemplate=hover_tpl,
                ),
                row=1, col=1,
            )
            if metric == "gamma_weighted":
                fig.add_trace(
                    go.Scatter(
                        x=exp_x,
                        y=_safe_float_list(expired["realized_vol_pct"]),
                        customdata=exp_cd,
                        name="Unweighted RMS RV (Ref)",
                        mode="lines",
                        line=dict(color="rgba(255, 255, 255, 0.42)", width=1.4, dash="dot"),
                        hovertemplate=hover_tpl,
                    ),
                    row=1, col=1,
                )
            spread_vals = _safe_float_list(expired[spread_col])
            bar_colors = [
                "#00e676" if (v is not None and v >= 0.0) else "#ff5252"
                for v in spread_vals
            ]
            fig.add_trace(
                go.Bar(
                    x=exp_x,
                    y=spread_vals,
                    customdata=exp_cd,
                    name=spread_lbl,
                    marker_color=bar_colors,
                    opacity=0.82,
                    hovertemplate=hover_tpl,
                ),
                row=2, col=1,
            )
        title_txt = f"{pair} — Exact {tenor_lbl} {metric_title} (Aligned by Expiry Date T · QuantLib Calendar)"
        x_title = "Option Expiry Date (T)"
    else:
        # Default: Align by Entry / Trade Date t
        all_x = [pd.Timestamp(d).strftime("%Y-%m-%d") for d in real_df["entry_date"]]
        all_cd = _hover_meta(real_df)
        fig.add_trace(
            go.Scatter(
                x=all_x,
                y=_safe_float_list(real_df[entry_col]),
                customdata=all_cd,
                name=f"{entry_lbl} (Trade Date t)",
                mode="lines",
                line=dict(color="#00e5ff", width=2.2),
                hovertemplate=hover_tpl,
            ),
            row=1, col=1,
        )
        if not expired.empty:
            exp_x = [pd.Timestamp(d).strftime("%Y-%m-%d") for d in expired["entry_date"]]
            exp_cd = _hover_meta(expired)
            fig.add_trace(
                go.Scatter(
                    x=exp_x,
                    y=_safe_float_list(expired[real_col]),
                    customdata=exp_cd,
                    name=real_lbl,
                    mode="lines",
                    line=dict(color="#ff9800", width=2.3),
                    hovertemplate=hover_tpl,
                ),
                row=1, col=1,
            )
            if metric == "gamma_weighted":
                fig.add_trace(
                    go.Scatter(
                        x=exp_x,
                        y=_safe_float_list(expired["realized_vol_pct"]),
                        customdata=exp_cd,
                        name="Unweighted RMS RV (Ref)",
                        mode="lines",
                        line=dict(color="rgba(255, 255, 255, 0.42)", width=1.4, dash="dot"),
                        hovertemplate=hover_tpl,
                    ),
                    row=1, col=1,
                )
            spread_vals = _safe_float_list(expired[spread_col])
            bar_colors = [
                "#00e676" if (v is not None and v >= 0.0) else "#ff5252"
                for v in spread_vals
            ]
            fig.add_trace(
                go.Bar(
                    x=exp_x,
                    y=spread_vals,
                    customdata=exp_cd,
                    name=spread_lbl,
                    marker_color=bar_colors,
                    opacity=0.82,
                    hovertemplate=hover_tpl,
                ),
                row=2, col=1,
            )
        if not unexpired.empty:
            acc_valid = unexpired.dropna(subset=[acc_col])
            if not acc_valid.empty:
                acc_x = [pd.Timestamp(d).strftime("%Y-%m-%d") for d in acc_valid["entry_date"]]
                acc_y = _safe_float_list(acc_valid[acc_col])
                fig.add_trace(
                    go.Scatter(
                        x=acc_x,
                        y=acc_y,
                        name=acc_lbl,
                        mode="lines",
                        line=dict(color="#ffd54f", width=1.6, dash="dot"),
                        hovertemplate="Entry: %{x}<br>Accrued (Unexpired): %{y:.2f}%<extra></extra>",
                    ),
                    row=1, col=1,
                )
            unexp_start = pd.Timestamp(unexpired["entry_date"].iloc[0]).strftime("%Y-%m-%d")
            unexp_end = pd.Timestamp(unexpired["entry_date"].iloc[-1]).strftime("%Y-%m-%d")
            if unexp_start != unexp_end:
                fig.add_vrect(
                    x0=unexp_start,
                    x1=unexp_end,
                    fillcolor="rgba(255, 213, 79, 0.07)",
                    line_width=0,
                    annotation_text=f"Unexpired (<{tenor_lbl})",
                    annotation_position="top left",
                    annotation_font=dict(size=10, color="#ffd54f"),
                    row=1, col=1,
                )
        title_txt = f"{pair} — Exact {tenor_lbl} {metric_title} (Aligned by Trade Date t · QuantLib Calendar)"
        x_title = "Option Trade / Entry Date (t)"

    fig.add_hline(y=0.0, line_dash="dot", line_color="rgba(255,255,255,0.35)", row=2, col=1)
    fig.update_yaxes(title_text=y1_title, row=1, col=1)
    fig.update_yaxes(title_text=y2_title, row=2, col=1)
    fig.update_xaxes(title_text=x_title, row=2, col=1)
    fig.update_layout(
        template="plotly_dark",
        title=title_txt,
        height=520,
        margin=dict(l=50, r=20, t=55, b=40),
        legend=dict(orientation="h", yanchor="bottom", y=1.01, xanchor="left", x=0.0),
        hovermode="x unified",
    )
    if ev_show and ev_types:
        add_event_labels(fig, event_types=ev_types)

    n_exp = int(summary.get("n_expired", 0))
    if n_exp > 0:
        win_rate = float(summary["long_vol_win_rate_pct"])
        avg_vrp = float(summary["avg_vrp_pct"])
        gw_win = float(summary.get("gamma_win_rate_pct", float("nan")))
        gw_vrp = float(summary.get("avg_gamma_vrp_pct", float("nan")))
        gw_pnl = float(summary.get("avg_gamma_hedged_pnl_pct", float("nan")))
        beat_be = float(summary["straddle_beat_be_rate_pct"])
        avg_unhedged = float(summary.get("avg_unhedged_pnl_pct", float("nan")))
        med_td = int(summary["median_trading_days"])
        med_cd = int(summary["median_cal_days"])

        if metric == "gamma_weighted":
            card2_lbl, card2_val = "HEDGED STRADDLE HIT (Γ-RV > IV)", (f"{gw_win:.1f}%" if math.isfinite(gw_win) else "N/A")
            card2_cls = "text-success" if (math.isfinite(gw_win) and gw_win >= 50) else "text-warning"
            card3_lbl, card3_val = "AVG Γ-WEIGHTED VRP (IV − Γ-RV)", (f"{gw_vrp:+.2f} vpts" if math.isfinite(gw_vrp) else "N/A")
            card3_cls = "text-info" if (math.isfinite(gw_vrp) and gw_vrp >= 0) else "text-success"
            card4_lbl, card4_val = "AVG HEDGED Γ-Θ PNL", (f"{gw_pnl:+.2f}% spot" if math.isfinite(gw_pnl) else "N/A")
            card5_lbl, card5_val = "RMS RV HIT (VAR SWAP)", f"{win_rate:.1f}%"
        elif metric == "unhedged_straddle":
            card2_lbl, card2_val = "STRADDLE BEAT-BE HIT RATE", f"{beat_be:.1f}%"
            card2_cls = "text-success" if beat_be >= 50 else "text-warning"
            card3_lbl, card3_val = "AVG UNHEDGED STRADDLE PNL", (f"{avg_unhedged:+.2f}% spot" if math.isfinite(avg_unhedged) else "N/A")
            card3_cls = "text-success" if (math.isfinite(avg_unhedged) and avg_unhedged >= 0) else "text-danger"
            card4_lbl, card4_val = "HEDGED Γ-RV HIT RATE", (f"{gw_win:.1f}%" if math.isfinite(gw_win) else "N/A")
            card5_lbl, card5_val = "RMS RV HIT (VAR SWAP)", f"{win_rate:.1f}%"
        else:
            card2_lbl, card2_val = "LONG VOL HIT RATE (RMS > IV)", f"{win_rate:.1f}%"
            card2_cls = "text-success" if win_rate >= 50 else "text-warning"
            card3_lbl, card3_val = "AVG VOL RISK PREMIUM (IV − RV)", f"{avg_vrp:+.2f} vpts"
            card3_cls = "text-info" if avg_vrp >= 0 else "text-success"
            card4_lbl, card4_val = "HEDGED Γ-RV HIT RATE", (f"{gw_win:.1f}%" if math.isfinite(gw_win) else "N/A")
            card5_lbl, card5_val = "STRADDLE BEAT-BE", f"{beat_be:.1f}%"

        kpi_strip = dbc.Row([
            dbc.Col(dbc.Card(dbc.CardBody([
                html.Small("EXPIRED COHORTS", className="text-muted d-block"),
                html.H6(f"{n_exp} ({med_td}td / {med_cd}cd med.)", className="mb-0 text-light"),
            ], className="py-2 px-3"), className="bg-dark border-secondary"), md=2, sm=6),
            dbc.Col(dbc.Card(dbc.CardBody([
                html.Small(card2_lbl, className="text-muted d-block"),
                html.H6(card2_val, className=f"mb-0 {card2_cls}"),
            ], className="py-2 px-3"), className="bg-dark border-secondary"), md=3, sm=6),
            dbc.Col(dbc.Card(dbc.CardBody([
                html.Small(card3_lbl, className="text-muted d-block"),
                html.H6(card3_val, className=f"mb-0 {card3_cls}"),
            ], className="py-2 px-3"), className="bg-dark border-secondary"), md=3, sm=6),
            dbc.Col(dbc.Card(dbc.CardBody([
                html.Small(card4_lbl, className="text-muted d-block"),
                html.H6(card4_val, className="mb-0 text-light"),
            ], className="py-2 px-3"), className="bg-dark border-secondary"), md=2, sm=6),
            dbc.Col(dbc.Card(dbc.CardBody([
                html.Small(card5_lbl, className="text-muted d-block"),
                html.H6(card5_val, className="mb-0 text-light"),
            ], className="py-2 px-3"), className="bg-dark border-secondary"), md=2, sm=6),
        ], className="g-2 mt-3 mb-2")
    else:
        kpi_strip = html.Div()

    return fig, kpi_strip


@app.callback(
    Output('fxv-mon-results', 'children'),
    [
        Input('fxv-mon-btn', 'n_clicks'),
        Input('fxv-mon-tenor', 'value'),
        Input('fxv-mon-pair', 'value'),
        Input('fxv-mon-align', 'value'),
        Input('fxv-mon-metric', 'value'),
    ],
    [State('fxv-pairs', 'value'), State('fxv-lb', 'value'), State('fxv-ev-show', 'value'), State('fxv-ev-types', 'value')],
    prevent_initial_call=True
)
def compute_vol_mon(n_clicks, tenor, chart_pair, align_by, metric_mode, pairs, lookback, ev_show, ev_types):
    return _render_vol_mon_results(
        tenor, pairs, lookback, chart_pair, ev_show, ev_types,
        align_by=align_by or 'entry',
        metric_mode=metric_mode or 'rms',
    )


def _render_vol_mon_results(
    tenor,
    pairs,
    lookback,
    chart_pair=None,
    ev_show=False,
    ev_types=None,
    align_by='entry',
    metric_mode='rms',
):
    (_, _, HAS_VOL_LOCAL, _) = get_initial_data()
    if not HAS_VOL_LOCAL or not pairs:
        return dash.no_update
    if not chart_pair:
        chart_pair = pairs[0]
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
        realization_kpis = html.Div()
        if chart_pair in imp_df.columns:
            iv = imp_df[chart_pair].dropna()
            lb_days = int(lookback * 365) if lookback and lookback <= 10 else int(lookback or 365)
            spot_df = get_analyzer().fetch_spot([chart_pair], lookback=lb_days + 45)
            spot_ser = spot_df[chart_pair].dropna() if (spot_df is not None and not spot_df.empty and chart_pair in spot_df.columns) else None
            fig_trend, realization_kpis = _build_exact_option_realization_section(
                chart_pair,
                tenor,
                iv,
                spot_ser,
                align_by=align_by,
                metric_mode=metric_mode,
                ev_show=bool(ev_show),
                ev_types=ev_types,
            )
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
        return html.Div([
            dbc.Row([dbc.Col([table], width=7), dbc.Col([dcc.Graph(figure=fig_z)], width=5)]),
            html.Hr(),
            realization_kpis,
            dcc.Graph(id='fxv-mon-realization-graph', figure=fig_trend, className='mt-2'),
            dcc.Graph(figure=fig_scatter, className='mt-4'),
            regime_div,
        ])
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

def _opt_finite(val):
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def _opt_df_to_safe_records(df):
    if df is None or not isinstance(df, pd.DataFrame) or df.empty:
        return []
    records = []
    for rec in df.to_dict('records'):
        clean = {}
        for k, v in rec.items():
            if isinstance(v, (float, np.floating)):
                fv = float(v)
                clean[str(k)] = round(fv, 6) if math.isfinite(fv) else None
            elif pd.isna(v):
                clean[str(k)] = None
            else:
                clean[str(k)] = v
        records.append(clean)
    return records


def _serialize_scanner_matrices(matrices):
    if not isinstance(matrices, dict) or not matrices:
        return {}
    payload = {
        'is_stale': bool(matrices.get('is_stale', False)),
        'stale_message': str(matrices.get('stale_message') or '') if matrices.get('stale_message') else '',
        'DNT': _opt_df_to_safe_records(matrices.get('DNT')),
    }
    for cat in ('Vanilla', 'Digital', 'ERKO', 'RKO'):
        cat_dict = matrices.get(cat) or {}
        if isinstance(cat_dict, dict):
            payload[cat] = {
                'CALL': _opt_df_to_safe_records(cat_dict.get('CALL')),
                'PUT': _opt_df_to_safe_records(cat_dict.get('PUT')),
            }
        else:
            payload[cat] = {'CALL': [], 'PUT': []}
    return payload


def _build_options_table_style_rules(columns):
    """Build per-column conditional highlighting rules for all prefixed *%tile columns."""
    rules = []
    for col in columns:
        col_str = str(col)
        if col_str.endswith('%tile') and 'chg' not in col_str.lower():
            rules.append({
                'if': {'filter_query': f'{{{col_str}}} < 25', 'column_id': col_str},
                'backgroundColor': 'rgba(0, 200, 83, 0.25)',
                'color': '#b9f6ca',
                'fontWeight': 'bold',
            })
            rules.append({
                'if': {'filter_query': f'{{{col_str}}} > 75', 'column_id': col_str},
                'backgroundColor': 'rgba(255, 23, 68, 0.25)',
                'color': '#ff8a80',
                'fontWeight': 'bold',
            })
    return rules


def _build_options_visual_dashboard(store_data, tenor='3m', side='CALL'):
    """Build executive KPI cards + 5 institutional Plotly charts strictly from scanner store_data."""
    if not isinstance(store_data, dict) or not store_data:
        return dbc.Alert(
            'Options scanner visual metrics unavailable: no governed scanner matrices loaded.',
            color='warning',
            className='mb-3',
        )

    tenor = str(tenor or '3m').lower()
    if tenor not in {'3m', '6m', '12m'}:
        tenor = '3m'
    side = str(side or 'CALL').upper()
    if side not in {'CALL', 'PUT'}:
        side = 'CALL'
    side_label = 'Base Calls (Upside)' if side == 'CALL' else 'Base Puts (Downside)'
    tenor_label = tenor.upper()
    from src.analytics.engines.fx_options_idea_engine import format_pair_direction

    def _by_ccy(rows, key_col='CCY'):
        out = {}
        for r in (rows or []):
            ccy = str(r.get(key_col) or '').strip()
            if ccy:
                out[ccy] = r
        return out

    van_map = _by_ccy((store_data.get('Vanilla') or {}).get(side), 'CCY')
    dig_map = _by_ccy((store_data.get('Digital') or {}).get(side), 'CCY')
    erko_map = _by_ccy((store_data.get('ERKO') or {}).get(side), 'CCY')
    rko_map = _by_ccy((store_data.get('RKO') or {}).get(side), 'CCY')
    dnt_map = _by_ccy(store_data.get('DNT'), 'Currency')

    pairs = list(dict.fromkeys(list(van_map.keys()) + list(dnt_map.keys())))
    if not pairs:
        return dbc.Alert(
            'Options scanner visual metrics unavailable: zero currency rows returned.',
            color='warning',
            className='mb-3',
        )

    # Derive exact live spot per pair from DNT symmetric barriers (fallback to Vanilla strike)
    spot_map = {}
    for p in pairs:
        drow = dnt_map.get(p) or {}
        spot_val = None
        for dt_t in ('1m', '3m', '12m'):
            lo = _opt_finite(drow.get(f'{dt_t}_Lower Bar'))
            hi = _opt_finite(drow.get(f'{dt_t}_Upper Bar'))
            if lo is not None and hi is not None and (lo + hi) > 0:
                spot_val = 0.5 * (lo + hi)
                break
        if spot_val is None:
            vrow = van_map.get(p) or {}
            spot_val = _opt_finite(vrow.get(f'{tenor}_Strike')) or _opt_finite(vrow.get('3m_Strike'))
        spot_map[p] = spot_val

    rows_m = []
    for p in pairs:
        vrow = van_map.get(p) or {}
        dgrow = dig_map.get(p) or {}
        erow = erko_map.get(p) or {}
        rrow = rko_map.get(p) or {}
        dntrow = dnt_map.get(p) or {}
        spot = spot_map.get(p)

        pctile = _opt_finite(vrow.get(f'{tenor}_%tile'))
        pctile_chg = _opt_finite(vrow.get(f'{tenor}_%tile_1m_chg'))
        van_raw = _opt_finite(vrow.get(f'{tenor}_Price'))
        erko_raw = _opt_finite(erow.get(f'{tenor}_Price'))
        rko_raw = _opt_finite(rrow.get(f'{tenor}_Price'))
        dig_price = _opt_finite(dgrow.get(f'{tenor}_Price'))

        # OptionsScanner already outputs Vanilla/ERKO/RKO in % of Base Notional (never divide by spot again!)
        van_pct = van_raw
        erko_pct = erko_raw
        rko_pct = rko_raw

        rko_disc = ((1.0 - rko_raw / van_raw) * 100.0) if (rko_raw is not None and van_raw and van_raw > 0) else None
        erko_disc = ((1.0 - erko_raw / van_raw) * 100.0) if (erko_raw is not None and van_raw and van_raw > 0) else None
        dig_mult = (100.0 / dig_price) if (dig_price is not None and dig_price > 0) else None

        rows_m.append({
            'ccy': p,
            'dir_label': format_pair_direction(p, side, short=True),
            'strike_delta': vrow.get(f'{tenor}_Strike_Delta') or '',
            'spot': spot,
            'strike': _opt_finite(vrow.get(f'{tenor}_Strike')),
            'barrier': _opt_finite(rrow.get(f'{tenor}_Barrier')) or _opt_finite(erow.get(f'{tenor}_Barrier')),
            'pctile': pctile,
            'pctile_chg': pctile_chg,
            'van_raw': van_raw,
            'van_pct': van_pct,
            'erko_raw': erko_raw,
            'erko_pct': erko_pct,
            'rko_raw': rko_raw,
            'rko_pct': rko_pct,
            'rko_disc': rko_disc,
            'erko_disc': erko_disc,
            'dig_price': dig_price,
            'dig_mult': dig_mult,
            'van_decay': _opt_finite(vrow.get(f'{tenor}_Halfway_decay')),
            'dig_decay': _opt_finite(dgrow.get(f'{tenor}_Halfway_decay')),
            'erko_roll': _opt_finite(erow.get(f'{tenor}_Monthly roll down')),
            'rko_roll': _opt_finite(rrow.get(f'{tenor}_Monthly roll down')),
            'p1m': _opt_finite(vrow.get('1m_%tile')) if _opt_finite(vrow.get('1m_%tile')) is not None else _opt_finite(dntrow.get('1m_Fly/vol %tile')),
            'p3m': _opt_finite(vrow.get('3m_%tile')),
            'p6m': _opt_finite(vrow.get('6m_%tile')),
            'p12m': _opt_finite(vrow.get('12m_%tile')),
            'dnt_1m_otms': _opt_finite(dntrow.get('1m_OTMS')),
            'dnt_3m_otms': _opt_finite(dntrow.get('3m_OTMS')),
            'dnt_12m_otms': _opt_finite(dntrow.get('12m_OTMS')),
            'dnt_3m_lo': _opt_finite(dntrow.get('3m_Lower Bar')),
            'dnt_3m_hi': _opt_finite(dntrow.get('3m_Upper Bar')),
            'dnt_1m_lo': _opt_finite(dntrow.get('1m_Lower Bar')),
            'dnt_1m_hi': _opt_finite(dntrow.get('1m_Upper Bar')),
            'dnt_12m_lo': _opt_finite(dntrow.get('12m_Lower Bar')),
            'dnt_12m_hi': _opt_finite(dntrow.get('12m_Upper Bar')),
            'dnt_3m_tile': _opt_finite(dntrow.get('3m_Fly/vol %tile')),
            'dnt_1m_surv': _opt_finite(dntrow.get('1m_Hist_Surv_%')),
            'dnt_3m_surv': _opt_finite(dntrow.get('3m_Hist_Surv_%')),
            'dnt_12m_surv': _opt_finite(dntrow.get('12m_Hist_Surv_%')),
            'dnt_3m_edge': _opt_finite(dntrow.get('3m_DNT_Edge_%')),
        })

    # --- 1. Executive KPI Summary Cards (5 Cards) ---
    valid_pct = [r for r in rows_m if r['pctile'] is not None]
    cheapest = min(valid_pct, key=lambda r: r['pctile']) if valid_pct else None
    richest = max(valid_pct, key=lambda r: r['pctile']) if valid_pct else None

    valid_disc = [r for r in rows_m if (r['rko_disc'] is not None or r['erko_disc'] is not None)]
    steepest = max(
        valid_disc,
        key=lambda r: r['rko_disc'] if r['rko_disc'] is not None else (r['erko_disc'] or -999.0),
    ) if valid_disc else None

    dnt_t_key = '12m' if tenor == '12m' else '3m'
    valid_dnt = [r for r in rows_m if r[f'dnt_{dnt_t_key}_otms'] is not None]
    widest_dnt = max(valid_dnt, key=lambda r: r[f'dnt_{dnt_t_key}_otms']) if valid_dnt else None

    valid_dig = [r for r in rows_m if r['dig_mult'] is not None]
    best_dig = max(valid_dig, key=lambda r: r['dig_mult']) if valid_dig else None

    def _fmt_bar(v):
        if v is None:
            return 'N/A'
        return f'{v:.2f}' if abs(v) >= 20 else f'{v:.4f}'

    kpi_cards = []
    if cheapest:
        chg_s = f"{cheapest['pctile_chg']:+.1f}pt 1M" if cheapest['pctile_chg'] is not None else 'N/A'
        cost_s = f" · Van {cheapest['van_pct']:.2f}%" if cheapest['van_pct'] is not None else ''
        kpi_cards.append((
            f'CHEAPEST VOL ({tenor_label})',
            f"{cheapest['ccy']} · {cheapest['pctile']:.0f}%tile",
            f'{chg_s}{cost_s}',
            'text-success',
        ))
    else:
        kpi_cards.append((f'CHEAPEST VOL ({tenor_label})', 'N/A', 'Unavailable', 'text-muted'))

    if richest:
        chg_s = f"{richest['pctile_chg']:+.1f}pt 1M" if richest['pctile_chg'] is not None else 'N/A'
        cost_s = f" · Van {richest['van_pct']:.2f}%" if richest['van_pct'] is not None else ''
        kpi_cards.append((
            f'RICHEST VOL ({tenor_label})',
            f"{richest['ccy']} · {richest['pctile']:.0f}%tile",
            f'{chg_s}{cost_s}',
            'text-danger',
        ))
    else:
        kpi_cards.append((f'RICHEST VOL ({tenor_label})', 'N/A', 'Unavailable', 'text-muted'))

    if steepest:
        disc_v = steepest['rko_disc'] if steepest['rko_disc'] is not None else steepest['erko_disc']
        lbl_t = 'RKO' if steepest['rko_disc'] is not None else 'ERKO'
        sub_s = (
            f"{lbl_t} {steepest['rko_pct'] if lbl_t == 'RKO' else steepest['erko_pct']:.2f}% vs Van {steepest['van_pct']:.2f}%"
            if steepest['van_pct'] is not None and (steepest['rko_pct'] is not None or steepest['erko_pct'] is not None)
            else f'{lbl_t} discount vs Vanilla'
        )
        kpi_cards.append((
            f'STEEPEST BARRIER DISCOUNT ({tenor_label})',
            f"{steepest['ccy']} · -{disc_v:.1f}%",
            sub_s,
            'text-info',
        ))
    else:
        kpi_cards.append((f'STEEPEST BARRIER DISCOUNT ({tenor_label})', 'N/A', 'Unavailable', 'text-muted'))

    if widest_dnt:
        otms_v = widest_dnt[f'dnt_{dnt_t_key}_otms']
        lo_v = widest_dnt[f'dnt_{dnt_t_key}_lo']
        hi_v = widest_dnt[f'dnt_{dnt_t_key}_hi']
        kpi_cards.append((
            f'WIDEST DNT RANGE ({dnt_t_key.upper()} · 10% COST)',
            f"{widest_dnt['ccy']} · ±{otms_v:.2f}%",
            f'Range {_fmt_bar(lo_v)} – {_fmt_bar(hi_v)}',
            'text-warning',
        ))
    else:
        kpi_cards.append(('WIDEST DNT RANGE (10% COST)', 'N/A', 'Unavailable', 'text-muted'))

    if best_dig:
        kpi_cards.append((
            f'BEST DIGITAL MULTIPLE ({tenor_label})',
            f"{best_dig['ccy']} · {best_dig['dig_mult']:.2f}x",
            f"Digital cost {best_dig['dig_price']:.1f}% ({side_label})",
            'text-primary',
        ))
    else:
        kpi_cards.append((f'BEST DIGITAL MULTIPLE ({tenor_label})', 'N/A', 'Unavailable', 'text-muted'))

    kpi_row = dbc.Row(
        [
            dbc.Col(
                dbc.Card(
                    dbc.CardBody([
                        html.Small(title, className='text-muted d-block', style={'fontSize': '0.72rem'}),
                        html.H5(val, className=f'{cls} fw-bold mb-0 mt-1'),
                        html.Small(sub, className='text-muted', style={'fontSize': '0.75rem'}),
                    ], className='py-2 px-3'),
                    className='h-100 border-secondary',
                ),
                md=True,
                sm=6,
                xs=12,
                className='mb-2',
            )
            for title, val, sub, cls in kpi_cards
        ],
        className='g-2 mb-3',
    )

    def _fmt_pct(v, fmt='.2f', suffix='%'):
        return f'{v:{fmt}}{suffix}' if v is not None else 'N/A'

    # --- 2. Chart 1: VRP vs. 1Y IV %tile Decision Map (fallback to 1M Momentum Quadrant) ---
    vs_rows = store_data.get('vol_screener') or []
    fig_quad = go.Figure()
    vs_usable = [
        r for r in vs_rows
        if _opt_finite(r.get('iv_pctile_1y')) is not None and _opt_finite(r.get('vrp_pts')) is not None
    ]
    if vs_usable:
        beats = [_opt_finite(r.get('be_beat_rate_pct')) or 50.0 for r in vs_usable]
        sizes = [
            round(13.0 + (18.0 if (_opt_finite(r.get('days_to_event')) or 99.0) <= 10.0 else 4.0) + min(12.0, abs(_opt_finite(r.get('vrp_pts')) or 0.0) * 3.0), 1)
            for r in vs_usable
        ]
        hovers = [
            f"<b>{r.get('pair')}</b> ({r.get('tenor', tenor_label)})<br>"
            f"Signal: <b>{r.get('signal_label', 'N/A')}</b> → {r.get('suggested_structure', 'N/A')}<br>"
            f"IV: {_fmt_pct(_opt_finite(r.get('iv_pct')))} | HV21: {_fmt_pct(_opt_finite(r.get('hv21_pct')))} | VRP: {_opt_finite(r.get('vrp_pts')):+.2f}v<br>"
            f"1Y IV %tile: {_opt_finite(r.get('iv_pctile_1y')):.0f}% | BE Beat Rate: {_fmt_pct(_opt_finite(r.get('be_beat_rate_pct')), '.0f')}<br>"
            f"Next Event: {r.get('next_event') or 'None'} ({int(r['days_to_event']) if _opt_finite(r.get('days_to_event')) is not None else '—'}d)"
            for r in vs_usable
        ]
        fig_quad.add_hrect(y0=0, y1=10, fillcolor='rgba(255, 23, 68, 0.06)', line_width=0)
        fig_quad.add_hrect(y0=-10, y1=0, fillcolor='rgba(0, 200, 83, 0.06)', line_width=0)
        fig_quad.add_vline(x=50, line_dash='dot', line_color='#475569')
        fig_quad.add_hline(y=0, line_dash='dot', line_color='#64748b')
        fig_quad.add_annotation(x=14, y=0.0, text='Low-Vol Carry Sell', showarrow=False, yshift=28, font=dict(size=9, color='#fbbf24'))
        fig_quad.add_annotation(x=84, y=0.0, text='Tactical Short Vol', showarrow=False, yshift=28, font=dict(size=9, color='#f87171'))
        fig_quad.add_annotation(x=14, y=0.0, text='Buy Gamma', showarrow=False, yshift=-28, font=dict(size=9, color='#4ade80'))
        fig_quad.add_annotation(x=84, y=0.0, text='Event / Crisis Vol', showarrow=False, yshift=-28, font=dict(size=9, color='#60a5fa'))
        ys = [round(float(r['vrp_pts']), 2) for r in vs_usable]
        y_lim = max(3.5, max(abs(v) for v in ys) * 1.25)
        fig_quad.add_trace(go.Scatter(
            x=[round(float(r['iv_pctile_1y']), 1) for r in vs_usable],
            y=ys,
            mode='markers+text',
            text=[str(r.get('pair')) for r in vs_usable],
            textposition='top center',
            textfont=dict(size=10, color='#e2e8f0'),
            marker=dict(
                size=sizes,
                color=beats,
                colorscale='RdYlGn',
                cmin=20,
                cmax=80,
                line=dict(width=1.2, color='#0f172a'),
                colorbar=dict(title='BE Beat %', thickness=10, len=0.75),
            ),
            customdata=hovers,
            hovertemplate='%{customdata}<extra></extra>',
            name='Pairs',
        ))
        fig_quad.update_layout(
            title=f'VRP vs. 1Y IV Percentile Decision Map ({tenor_label} · size = VRP / event)',
            xaxis=dict(title='1Y IV Percentile (0–100)', range=[-4, 104]),
            yaxis=dict(title='VRP = IV − HV21 (vol pts)', range=[-y_lim, y_lim]),
            height=380,
            showlegend=False,
        )
    else:
        q_rows = [r for r in rows_m if r['pctile'] is not None and r['pctile_chg'] is not None]
        if q_rows:
            van_pcts = [r['van_pct'] if r['van_pct'] is not None else 0.5 for r in q_rows]
            max_vp = max(van_pcts) if van_pcts else 1.0
            sizes = [round(12.0 + 22.0 * (vp / max_vp if max_vp > 0 else 0.5), 2) for vp in van_pcts]
            hovers = [
                f"<b>{r['ccy']}</b> ({tenor_label} · {r['dir_label']})<br>"
                f"Vol %tile: {r['pctile']:.1f} ({r['pctile_chg']:+.1f} 1M)<br>"
                f"Strike ({r['strike_delta']}): {_fmt_bar(r['strike'])}<br>"
                f"Vanilla: {_fmt_pct(r['van_pct'])} | ERKO: {_fmt_pct(r['erko_pct'])} | RKO: {_fmt_pct(r['rko_pct'])}<br>"
                f"Digital: {(_fmt_pct(r['dig_price'], '.1f') + ' (' + _fmt_pct(r['dig_mult'], '.2f', 'x') + ')') if r['dig_price'] is not None and r['dig_mult'] is not None else 'N/A'}<br>"
                f"Halfway Decay: {_fmt_pct(r['van_decay'], '.1f')}"
                for r in q_rows
            ]
            fig_quad.add_vrect(x0=0, x1=25, fillcolor='rgba(0, 200, 83, 0.08)', line_width=0, annotation_text='Cheap Vol', annotation_position='top left')
            fig_quad.add_vrect(x0=75, x1=100, fillcolor='rgba(255, 23, 68, 0.08)', line_width=0, annotation_text='Rich Vol', annotation_position='top right')
            fig_quad.add_vline(x=50, line_dash='dot', line_color='#475569')
            fig_quad.add_hline(y=0, line_dash='dot', line_color='#475569')
            fig_quad.add_trace(go.Scatter(
                x=[round(r['pctile'], 2) for r in q_rows],
                y=[round(r['pctile_chg'], 2) for r in q_rows],
                mode='markers+text',
                text=[r['ccy'] for r in q_rows],
                textposition='top center',
                textfont=dict(size=10, color='#e2e8f0'),
                marker=dict(
                    size=sizes,
                    color=[round(r['pctile'], 2) for r in q_rows],
                    colorscale='RdYlGn_r',
                    cmin=0,
                    cmax=100,
                    line=dict(width=1.2, color='#0f172a'),
                    colorbar=dict(title='%tile', thickness=10, len=0.75),
                ),
                customdata=hovers,
                hovertemplate='%{customdata}<extra></extra>',
                name='Pairs',
            ))
            fig_quad.update_layout(
                title=f'Vol Richness vs. 1M Momentum Quadrant ({tenor_label} · {side_label})',
                xaxis=dict(title=f'{tenor_label} Vol Percentile (0–100)', range=[-3, 103]),
                yaxis=dict(title='1M Percentile Shift (pts)'),
                height=380,
                showlegend=False,
            )
        else:
            fig_quad.add_annotation(text='Vol percentile data unavailable.', xref='paper', yref='paper', x=0.5, y=0.5, showarrow=False)
            fig_quad.update_layout(title='VRP vs. IV Percentile Decision Map', height=380)
    fig_quad = apply_plotly_theme(fig_quad)

    # --- 3. Chart 2: Cross-Structure Cost (% Notional) & RKO Barrier Discount ---
    cost_rows = [r for r in rows_m if r['van_pct'] is not None]
    cost_rows.sort(key=lambda r: r['van_pct'], reverse=True)
    fig_cost = go.Figure()
    if cost_rows:
        c_syms = [r['ccy'] for r in cost_rows]
        fig_cost.add_trace(go.Bar(
            x=c_syms,
            y=[round(r['van_pct'], 4) for r in cost_rows],
            name='Vanilla (% Notional)',
            marker_color='#4361ee',
            hovertemplate='%{x}<br>Vanilla: %{y:.2f}% notional<extra></extra>',
        ))
        fig_cost.add_trace(go.Bar(
            x=c_syms,
            y=[round(r['erko_pct'], 4) if r['erko_pct'] is not None else 0.0 for r in cost_rows],
            name='ERKO (% Notional)',
            marker_color='#00d4ff',
            hovertemplate='%{x}<br>ERKO: %{y:.2f}% notional<extra></extra>',
        ))
        fig_cost.add_trace(go.Bar(
            x=c_syms,
            y=[round(r['rko_pct'], 4) if r['rko_pct'] is not None else 0.0 for r in cost_rows],
            name='RKO (% Notional)',
            marker_color='#00f5d4',
            hovertemplate='%{x}<br>RKO: %{y:.2f}% notional<extra></extra>',
        ))
        disc_hovers = [
            f"<b>{r['ccy']}</b> ({tenor_label} {side_label})<br>"
            f"RKO Discount vs Vanilla: {_fmt_pct(r['rko_disc'], '.1f')}<br>"
            f"ERKO Discount vs Vanilla: {_fmt_pct(r['erko_disc'], '.1f')}<br>"
            f"Digital Payout Multiple: {(_fmt_pct(r['dig_mult'], '.2f', 'x') + ' (' + _fmt_pct(r['dig_price'], '.1f') + ')') if r['dig_mult'] is not None and r['dig_price'] is not None else 'N/A'}<br>"
            f"Barrier: {_fmt_bar(r['barrier'])}"
            for r in cost_rows
        ]
        fig_cost.add_trace(go.Scatter(
            x=c_syms,
            y=[round(r['rko_disc'], 2) if r['rko_disc'] is not None else None for r in cost_rows],
            mode='lines+markers',
            name='RKO Discount vs Vanilla (%)',
            yaxis='y2',
            line=dict(color='#ffbe0b', width=2, dash='dot'),
            marker=dict(size=7, color='#ffbe0b'),
            customdata=disc_hovers,
            hovertemplate='%{customdata}<extra></extra>',
        ))
        fig_cost.update_layout(
            title=f'Cross-Structure Premium (% Notional) & RKO Barrier Discount ({tenor_label} · {side_label})',
            barmode='group',
            yaxis=dict(title='Option Cost (% Notional)'),
            yaxis2=dict(title='RKO Discount (%)', overlaying='y', side='right', showgrid=False, range=[0, 105]),
            height=410,
            margin=dict(t=55, b=75),
            legend=dict(orientation='h', yanchor='top', y=-0.18, xanchor='center', x=0.5),
        )
    else:
        fig_cost.add_annotation(text='Cross-structure pricing data unavailable.', xref='paper', yref='paper', x=0.5, y=0.5, showarrow=False)
        fig_cost.update_layout(title='Cross-Structure Cost & Barrier Discount', height=380)
    fig_cost = apply_plotly_theme(fig_cost)
    fig_cost.update_layout(
        margin=dict(l=55, r=55, t=55, b=85),
        title=dict(font=dict(size=13), x=0.01, xanchor='left'),
    )

    # --- 4. Chart 3: Cross-Tenor Vol Richness Heatmap (1M, 3M, 6M, 12M) ---
    fig_heat = go.Figure()
    hm_tenors = ['1M', '3M', '6M', '12M']
    hm_z = []
    hm_text = []
    hm_pairs = []
    for r in rows_m:
        vals = [r['p1m'], r['p3m'], r['p6m'], r['p12m']]
        if any(v is not None for v in vals):
            hm_pairs.append(r['ccy'])
            hm_z.append([round(v, 1) if v is not None else None for v in vals])
            hm_text.append([f'{v:.0f}' if v is not None else 'N/A' for v in vals])
    if hm_pairs:
        fig_heat.add_trace(go.Heatmap(
            z=hm_z,
            x=hm_tenors,
            y=hm_pairs,
            colorscale='RdYlGn_r',
            zmin=0,
            zmax=100,
            text=hm_text,
            texttemplate='%{text}',
            textfont=dict(size=10),
            colorbar=dict(title='%tile', thickness=12),
            hovertemplate='%{y} · %{x}<br>Vol Percentile: %{z:.1f}<extra></extra>',
        ))
        fig_heat.update_layout(
            title='Cross-Tenor Vol Richness Heatmap (Green = Cheap, Red = Rich)',
            xaxis_title='Tenor',
            yaxis=dict(autorange='reversed'),
            height=390,
        )
    else:
        fig_heat.add_annotation(text='Cross-tenor percentile heatmap unavailable.', xref='paper', yref='paper', x=0.5, y=0.5, showarrow=False)
        fig_heat.update_layout(title='Cross-Tenor Vol Richness Heatmap', height=390)
    fig_heat = apply_plotly_theme(fig_heat)

    # --- 5. Chart 4: Signed Carry & Roll-Down Comparison (Negative = Positive Carry!) ---
    carry_rows = [r for r in rows_m if any(r[k] is not None for k in ('van_decay', 'dig_decay', 'erko_roll', 'rko_roll'))]
    fig_carry = go.Figure()
    if carry_rows:
        cy_syms = [r['ccy'] for r in carry_rows]
        fig_carry.add_hline(y=0, line_dash='solid', line_color='#64748b', line_width=1.2)
        fig_carry.add_trace(go.Bar(
            x=cy_syms,
            y=[round(r['van_decay'], 2) if r['van_decay'] is not None else 0.0 for r in carry_rows],
            name='Vanilla Halfway Decay (%)',
            marker_color='#ff6b6b',
            hovertemplate='%{x}<br>Vanilla Decay: %{y:+.1f}%<extra></extra>',
        ))
        if any(r['dig_decay'] is not None for r in carry_rows):
            fig_carry.add_trace(go.Bar(
                x=cy_syms,
                y=[round(r['dig_decay'], 2) if r['dig_decay'] is not None else 0.0 for r in carry_rows],
                name='Digital Halfway Decay (%)',
                marker_color='#ffbe0b',
                hovertemplate='%{x}<br>Digital Decay: %{y:+.1f}%<extra></extra>',
            ))
        erko_vals = [round(r['erko_roll'], 2) if r['erko_roll'] is not None else 0.0 for r in carry_rows]
        rko_vals = [round(r['rko_roll'], 2) if r['rko_roll'] is not None else 0.0 for r in carry_rows]
        fig_carry.add_trace(go.Bar(
            x=cy_syms,
            y=erko_vals,
            name='ERKO 1M Roll-Down (%)',
            marker_color=['#00e676' if v < 0 else '#00d4ff' for v in erko_vals],
            hovertemplate='%{x}<br>ERKO 1M Roll-Down: %{y:+.1f}% (neg = positive carry)<extra></extra>',
        ))
        fig_carry.add_trace(go.Bar(
            x=cy_syms,
            y=rko_vals,
            name='RKO 1M Roll-Down (%)',
            marker_color=['#4ade80' if v < 0 else '#00f5d4' for v in rko_vals],
            hovertemplate='%{x}<br>RKO 1M Roll-Down: %{y:+.1f}% (neg = positive carry)<extra></extra>',
        ))
        fig_carry.update_layout(
            title=f'Signed Carry & Roll-Down ({tenor_label} · {side_label} · Neg = +Carry)',
            barmode='group',
            yaxis_title='Decay / 1M Roll-Down (% of Prem)',
            height=410,
            margin=dict(t=55, b=75),
            legend=dict(orientation='h', yanchor='top', y=-0.18, xanchor='center', x=0.5),
        )
    else:
        fig_carry.add_annotation(text='Carry & roll-down data unavailable.', xref='paper', yref='paper', x=0.5, y=0.5, showarrow=False)
        fig_carry.update_layout(title='Signed Carry & Roll-Down Profile', height=390)
    fig_carry = apply_plotly_theme(fig_carry)
    fig_carry.update_layout(
        margin=dict(l=55, r=55, t=55, b=85),
        title=dict(font=dict(size=13), x=0.01, xanchor='left'),
    )

    # --- 6. Chart 5: Smile-Adjusted DNT 10%-Cost Corridors vs. True 3M Fly/Vol %tile ---
    dnt_rows = [r for r in rows_m if any(r[k] is not None for k in ('dnt_1m_otms', 'dnt_3m_otms', 'dnt_12m_otms'))]
    dnt_rows.sort(key=lambda r: r['dnt_3m_otms'] if r['dnt_3m_otms'] is not None else 0.0, reverse=True)
    fig_dnt = go.Figure()
    if dnt_rows:
        d_syms = [r['ccy'] for r in dnt_rows]
        for t_key, lbl, clr in (('1m', '1M ±OTMS%', '#4361ee'), ('3m', '3M ±OTMS%', '#00d4ff'), ('12m', '12M ±OTMS%', '#00f5d4')):
            d_hovers = [
                f"<b>{r['ccy']}</b> ({lbl})<br>"
                f"Smile-Adj Range: ±{r[f'dnt_{t_key}_otms']:.2f}%<br>"
                f"Barriers: {_fmt_bar(r[f'dnt_{t_key}_lo'])} – {_fmt_bar(r[f'dnt_{t_key}_hi'])}"
                + (f"<br>OHLC Hist Surv: {r[f'dnt_{t_key}_surv']:.1f}%" if r.get(f'dnt_{t_key}_surv') is not None else '')
                + (f" | DNT Edge: {r['dnt_3m_edge']:+.1f}%" if (t_key == '3m' and r.get('dnt_3m_edge') is not None) else '')
                if r[f'dnt_{t_key}_otms'] is not None
                else f"<b>{r['ccy']}</b>: N/A"
                for r in dnt_rows
            ]
            fig_dnt.add_trace(go.Bar(
                x=d_syms,
                y=[round(r[f'dnt_{t_key}_otms'], 2) if r[f'dnt_{t_key}_otms'] is not None else 0.0 for r in dnt_rows],
                name=lbl,
                marker_color=clr,
                customdata=d_hovers,
                hovertemplate='%{customdata}<extra></extra>',
            ))
        fig_dnt.add_trace(go.Scatter(
            x=d_syms,
            y=[round(r['dnt_3m_tile'], 1) if r['dnt_3m_tile'] is not None else None for r in dnt_rows],
            mode='lines+markers',
            name='3M 25BF/ATM Fly %tile',
            yaxis='y2',
            line=dict(color='#ffbe0b', width=2, dash='dash'),
            marker=dict(size=7, color='#ffbe0b'),
            hovertemplate='%{x}<br>3M 25BF/ATM %tile: %{y:.1f}<extra></extra>',
        ))
        fig_dnt.update_layout(
            title='Smile-Adjusted DNT 10%-Cost Corridors (1M / 3M / 12M ±OTMS%) vs. 3M 25BF/ATM %tile',
            barmode='group',
            yaxis=dict(title='Symmetric Barrier Distance (±OTMS %)'),
            yaxis2=dict(title='3M 25BF/ATM %tile', overlaying='y', side='right', showgrid=False, range=[0, 105]),
            height=410,
            margin=dict(t=55, b=75),
            legend=dict(orientation='h', yanchor='top', y=-0.18, xanchor='center', x=0.5),
        )
    else:
        fig_dnt.add_annotation(text='DNT range corridor data unavailable.', xref='paper', yref='paper', x=0.5, y=0.5, showarrow=False)
        fig_dnt.update_layout(title='DNT 10%-Cost Symmetric Range Corridors', height=360)
    fig_dnt = apply_plotly_theme(fig_dnt)
    fig_dnt.update_layout(
        margin=dict(l=55, r=55, t=55, b=85),
        title=dict(font=dict(size=13), x=0.01, xanchor='left'),
    )

    return html.Div([
        kpi_row,
        dbc.Row([
            dbc.Col(dcc.Graph(id='fxv-opt-quadrant-graph', figure=fig_quad), lg=6, xs=12, className='mb-3'),
            dbc.Col(dcc.Graph(id='fxv-opt-cost-compare-graph', figure=fig_cost), lg=6, xs=12, className='mb-3'),
        ], className='g-3'),
        dbc.Row([
            dbc.Col(dcc.Graph(id='fxv-opt-heatmap-graph', figure=fig_heat), lg=6, xs=12, className='mb-3'),
            dbc.Col(dcc.Graph(id='fxv-opt-carry-graph', figure=fig_carry), lg=6, xs=12, className='mb-3'),
        ], className='g-3'),
        dbc.Row([
            dbc.Col(dcc.Graph(id='fxv-opt-dnt-graph', figure=fig_dnt), xs=12, className='mb-3'),
        ], className='g-3'),
    ])


@app.callback(
    Output('fxv-opt-viz-container', 'children'),
    Input('fxv-opt-viz-tenor', 'value'),
    Input('fxv-opt-viz-side', 'value'),
    State('fxv-options-store', 'data'),
    prevent_initial_call=True,
)
def update_options_scanner_visuals(tenor, side, store_data):
    """Instantly re-render scanner charts & KPIs on Tenor / Direction toggle from dcc.Store."""
    if not store_data:
        return dash.no_update
    return _build_options_visual_dashboard(store_data, tenor=tenor or '3m', side=side or 'CALL')


def _build_idea_board_grid_view(idea_records, playbook_filter='ALL', side_filter='ALL'):
    """Render filtered AG Grid of ranked cross-pair trade ideas."""
    from src.dash_app.components.ag_grid import create_ag_grid
    rows = list(idea_records or [])
    pb = str(playbook_filter or 'ALL').upper()
    sd = str(side_filter or 'ALL').upper()
    if pb != 'ALL':
        rows = [r for r in rows if str(r.get('playbook') or '').upper() == pb]
    if sd != 'ALL':
        rows = [r for r in rows if str(r.get('trade_side') or '').upper() == sd]
    if not rows:
        return dbc.Alert('No trade ideas match the active Playbook / Side filters.', color='secondary', className='py-2 small mb-2')

    disp_rows = []
    for r in rows:
        rd = r.get('roll_down_pct')
        disp_rows.append({
            'idea_id': r.get('idea_id'),
            'Score': r.get('score'),
            'Playbook': r.get('playbook_label'),
            'Side': r.get('trade_side'),
            'Pair': f"{r.get('pair')}{' × ' + r['pair2'] if r.get('pair2') else ''}",
            'Direction': r.get('direction_label'),
            'Structure': r.get('structure'),
            'Tenor': r.get('tenor'),
            'Strike / KO': r.get('strike_spec'),
            'Bid / Ask': r.get('bid_ask_str'),
            'Net Edge (%)': r.get('net_edge_pct'),
            '1M Roll (%)': rd if rd is not None else None,
            'Catalyst': f"⚠ {r.get('catalyst_tag')}" if r.get('catalyst_warning') else r.get('catalyst_tag'),
            'Rationale': r.get('rationale'),
        })
    df_disp = pd.DataFrame(disp_rows)
    return create_ag_grid(
        df_disp,
        id='fxv-idea-board-ag-grid',
        title=f'Top Cross-Pair Trade Ideas ({len(df_disp)} shown · Click a row to Drill Down / Track / Backtest)',
        height=340,
        page_size=12,
        floating_filter=True,
        csv_filename='fx_options_trade_ideas.csv',
        pnl_cols=('Net Edge (%)', '1M Roll (%)'),
        row_selection='single',
    )


def _cached_options_scan_impl(pairs_tuple, strike_mode='delta_25', idea_tenor='3M', regime_filter='all'):
    from src.pricing.options_scanner import get_options_scanner
    from src.analytics.engines.fx_options_idea_engine import build_fx_options_idea_board
    pairs_list = list(pairs_tuple)
    scanner = get_options_scanner()
    matrices = scanner.calculate_scanner_metrics(pairs_list, strike_mode=strike_mode, rko_mode='vv_fast')
    idea_pack = {}
    try:
        idea_pack = build_fx_options_idea_board(
            pairs_list,
            tenor=idea_tenor,
            strike_mode=strike_mode,
            lookback_years=3,
            regime_filter=regime_filter,
            scanner_matrices=matrices,
        )
    except Exception:
        idea_pack = {}
    return matrices, idea_pack


_OPTIONS_SCAN_CACHE: dict = {}
_OPTIONS_SCAN_TTL_SEC = 180.0


def _cached_options_scan(pairs_tuple, strike_mode='delta_25', idea_tenor='3M', regime_filter='all'):
    """Thread-safe TTL cache (avoids Flask app-context errors inside ThreadPoolExecutor workers)."""
    import time as _t
    key = (tuple(pairs_tuple), str(strike_mode), str(idea_tenor), str(regime_filter))
    now = _t.monotonic()
    hit = _OPTIONS_SCAN_CACHE.get(key)
    if hit is not None and (now - hit[0]) < _OPTIONS_SCAN_TTL_SEC:
        return hit[1]
    res = _cached_options_scan_impl(pairs_tuple, strike_mode, idea_tenor, regime_filter)
    _OPTIONS_SCAN_CACHE[key] = (now, res)
    return res


@app.callback(
    Output('fxv-options-results', 'children'),
    Input('fxv-options-btn', 'n_clicks'),
    [
        State('fxv-pairs', 'value'),
        State('fxv-opt-strike-mode', 'value'),
        State('fxv-opt-idea-tenor', 'value'),
        State('fxv-opt-regime', 'value'),
    ],
)
def compute_options_scanners(n_clicks, pairs, strike_mode='delta_25', idea_tenor='3M', regime_filter='all'):
    if not n_clicks:
        return dash.no_update
    (_, _, HAS_VOL_LOCAL, _) = get_initial_data()
    if not HAS_VOL_LOCAL or not pairs:
        return dash.no_update
    s_mode = str(strike_mode or 'delta_25').strip().lower()
    i_tenor = str(idea_tenor or '3M').strip().upper()
    r_filt = str(regime_filter or 'all').strip().lower()
    try:
        from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError
        executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="fx-options-scan")
        future = executor.submit(_cached_options_scan, tuple(pairs), s_mode, i_tenor, r_filt)
        try:
            matrices, idea_pack = future.result(timeout=35.0)
        except FutureTimeoutError:
            future.cancel()
            return dbc.Alert(
                "Options scanning timed out after 35s waiting for governed market data.",
                color="warning",
            )
        finally:
            executor.shutdown(wait=False, cancel_futures=True)
    except Exception as e:
        return dbc.Alert(f'Options scanning is blocked by unavailable or incomplete unified DAO inputs: {e}', color='warning')
    if not matrices:
        return dbc.Alert('Not enough data to calculate options pricing metrics.', color='warning')

    def build_table(df):
        if df is None or df.empty:
            return dbc.Alert('No rows available for this option side with the selected pairs.', color='secondary')
        df_disp = df.copy()
        for col in df_disp.columns:
            if col not in ('CCY', 'Currency', 'Strike_Mode') and 'Dir' not in col and 'Delta' not in col:
                if any(k in col for k in ('Price', 'decay', 'roll down', '%tile', 'OTMS', 'Surv', 'Edge')):
                    df_disp[col] = pd.to_numeric(df_disp[col], errors='coerce').round(2)
                else:
                    try:
                        df_disp[col] = pd.to_numeric(df_disp[col], errors='coerce').round(4)
                    except (TypeError, ValueError):
                        pass
        df_disp = df_disp.replace([np.inf, -np.inf], np.nan)
        cols = []
        for i in df_disp.columns:
            if pd.api.types.is_numeric_dtype(df_disp[i]):
                cols.append({'name': i, 'id': i, 'type': 'numeric', 'format': {'specifier': '.4f' if 'Price' not in i and '%tile' not in i else '.2f'}})
            else:
                cols.append({'name': i, 'id': i})
        safe_records = []
        for rec in df_disp.to_dict('records'):
            clean = {}
            for k, v in rec.items():
                if isinstance(v, (float, np.floating)):
                    clean[k] = float(v) if math.isfinite(float(v)) else 'N/A'
                elif pd.isna(v):
                    clean[k] = 'N/A'
                else:
                    clean[k] = v
            safe_records.append(clean)
        style_rules = _build_options_table_style_rules(list(df_disp.columns))
        return PerspectiveDataTable(
            data=safe_records,
            columns=cols,
            style_table={'overflowX': 'auto'},
            style_header={'backgroundColor': '#222', 'color': 'white', 'fontWeight': 'bold'},
            style_cell={'backgroundColor': '#111', 'color': 'white'},
            style_data_conditional=style_rules,
        )

    store_payload = _serialize_scanner_matrices(matrices)
    vol_scr_df = (idea_pack or {}).get('vol_screener_df')
    ideas_df = (idea_pack or {}).get('ideas_df')
    store_payload['vol_screener'] = _opt_df_to_safe_records(vol_scr_df) if isinstance(vol_scr_df, pd.DataFrame) else []
    idea_records = _opt_df_to_safe_records(ideas_df) if isinstance(ideas_df, pd.DataFrame) else []

    panels = [
        dcc.Store(id='fxv-options-store', data=store_payload, storage_type='session'),
        dcc.Store(id='fxv-idea-board-store', data=idea_records, storage_type='session'),
    ]

    if matrices.get('is_stale'):
        stale_msg = matrices.get('stale_message') or 'Options scanner data is stale; refresh market vol & curve snapshots.'
        panels.append(dbc.Alert(f'Data Freshness Warning: {stale_msg}', color='warning', className='mb-3 py-2 small'))

    # --- Layer 1: Unified Cross-Pair Trade-Idea Action Board ---
    from src.dash_app.components.idea_handoff_bar import build_idea_handoff_bar
    default_idea_tk = idea_records[0].get('ticket') if (idea_records and isinstance(idea_records[0].get('ticket'), dict)) else None
    idea_elapsed = (idea_pack or {}).get('elapsed_s')
    n_long = sum(1 for r in idea_records if r.get('trade_side') == 'LONG')
    n_short = sum(1 for r in idea_records if r.get('trade_side') == 'SHORT')
    n_rv = sum(1 for r in idea_records if r.get('trade_side') == 'RV')

    idea_filter_bar = dbc.Card(
        dbc.CardBody([
            dbc.Row([
                dbc.Col([
                    html.Span('Layer 1 — Top Cross-Pair Trade Ideas', className='fw-bold text-warning me-2'),
                    dbc.Badge(f'{len(idea_records)} Ideas', color='primary', className='me-1'),
                    dbc.Badge(f'{n_long} Long', color='success', className='me-1'),
                    dbc.Badge(f'{n_short} Short', color='danger', className='me-1'),
                    dbc.Badge(f'{n_rv} RV', color='info', className='me-1'),
                    html.Small(f' · {i_tenor} · {s_mode} · {r_filt}' + (f' · {idea_elapsed:.1f}s' if idea_elapsed else ''), className='text-muted'),
                ], lg=5, xs=12, className='d-flex align-items-center flex-wrap'),
                dbc.Col([
                    dbc.RadioItems(
                        id='fxv-idea-playbook-filter',
                        options=[
                            {'label': 'All', 'value': 'ALL'},
                            {'label': 'Vol/VRP', 'value': 'VOL_VRP'},
                            {'label': 'Skew/Fly', 'value': 'SKEW_WINGS'},
                            {'label': 'Exotics', 'value': 'EXOTICS_VALUE'},
                            {'label': 'Pair/Corr RV', 'value': 'PAIR_CORR_RV'},
                            {'label': 'Events', 'value': 'EVENT_CATALYST'},
                        ],
                        value='ALL',
                        inline=True,
                        className='small d-inline-flex flex-wrap gap-2',
                    ),
                ], lg=5, xs=8, className='d-flex align-items-center'),
                dbc.Col([
                    dcc.Dropdown(
                        id='fxv-idea-side-filter',
                        options=[
                            {'label': 'All Sides', 'value': 'ALL'},
                            {'label': 'Long', 'value': 'LONG'},
                            {'label': 'Short', 'value': 'SHORT'},
                            {'label': 'RV', 'value': 'RV'},
                        ],
                        value='ALL',
                        clearable=False,
                        className='text-light small',
                    ),
                ], lg=2, xs=4),
            ], className='g-2 align-items-center'),
        ], className='py-2 px-3'),
        className='bg-dark border-warning mb-2',
    )
    idea_action_btns = dbc.Row([
        dbc.Col(
            build_idea_handoff_bar(
                'fxidea',
                initial_ticket=default_idea_tk,
                backtest_btn_label='⚡ Vol Backtest',
                track_btn_label='📌 Track Idea',
            ),
            lg=8, xs=12,
        ),
        dbc.Col(
            html.Div([
                dbc.Button('🔍 Drill Into Exotics Grid', id='fxv-idea-drill-btn', color='info', size='sm', className='me-2 fw-semibold'),
                dbc.Button('📐 Visual Structuring', id='fxv-idea-vs-btn', color='secondary', outline=True, size='sm', className='fw-semibold'),
            ], className='d-flex justify-content-lg-end align-items-center h-100 mt-1 mt-lg-0'),
            lg=4, xs=12,
        ),
    ], className='g-2 align-items-center mb-2')

    panels.append(idea_filter_bar)
    panels.append(html.Div(id='fxv-idea-board-container', children=_build_idea_board_grid_view(idea_records, 'ALL', 'ALL'), className='mb-2'))
    panels.append(idea_action_btns)
    panels.append(html.Hr(className='my-3'))

    # --- Layer 2: Interactive Decision Maps & Visual Analytics ---
    viz_controls = dbc.Card(
        dbc.CardBody(
            dbc.Row([
                dbc.Col([
                    html.Span('Layer 2 — Decision Maps & Cross-Structure Analytics', className='fw-bold text-info me-2'),
                    html.Small(f'Strike mode: {s_mode} · instant Tenor / Direction toggle', className='text-muted'),
                ], md=5, xs=12, className='d-flex align-items-center flex-wrap'),
                dbc.Col([
                    html.Small('Tenor:', className='text-muted me-2 fw-semibold'),
                    dbc.RadioItems(
                        id='fxv-opt-viz-tenor',
                        options=[
                            {'label': '3M', 'value': '3m'},
                            {'label': '6M', 'value': '6m'},
                            {'label': '12M', 'value': '12m'},
                        ],
                        value='3m',
                        inline=True,
                        className='d-inline-flex gap-2',
                    ),
                ], md=3, xs=6, className='d-flex align-items-center'),
                dbc.Col([
                    html.Small('Direction:', className='text-muted me-2 fw-semibold'),
                    dbc.RadioItems(
                        id='fxv-opt-viz-side',
                        options=[
                            {'label': 'Base Calls (Upside)', 'value': 'CALL'},
                            {'label': 'Base Puts (Downside)', 'value': 'PUT'},
                        ],
                        value='CALL',
                        inline=True,
                        className='d-inline-flex gap-2',
                    ),
                ], md=4, xs=6, className='d-flex align-items-center'),
            ], className='g-2 align-items-center'),
            className='py-2 px-3',
        ),
        className='bg-dark border-secondary mb-3',
    )
    panels.append(viz_controls)
    panels.append(
        html.Div(
            id='fxv-opt-viz-container',
            children=_build_options_visual_dashboard(store_payload, tenor='3m', side='CALL'),
        )
    )

    raw_tabs = []
    for category in ['Vanilla', 'Digital', 'ERKO', 'RKO']:
        if category in matrices:
            category_key = category.lower()
            raw_tabs.append(
                dbc.Tab(
                    html.Div([
                        html.H6(f'{category} Pricing', className='text-info mb-2 mt-2'),
                        dbc.Tabs(
                            [
                                dbc.Tab(build_table(matrices[category].get('CALL', pd.DataFrame())), label='Base Calls (Upside)', tab_id=f'{category_key}-call'),
                                dbc.Tab(build_table(matrices[category].get('PUT', pd.DataFrame())), label='Base Puts (Downside)', tab_id=f'{category_key}-put'),
                            ],
                            active_tab=f'{category_key}-call',
                        ),
                    ]),
                    label=f'{category} Pricing',
                    tab_id=f'raw-{category_key}',
                )
            )
    if 'DNT' in matrices and (not matrices['DNT'].empty):
        raw_tabs.append(
            dbc.Tab(
                html.Div([
                    html.H6('DNT (Double No-Touch) Pricing', className='text-info mb-2 mt-2'),
                    build_table(matrices['DNT']),
                ]),
                label='DNT (Double No-Touch) Pricing',
                tab_id='raw-dnt',
            )
        )
    if raw_tabs:
        panels.append(html.Hr(className='my-3'))
        panels.append(html.H6('Raw Cross-Pair Pricing Matrices (Vanilla / Digital / ERKO / RKO / DNT)', className='text-muted mb-2'))
        panels.append(dbc.Tabs(raw_tabs, active_tab=raw_tabs[0].tab_id, className='mb-2'))
    return html.Div(panels)


from src.dash_app.components.idea_handoff_bar import register_idea_handoff_callbacks as _reg_fxidea_handoff
_reg_fxidea_handoff(app, 'fxidea')


@app.callback(
    Output('fxv-idea-board-container', 'children'),
    [
        Input('fxv-idea-playbook-filter', 'value'),
        Input('fxv-idea-side-filter', 'value'),
    ],
    State('fxv-idea-board-store', 'data'),
    prevent_initial_call=True,
)
def filter_idea_board_callback(pb_filter, side_filter, idea_records):
    return _build_idea_board_grid_view(idea_records, pb_filter, side_filter)


@app.callback(
    Output('fxidea-handoff-ticket', 'data'),
    Input('fxv-idea-board-ag-grid', 'selectedRows'),
    State('fxv-idea-board-store', 'data'),
    prevent_initial_call=True,
)
def select_idea_board_row_ticket(selected_rows, idea_records):
    if not selected_rows or not idea_records:
        return dash.no_update
    sel_id = selected_rows[0].get('idea_id')
    match = next((r for r in idea_records if r.get('idea_id') == sel_id), None)
    if match and isinstance(match.get('ticket'), dict):
        return match['ticket']
    return dash.no_update


@app.callback(
    [
        Output('fxv-opt-workspace-tabs', 'active_tab', allow_duplicate=True),
        Output('fxv-exotics-suite-tabs', 'active_tab', allow_duplicate=True),
        Output('fxv-exotic-grid-pair', 'value', allow_duplicate=True),
        Output('fxv-exotic-grid-side', 'value', allow_duplicate=True),
        Output('fxv-exotic-grid-tenor', 'value', allow_duplicate=True),
        Output('fxv-touch-pair', 'value', allow_duplicate=True),
        Output('fxv-touch-dir', 'value', allow_duplicate=True),
        Output('fxv-touch-tenor', 'value', allow_duplicate=True),
        Output('fxv-dd-pair1', 'value', allow_duplicate=True),
        Output('fxv-dd-pair2', 'value', allow_duplicate=True),
        Output('fxv-dd-tenor', 'value', allow_duplicate=True),
    ],
    Input('fxv-idea-drill-btn', 'n_clicks'),
    [
        State('fxv-idea-board-ag-grid', 'selectedRows'),
        State('fxv-idea-board-store', 'data'),
    ],
    prevent_initial_call=True,
)
def drill_idea_into_exotics_grid(n_clicks, selected_rows, idea_records):
    if not n_clicks or not idea_records:
        return (dash.no_update,) * 11
    sel_id = (selected_rows[0].get('idea_id') if selected_rows else None)
    idea = next((r for r in idea_records if r.get('idea_id') == sel_id), idea_records[0])
    target = str(idea.get('drill_target') or 'erko_dig')
    pair1 = str(idea.get('pair') or 'EURUSD')
    pair2 = str(idea.get('pair2') or ('USDJPY' if pair1 != 'USDJPY' else 'EURUSD'))
    d_code = str(idea.get('direction_code') or 'CALL').upper()
    tenor_m = int(idea.get('tenor_m') or 3)
    if tenor_m not in (1, 2, 3, 6, 12):
        tenor_m = 3
    if target == 'touch_dnt':
        t_dir = 'DOWN' if d_code in ('DOWN', 'PUT') else 'UP'
        return ('ws-exotics-grids', 'fxv-suite-touch-dnt', dash.no_update, dash.no_update, dash.no_update, pair1, t_dir, tenor_m, dash.no_update, dash.no_update, dash.no_update)
    if target == 'dual_dig':
        return ('ws-exotics-grids', 'fxv-suite-dual-dig', dash.no_update, dash.no_update, dash.no_update, dash.no_update, dash.no_update, dash.no_update, pair1, pair2, tenor_m)
    e_side = 'PUT' if d_code in ('PUT', 'DOWN') else 'CALL'
    return ('ws-exotics-grids', 'fxv-suite-erko-dig', pair1, e_side, tenor_m, dash.no_update, dash.no_update, dash.no_update, dash.no_update, dash.no_update, dash.no_update)


@app.callback(
    [
        Output('fxv-vs-handoff-store', 'data', allow_duplicate=True),
        Output('fxv-tabs', 'active_tab', allow_duplicate=True),
    ],
    Input('fxv-idea-vs-btn', 'n_clicks'),
    [
        State('fxv-idea-board-ag-grid', 'selectedRows'),
        State('fxv-idea-board-store', 'data'),
    ],
    prevent_initial_call=True,
)
def send_idea_to_visual_structuring(n_clicks, selected_rows, idea_records):
    if not n_clicks or not idea_records:
        return dash.no_update, dash.no_update
    sel_id = (selected_rows[0].get('idea_id') if selected_rows else None)
    idea = next((r for r in idea_records if r.get('idea_id') == sel_id), idea_records[0])
    tk = idea.get('ticket') or {}
    spot = _opt_finite(tk.get('entry_level')) or 1.08
    otm = _opt_finite(idea.get('drill_otm_pct')) or 1.5
    bar = _opt_finite(idea.get('drill_barrier_otm_pct')) or max(otm + 1.5, 3.0)
    d_code = str(idea.get('direction_code') or 'CALL').upper()
    is_put = d_code in ('PUT', 'DOWN')
    strat = 'Put Spread' if is_put else 'Call Spread'
    st_low = str(idea.get('structure') or '').lower()
    if 'digital' in st_low:
        strat = 'Digital Put' if is_put else 'Digital Call'
    elif 'straddle' in st_low:
        strat = 'Straddle'
    elif 'strangle' in st_low:
        strat = 'Strangle'
    lower = spot * (1.0 - otm / 100.0) if is_put else spot * (1.0 + otm / 100.0)
    upper = spot * (1.0 - bar / 100.0) if is_put else spot * (1.0 + bar / 100.0)
    return {
        'underlying': str(idea.get('pair') or 'EURUSD'),
        'strategy': strat,
        'spot': round(spot, 5),
        'forward': round(spot, 5),
        'lower': round(min(lower, upper) if is_put else lower, 5),
        'upper': round(max(lower, upper) if is_put else upper, 5),
        'tenor_days': int(max(7, int(idea.get('tenor_m') or 3) * 30)),
    }, 'tab-visual-structuring'


@app.callback(
    [
        Output('fxv-vs-underlying', 'value'),
        Output('fxv-vs-strategy', 'value'),
        Output('fxv-vs-spot', 'value'),
        Output('fxv-vs-forward', 'value'),
        Output('fxv-vs-lower', 'value'),
        Output('fxv-vs-upper', 'value'),
        Output('fxv-vs-tenor', 'value'),
    ],
    Input('fxv-vs-handoff-store', 'data'),
    prevent_initial_call=False,
)
def hydrate_visual_structuring_from_idea(payload):
    if not isinstance(payload, dict) or not payload.get('underlying'):
        return (dash.no_update,) * 7
    return (
        payload.get('underlying'),
        payload.get('strategy') or 'Call Spread',
        payload.get('spot'),
        payload.get('forward'),
        payload.get('lower'),
        payload.get('upper'),
        payload.get('tenor_days') or 90,
    )


def _cached_exotics_grids_impl(
    pair: str,
    direction: str,
    tenor_m: int,
    lookback_years: int,
    payout_ccy: str = 'USD',
    strike_step_pct: float = 0.5,
    barrier_step_pct: float = 0.5,
    regime_filter: str = 'all',
):
    from src.pricing.fx_exotics_grid_engine import compute_exotics_grids
    return compute_exotics_grids(
        pair,
        direction=direction,
        erko_tenor_months=int(tenor_m),
        lookback_years=int(lookback_years),
        payout_ccy=str(payout_ccy or 'USD'),
        strike_step_pct=float(strike_step_pct if strike_step_pct not in (None, '') else 0.5),
        barrier_step_pct=float(barrier_step_pct if barrier_step_pct not in (None, '') else 0.5),
        regime_filter=str(regime_filter or 'all'),
    )


_cached_exotics_grids = cache.memoize(timeout=300)(_cached_exotics_grids_impl) if cache is not None else _cached_exotics_grids_impl


def _build_exotics_grid_views(grid_pack: dict, metric: str = 'max_payout_x'):
    """Render annotated ERKO Strike×Barrier & Digital Strike×Tenor heatmaps, KPI cards, and detail grids."""
    pair = str(grid_pack['pair'])
    side = str(grid_pack['direction'])
    erko_tenor = str(grid_pack['erko_tenor'])
    lb_yrs = int(grid_pack['lookback_years'])
    erko_df = grid_pack['erko_df']
    dig_df = grid_pack['digital_df']
    m_key = str(metric or 'max_payout_x')

    def _safe_num(val):
        if val is None or pd.isna(val):
            return None
        f = float(val)
        return f if math.isfinite(f) else None

    # -------------------------------------------------------------------------
    # 1. Build ERKO Strike × Barrier Heatmap
    # -------------------------------------------------------------------------
    e_strikes = list(grid_pack['erko_strike_labels'])
    e_barriers = list(grid_pack['erko_barrier_labels'])
    erko_lookup = {}
    if isinstance(erko_df, pd.DataFrame) and not erko_df.empty:
        for _, r in erko_df.iterrows():
            erko_lookup[(r['Strike_Label'], r['Barrier_Label'])] = r

    erko_metric_meta = {
        'max_payout_x': ('Max Payout Multiple (x)', 'Viridis', 'x', None),
        'premium_pct': ('ERKO Premium (% of Notional)', 'YlOrRd', '%', None),
        'rko_premium_pct': ('RKO (TS-SLV) Premium (% Notional)', 'YlOrRd', '%', None),
        'hist_survival_pct': ('Historical Expiry Survival Rate (%)', 'YlGn', '%', None),
        'sweet_or_edge': ('Sweet-Spot Hit Rate (K < S_T < B, %)', 'Tealgrn', '%', None),
        'long_edge': ('Net Long Edge (Disc. Avg Payoff − Ask, %)', 'RdYlGn', '%', 0.0),
        'short_edge': ('Net Short Edge (Bid − Disc. Avg Payoff, %)', 'RdYlGn', '%', 0.0),
        'hist_roi_pct': ('ERKO Historical Realized ROI (%)', 'RdYlGn', '%', 0.0),
        'rko_hist_roi_pct': ('RKO Historical Realized ROI (%)', 'RdYlGn', '%', 0.0),
    }
    e_title_lbl, e_cscale, e_unit, e_zmid = erko_metric_meta.get(m_key, erko_metric_meta['max_payout_x'])

    z_erko, txt_erko, hov_erko = [], [], []
    for k_lbl in e_strikes:
        z_row, t_row, h_row = [], [], []
        for b_lbl in e_barriers:
            row = erko_lookup.get((k_lbl, b_lbl))
            if row is None:
                z_row.append(None)
                t_row.append('—')
                h_row.append(f'<b>{pair} {side} ERKO</b><br>Invalid: Barrier must be further OTM than Strike')
                continue

            prem = _safe_num(row.get('Premium_%'))
            e_bid = _safe_num(row.get('Bid_%'))
            e_ask = _safe_num(row.get('Ask_%'))
            rko_p = _safe_num(row.get('RKO_Prem_%'))
            r_bid = _safe_num(row.get('RKO_Bid_%'))
            r_ask = _safe_num(row.get('RKO_Ask_%'))
            van = _safe_num(row.get('Vanilla_%'))
            disc = _safe_num(row.get('Discount_%'))
            max_p = _safe_num(row.get('Max_Payout_%'))
            mult = _safe_num(row.get('Max_Payout_x'))
            surv = _safe_num(row.get('Hist_Survival_%'))
            rko_s = _safe_num(row.get('RKO_Path_Surv_%'))
            rn_s = _safe_num(row.get('RN_Survival_%'))
            sweet = _safe_num(row.get('Sweet_Hit_%'))
            avg_p = _safe_num(row.get('Avg_Payoff_%'))
            roi = _safe_num(row.get('Hist_ROI_%'))
            n_w = int(row.get('N_Windows', 0) or 0)

            s_txt = f'{surv:.0f}%' if surv is not None else 'N/A'
            m_txt = f'{min(mult, 99.9):.1f}x' if mult is not None else 'N/A'
            p_txt = f'{prem:.2f}%' if prem is not None else 'N/A'

            if m_key == 'max_payout_x':
                # Cap color scale at 30x so extreme 100x deep-thin slices don't wash out 5x-20x cells
                z_val = min(mult, 30.0) if mult is not None else None
                cell_txt = f'<b>{m_txt}</b><br>{p_txt}'
            elif m_key == 'premium_pct':
                z_val = prem
                cell_txt = f'<b>{p_txt}</b><br>S:{s_txt}'
            elif m_key == 'rko_premium_pct':
                z_val = rko_p
                rp_s = f'{rko_p:.2f}%' if rko_p is not None else 'N/A'
                rs_s = f'{rko_s:.0f}%' if rko_s is not None else 'N/A'
                cell_txt = f'<b>{rp_s}</b><br>PS:{rs_s}'
            elif m_key == 'rko_hist_roi_pct':
                r_roi = _safe_num(row.get('RKO_Hist_ROI_%'))
                z_val = max(-100.0, min(r_roi, 200.0)) if r_roi is not None else None
                rr_s = f'{r_roi:+.0f}%' if r_roi is not None else 'N/A'
                rs_s = f'{rko_s:.0f}%' if rko_s is not None else 'N/A'
                cell_txt = f'<b>{rr_s}</b><br>PS:{rs_s}'
            elif m_key == 'hist_survival_pct':
                z_val = surv
                cell_txt = f'<b>{s_txt}</b><br>{m_txt}'
            elif m_key == 'sweet_or_edge':
                z_val = sweet
                sw_txt = f'{sweet:.1f}%' if sweet is not None else 'N/A'
                cell_txt = f'<b>{sw_txt}</b><br>{m_txt}'
            elif m_key == 'long_edge':
                le = _safe_num(row.get('Long_Edge_%'))
                z_val = max(-2.0, min(le, 2.0)) if le is not None else None
                cell_txt = f'<b>{le:+.2f}%</b><br>{m_txt}' if le is not None else 'N/A'
            elif m_key == 'short_edge':
                se = _safe_num(row.get('Short_Edge_%'))
                z_val = max(-2.0, min(se, 2.0)) if se is not None else None
                cell_txt = f'<b>{se:+.2f}%</b><br>{m_txt}' if se is not None else 'N/A'
            else:
                z_val = max(-100.0, min(roi, 200.0)) if roi is not None else None
                r_txt = f'{roi:+.0f}%' if roi is not None else 'N/A'
                cell_txt = f'<b>{r_txt}</b><br>{m_txt}'

            z_row.append(round(z_val, 3) if z_val is not None else None)
            t_row.append(cell_txt)
            rko_p_txt = f'{rko_p:.2f}%' if rko_p is not None else 'N/A'
            e_ba_txt = f' (Bid {e_bid:.2f}% / Ask {e_ask:.2f}%)' if (e_bid is not None and e_ask is not None) else ''
            r_ba_txt = f' [{r_bid:.2f}/{r_ask:.2f}%]' if (r_bid is not None and r_ask is not None) else ''
            h_row.append(
                f'<b>{pair} {erko_tenor} {side} ERKO ({grid_pack.get("pricing_model", "5-Pt Spline-SABR / TS-SLV")})</b><br>'
                f'Strike: {k_lbl}<br>'
                f'Barrier: {b_lbl}<br>'
                f'──────────<br>'
                f'ERKO Mid: <b>{p_txt}</b>{e_ba_txt}<br>'
                f'RKO (65/35 TS-SLV): <b>{rko_p_txt}</b>{r_ba_txt} | Vanilla: {van:.2f}% (Disc: -{disc:.0f}%)<br>'
                f'Max Payout: <b>{max_p:.2f}%</b> notional ({m_txt} leverage)<br>'
                f'ERKO Expiry Survival ({lb_yrs}Y): <b>{surv:.1f}%</b> (RN: {rn_s:.1f}%)<br>'
                f'Continuous RKO Path Survival: <b>{rko_s:.1f}%</b><br>'
                f'Sweet-Spot Hit (K &lt; S_T &lt; B): <b>{sweet:.1f}%</b><br>'
                f'Hist. Avg Payoff: {avg_p:.3f}% | Realized ROI: <b>{roi:+.1f}%</b> (N={n_w})'
                if all(v is not None for v in (van, disc, max_p, surv, rn_s, rko_s, sweet, avg_p, roi))
                else f'<b>{pair} {erko_tenor} {side} ERKO</b><br>Strike: {k_lbl}<br>Barrier: {b_lbl}<br>Premium: {p_txt} | Max Payout: {m_txt}'
            )
        z_erko.append(z_row)
        txt_erko.append(t_row)
        hov_erko.append(h_row)

    erko_hm_kw = dict(
        z=z_erko,
        x=e_barriers,
        y=e_strikes,
        text=txt_erko,
        texttemplate='%{text}',
        textfont=dict(size=9),
        customdata=hov_erko,
        hovertemplate='%{customdata}<extra></extra>',
        colorscale=e_cscale,
        colorbar=dict(title=e_unit),
        xgap=3,
        ygap=3,
    )
    if e_zmid is not None:
        erko_hm_kw['zmid'] = e_zmid

    fig_erko = go.Figure(data=go.Heatmap(**erko_hm_kw))
    erko_struct_lbl = 'RKO (TS-SLV)' if m_key in ('rko_premium_pct', 'rko_hist_roi_pct') else 'ERKO'
    fig_erko.update_layout(
        title=f'{pair} {erko_tenor} {side} {erko_struct_lbl} Matrix — {e_title_lbl}',
        xaxis_title='Knock-Out Barrier (Spot Level & % OTM)',
        yaxis_title='Strike (Spot Level & % OTM)',
        yaxis=dict(autorange='reversed'),
        height=420,
    )
    fig_erko = apply_plotly_theme(fig_erko, collapse_weekends=False)
    fig_erko.update_layout(
        margin=dict(l=145, r=30, t=60, b=50),
        title=dict(font=dict(size=13), x=0.01, xanchor='left'),
    )

    # -------------------------------------------------------------------------
    # 2. Build Digital Strike × Tenor Heatmap
    # -------------------------------------------------------------------------
    d_strikes = list(grid_pack['digital_strike_labels'])
    d_tenors = list(grid_pack['digital_tenor_labels'])
    dig_lookup = {}
    if isinstance(dig_df, pd.DataFrame) and not dig_df.empty:
        for _, r in dig_df.iterrows():
            dig_lookup[(r['Strike_Label'], r['Tenor'])] = r

    dig_metric_meta = {
        'max_payout_x': ('Max Payout Multiple (1 / Premium, x)', 'Viridis', 'x', None),
        'premium_pct': ('Digital Premium (% of Payout)', 'YlOrRd', '%', None),
        'hist_survival_pct': ('Historical Win / Hit Rate (%)', 'YlGn', '%', None),
        'sweet_or_edge': ('Discounted Edge (PV Win − Mid, %)', 'RdYlGn', '%', 0.0),
        'long_edge': ('Net Long Edge (PV Win − Ask, %)', 'RdYlGn', '%', 0.0),
        'short_edge': ('Net Short Edge (Bid − PV Win, %)', 'RdYlGn', '%', 0.0),
        'hist_roi_pct': ('Historical Realized ROI (%)', 'RdYlGn', '%', 0.0),
    }
    d_title_lbl, d_cscale, d_unit, d_zmid = dig_metric_meta.get(m_key, dig_metric_meta['max_payout_x'])

    z_dig, txt_dig, hov_dig = [], [], []
    for k_lbl in d_strikes:
        z_row, t_row, h_row = [], [], []
        for t_lbl in d_tenors:
            row = dig_lookup.get((k_lbl, t_lbl))
            if row is None:
                z_row.append(None)
                t_row.append('—')
                h_row.append('N/A')
                continue

            prem = _safe_num(row.get('Premium_%'))
            d_bid = _safe_num(row.get('Bid_%'))
            d_ask = _safe_num(row.get('Ask_%'))
            bs_prem = _safe_num(row.get('BS_Prem_%'))
            mult = _safe_num(row.get('Max_Payout_x'))
            rn_p = _safe_num(row.get('Implied_Prob_%'))
            win = _safe_num(row.get('Hist_Win_%'))
            edge = _safe_num(row.get('Edge_%'))
            roi = _safe_num(row.get('Hist_ROI_%'))
            vol_k = _safe_num(row.get('Vol_%'))
            n_w = int(row.get('N_Windows', 0) or 0)

            w_txt = f'{win:.0f}%' if win is not None else 'N/A'
            m_txt = f'{min(mult, 99.9):.1f}x' if mult is not None else 'N/A'
            p_txt = f'{prem:.1f}%' if prem is not None else 'N/A'

            if m_key == 'max_payout_x':
                z_val = min(mult, 25.0) if mult is not None else None
                cell_txt = f'<b>{m_txt}</b><br>{p_txt}'
            elif m_key == 'premium_pct':
                z_val = prem
                cell_txt = f'<b>{p_txt}</b><br>W:{w_txt}'
            elif m_key == 'hist_survival_pct':
                z_val = win
                cell_txt = f'<b>{w_txt}</b><br>{m_txt}'
            elif m_key == 'sweet_or_edge':
                z_val = max(-25.0, min(edge, 25.0)) if edge is not None else None
                e_txt = f'{edge:+.1f}%' if edge is not None else 'N/A'
                cell_txt = f'<b>{e_txt}</b><br>W:{w_txt}'
            elif m_key == 'long_edge':
                le = _safe_num(row.get('Long_Edge_%'))
                z_val = max(-25.0, min(le, 25.0)) if le is not None else None
                cell_txt = f'<b>{le:+.1f}%</b><br>W:{w_txt}' if le is not None else 'N/A'
            elif m_key == 'short_edge':
                se = _safe_num(row.get('Short_Edge_%'))
                z_val = max(-25.0, min(se, 25.0)) if se is not None else None
                cell_txt = f'<b>{se:+.1f}%</b><br>W:{w_txt}' if se is not None else 'N/A'
            else:
                z_val = max(-100.0, min(roi, 200.0)) if roi is not None else None
                r_txt = f'{roi:+.0f}%' if roi is not None else 'N/A'
                cell_txt = f'<b>{r_txt}</b><br>{m_txt}'

            pay_ccy_lbl = str(grid_pack.get('digital_payout_ccy', 'USD'))
            pay_role_lbl = str(grid_pack.get('digital_payout_role', 'QUOTE'))
            bs_txt = f'{bs_prem:.1f}%' if bs_prem is not None else 'N/A'
            d_ba_txt = f' [Bid {d_bid:.1f}% / Ask {d_ask:.1f}%]' if (d_bid is not None and d_ask is not None) else ''
            z_row.append(round(z_val, 3) if z_val is not None else None)
            t_row.append(cell_txt)
            h_row.append(
                f'<b>{pair} {t_lbl} {side} Digital ({pay_ccy_lbl} {pay_role_lbl} Payout)</b><br>'
                f'Strike: {k_lbl}<br>'
                f'Smile Vol: {vol_k:.2f}%<br>'
                f'──────────<br>'
                f'SABR BL Mid: <b>{p_txt}</b>{d_ba_txt} (BS: {bs_txt} | Max: <b>{m_txt}</b>)<br>'
                f'Risk-Neutral Prob: {rn_p:.1f}%<br>'
                f'Hist. Win Rate ({lb_yrs}Y): <b>{win:.1f}%</b> (N={n_w})<br>'
                f'Edge (Win − Prem): <b>{edge:+.1f}%</b> | Hist. ROI: <b>{roi:+.1f}%</b>'
                if all(v is not None for v in (vol_k, rn_p, win, edge, roi))
                else f'<b>{pair} {t_lbl} {side} Digital</b><br>Strike: {k_lbl}<br>Premium: {p_txt} | Max Payout: {m_txt}'
            )
        z_dig.append(z_row)
        txt_dig.append(t_row)
        hov_dig.append(h_row)

    dig_hm_kw = dict(
        z=z_dig,
        x=d_tenors,
        y=d_strikes,
        text=txt_dig,
        texttemplate='%{text}',
        textfont=dict(size=9),
        customdata=hov_dig,
        hovertemplate='%{customdata}<extra></extra>',
        colorscale=d_cscale,
        colorbar=dict(title=d_unit),
        xgap=3,
        ygap=3,
    )
    if d_zmid is not None:
        dig_hm_kw['zmid'] = d_zmid

    pay_ccy_title = f"{grid_pack.get('digital_payout_ccy', 'USD')} {grid_pack.get('digital_payout_role', 'QUOTE')}"
    fig_dig = go.Figure(data=go.Heatmap(**dig_hm_kw))
    fig_dig.update_layout(
        title=f'{pair} {side} Digital ({pay_ccy_title} Pay) — {d_title_lbl}',
        xaxis_title='Option Tenor',
        yaxis_title='Strike (Spot Level & % OTM)',
        yaxis=dict(autorange='reversed'),
        height=440,
    )
    fig_dig = apply_plotly_theme(fig_dig, collapse_weekends=False)
    fig_dig.update_layout(
        margin=dict(l=145, r=30, t=60, b=50),
        title=dict(font=dict(size=13), x=0.01, xanchor='left'),
    )

    # -------------------------------------------------------------------------
    # 3. 4 Headline Structuring KPI Cards
    # -------------------------------------------------------------------------
    best_erko_str, best_erko_sub = 'N/A', ''
    best_sweet_str, best_sweet_sub = 'N/A', ''
    if isinstance(erko_df, pd.DataFrame) and not erko_df.empty:
        # Filter viable structures (Premium >= 0.05% notional and Hist Survival >= 75%)
        viable = erko_df[
            (pd.to_numeric(erko_df['Premium_%'], errors='coerce') >= 0.05)
            & (pd.to_numeric(erko_df['Hist_Survival_%'], errors='coerce').fillna(0.0) >= 75.0)
        ]
        pool = viable if not viable.empty else erko_df
        top_lev = pool.sort_values('Max_Payout_x', ascending=False).iloc[0]
        best_erko_str = f"{float(top_lev['Max_Payout_x']):.1f}x ({float(top_lev['Premium_%']):.2f}%)"
        best_erko_sub = (
            f"K {top_lev['Strike_OTM_%']:g}% / KO {top_lev['Barrier_OTM_%']:g}% · "
            f"Surv {top_lev['Hist_Survival_%']:.0f}%"
            if pd.notna(top_lev.get('Hist_Survival_%'))
            else f"K {top_lev['Strike_OTM_%']:g}% / KO {top_lev['Barrier_OTM_%']:g}%"
        )
        if erko_df['Sweet_Hit_%'].notna().any():
            top_sw = erko_df.dropna(subset=['Sweet_Hit_%']).sort_values('Sweet_Hit_%', ascending=False).iloc[0]
            best_sweet_str = f"{float(top_sw['Sweet_Hit_%']):.1f}% Hit"
            best_sweet_sub = (
                f"K {top_sw['Strike_OTM_%']:g}% / KO {top_sw['Barrier_OTM_%']:g}% · "
                f"Surv {float(top_sw['Hist_Survival_%']):.0f}% · ROI {float(top_sw['Hist_ROI_%']):+.0f}%"
            )

    best_dig_str, best_dig_sub = 'N/A', ''
    if isinstance(dig_df, pd.DataFrame) and not dig_df.empty and dig_df['Edge_%'].notna().any():
        top_dig = dig_df.dropna(subset=['Edge_%']).sort_values('Edge_%', ascending=False).iloc[0]
        best_dig_str = f"{float(top_dig['Edge_%']):+.1f}% Edge ({float(top_dig['Max_Payout_x']):.1f}x)"
        best_dig_sub = (
            f"{top_dig['Tenor']} {top_dig['OTM_%']:g}% OTM · "
            f"Win {float(top_dig['Hist_Win_%']):.1f}% vs Prem {float(top_dig['Premium_%']):.1f}%"
        )

    carry_pct = grid_pack.get('erko_carry_pct')
    carry_txt = f" · Carry {float(carry_pct):+.2f}%" if carry_pct is not None else ""
    n_pil = int(grid_pack.get('erko_num_pillars', 3) or 3)
    rr10 = grid_pack.get('erko_rr10_pct')
    w10_txt = f" · 10RR {float(rr10):+.2f}%" if rr10 is not None else ""
    kpi_cards = dbc.Row([
        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small(f'{pair} SPOT, {erko_tenor} {n_pil}-PT SABR & CARRY', className='text-muted d-block'),
            html.H5(f"{grid_pack['spot_fmt']} | ATM {grid_pack['erko_atm_vol_pct']:.2f}%", className='text-info mb-0'),
            html.Small(
                f"25RR {grid_pack['erko_rr25_pct']:+.2f}% · 25BF {grid_pack['erko_bf25_pct']:.2f}%{w10_txt}{carry_txt} · {grid_pack['as_of_date']}",
                className='text-muted',
            ),
        ]), color='dark', inverse=True, className='h-100'), md=3, sm=6),
        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small(f'TOP {erko_tenor} ERKO LEVERAGE (≥75% SURV)', className='text-muted d-block'),
            html.H5(best_erko_str, className='text-warning mb-0'),
            html.Small(best_erko_sub, className='text-muted'),
        ]), color='dark', inverse=True, className='h-100'), md=3, sm=6),
        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small(f'PEAK ERKO SWEET-SPOT ({lb_yrs}Y)', className='text-muted d-block'),
            html.H5(best_sweet_str, className='text-success mb-0'),
            html.Small(best_sweet_sub, className='text-muted'),
        ]), color='dark', inverse=True, className='h-100'), md=3, sm=6),
        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small(f'TOP DIGITAL HIST. EDGE ({lb_yrs}Y)', className='text-muted d-block'),
            html.H5(best_dig_str, className='text-primary mb-0'),
            html.Small(best_dig_sub, className='text-muted'),
        ]), color='dark', inverse=True, className='h-100'), md=3, sm=6),
    ], className='mb-3 g-2')

    # -------------------------------------------------------------------------
    # 4. Sortable/Exportable Detail Grids (AG Grid)
    # -------------------------------------------------------------------------
    from src.dash_app.components.ag_grid import create_ag_grid
    from src.core.trade_ticket import TradeTicket
    from src.dash_app.components.idea_handoff_bar import build_idea_handoff_bar

    def _row_to_option_ticket(row_dict: dict, inst_type: str) -> dict:
        is_erko = inst_type == 'erko'
        tenor_lbl = erko_tenor if is_erko else str(row_dict.get('Tenor') or '3M')
        k_lbl = str(row_dict.get('Strike_Label') or '')
        b_lbl = str(row_dict.get('Barrier_Label') or '') if is_erko else ''
        prem = _safe_num(row_dict.get('Premium_%'))
        max_x = _safe_num(row_dict.get('Max_Payout_x'))
        surv = _safe_num(row_dict.get('Hist_Survival_%' if is_erko else 'Hist_Win_%'))
        roi = _safe_num(row_dict.get('Hist_ROI_%'))
        struct_name = (f'RKO {"Call" if side == "CALL" else "Put"}' if is_erko else f'Digital {"Call" if side == "CALL" else "Put"}')
        tk = TradeTicket(
            symbol=f'{pair} Curncy',
            asset_class='fx',
            instrument_type=inst_type,
            direction='LONG' if side == 'CALL' else 'SHORT',
            notional=10_000_000.0,
            entry_level=_safe_num(grid_pack.get('spot')),
            horizon_days=int(grid_pack.get('erko_tenor_months', 3) * 30) if is_erko else int(row_dict.get('Tenor_M') or 3) * 30,
            strategy=struct_name,
            conviction=min(99.0, max(10.0, surv)) if surv is not None else 60.0,
            source_tab='fxvol_options_scanner',
            backtest_target='fx_vol',
            option_spec={
                'pair': pair,
                'side': side,
                'structure': struct_name,
                'tenor': tenor_lbl,
                'strike_label': k_lbl,
                'barrier_label': b_lbl,
                'strike_otm_pct': _safe_num(row_dict.get('Strike_OTM_%' if is_erko else 'OTM_%')),
                'barrier_otm_pct': _safe_num(row_dict.get('Barrier_OTM_%')) if is_erko else None,
                'payout_ccy': str(grid_pack.get('digital_payout_ccy') or 'USD'),
                'model_premium_pct': prem,
                'max_payout_x': max_x,
                'hist_survival_pct': surv,
                'hist_roi_pct': roi,
            },
            signal_snapshot={'premium_pct': prem, 'max_payout_x': max_x, 'hist_survival_pct': surv, 'hist_roi_pct': roi},
            rationale=f'{pair} {tenor_lbl} {struct_name} ({k_lbl}{(" / " + b_lbl) if b_lbl else ""}) · Prem={prem}% · Max={max_x}x · Surv={surv}%',
        )
        return tk.to_dict()

    default_opt_ticket = None
    erko_cell_map: dict[str, dict] = {}
    dig_cell_map: dict[str, dict] = {}
    if isinstance(erko_df, pd.DataFrame) and not erko_df.empty:
        for _, r in erko_df.iterrows():
            rd = r.to_dict()
            tk_d = _row_to_option_ticket(rd, 'erko')
            erko_cell_map[f"{rd['Strike_Label']}||{rd['Barrier_Label']}"] = tk_d
        best_idx = erko_df['Max_Payout_x'].idxmax() if 'Max_Payout_x' in erko_df.columns and not erko_df['Max_Payout_x'].dropna().empty else erko_df.index[0]
        default_opt_ticket = _row_to_option_ticket(erko_df.loc[best_idx].to_dict(), 'erko')
    if isinstance(dig_df, pd.DataFrame) and not dig_df.empty:
        for _, r in dig_df.iterrows():
            rd = r.to_dict()
            tk_d = _row_to_option_ticket(rd, 'digital')
            dig_cell_map[f"{rd['Strike_Label']}||{rd['Tenor']}"] = tk_d
        if default_opt_ticket is None:
            default_opt_ticket = _row_to_option_ticket(dig_df.iloc[0].to_dict(), 'digital')

    fxopt_handoff_bar = build_idea_handoff_bar(
        'fxopt',
        initial_ticket=default_opt_ticket,
        backtest_btn_label='⚡ Jump to Vol Backtest',
        track_btn_label='📌 Track Idea',
    )
    erko_tbl_cols = [
        'Strike_Label', 'Barrier_Label', 'Premium_%', 'Bid_%', 'Ask_%', 'RKO_Prem_%', 'Discount_%',
        'Max_Payout_%', 'Max_Payout_x', 'Hist_Survival_%', 'RKO_Path_Surv_%',
        'Sweet_Hit_%', 'Avg_Payoff_%', 'Hist_ROI_%', 'N_Windows',
    ]
    erko_disp = erko_df[[c for c in erko_tbl_cols if c in erko_df.columns]].rename(columns={
        'Strike_Label': 'Strike',
        'Barrier_Label': 'Barrier',
        'Premium_%': 'ERKO Mid (%)',
        'Bid_%': 'Bid (%)',
        'Ask_%': 'Ask (%)',
        'RKO_Prem_%': 'RKO TS-SLV (%)',
        'Discount_%': 'Disc vs Van (%)',
        'Max_Payout_%': 'Max Pay (%)',
        'Max_Payout_x': 'Max Payout (x)',
        'Hist_Survival_%': 'ERKO Surv (%)',
        'RKO_Path_Surv_%': 'RKO Path Surv (%)',
        'Sweet_Hit_%': 'Sweet Hit (%)',
        'Avg_Payoff_%': 'Avg Payoff (%)',
        'Hist_ROI_%': 'Hist ROI (%)',
        'N_Windows': 'Windows',
    })
    dig_tbl_cols = [
        'Strike_Label', 'Tenor', 'Vol_%', 'Premium_%', 'Bid_%', 'Ask_%', 'BS_Prem_%', 'Max_Payout_x',
        'Implied_Prob_%', 'Hist_Win_%', 'Edge_%', 'Hist_ROI_%', 'N_Windows',
    ]
    dig_disp = dig_df[[c for c in dig_tbl_cols if c in dig_df.columns]].rename(columns={
        'Strike_Label': 'Strike',
        'Vol_%': 'Smile Vol (%)',
        'Premium_%': 'SABR Mid (%)',
        'Bid_%': 'Bid (%)',
        'Ask_%': 'Ask (%)',
        'BS_Prem_%': 'BS Prem (%)',
        'Max_Payout_x': 'Max Payout (x)',
        'Implied_Prob_%': 'RN Prob (%)',
        'Hist_Win_%': 'Hist Win (%)',
        'Edge_%': 'Edge (%)',
        'Hist_ROI_%': 'Hist ROI (%)',
        'N_Windows': 'Windows',
    })

    erko_grid = create_ag_grid(
        erko_disp,
        id='fxv-erko-matrix-ag-grid',
        title=f'{pair} {erko_tenor} {side} ERKO Strike × Barrier Table',
        height=320,
        page_size=12,
        floating_filter=True,
        csv_filename=f'{pair.lower()}_{erko_tenor.lower()}_{side.lower()}_erko_grid.csv',
        pnl_cols=('Hist ROI (%)',),
    )
    dig_grid = create_ag_grid(
        dig_disp,
        id='fxv-digital-matrix-ag-grid',
        title=f'{pair} {side} Digital Strike × Tenor Table',
        height=320,
        page_size=12,
        floating_filter=True,
        csv_filename=f'{pair.lower()}_{side.lower()}_digital_grid.csv',
        pnl_cols=('Edge (%)', 'Hist ROI (%)'),
    )

    ohlc_pct = grid_pack.get('ohlc_monitoring_pct')
    reg_sum = grid_pack.get('regime_summary') or 'All History'
    cats_list = grid_pack.get('catalysts_in_tenor') or []
    context_badges = [
        dbc.Badge(f'Regime: {reg_sum}', color='secondary', className='me-2'),
        dbc.Badge(
            f'Intraday OHLC Barrier Mon: {float(ohlc_pct):.0f}%' if ohlc_pct is not None else 'OHLC Mon: N/A',
            color='info' if (ohlc_pct or 0) >= 50 else 'warning',
            className='me-2',
        ),
    ]
    if cats_list:
        context_badges.append(dbc.Badge(f'Catalysts in {erko_tenor}: ' + ', '.join(cats_list[:4]), color='warning', text_color='dark', className='me-2'))
    context_strip = html.Div(context_badges, className='mb-2 d-flex flex-wrap align-items-center gap-1')

    return html.Div([
        dcc.Store(id='fxopt-cell-ticket-map', data={'erko': erko_cell_map, 'digital': dig_cell_map}),
        fxopt_handoff_bar,
        context_strip,
        kpi_cards,
        html.Small('Tip: Click any cell on either heatmap below to load that exact Strike / Barrier into the 1-click Backtest & Trade Tracker bar above.', className='text-muted d-block mb-2'),
        dbc.Row([
            dbc.Col(dcc.Graph(id='fxv-erko-grid-graph', figure=fig_erko), lg=6, md=12, className='mb-3'),
            dbc.Col(dcc.Graph(id='fxv-digital-grid-graph', figure=fig_dig), lg=6, md=12, className='mb-3'),
        ], className='g-3'),
        dbc.Tabs([
            dbc.Tab(erko_grid, label=f'ERKO Strike × Barrier Data ({len(erko_disp)})', tab_id='exotic-tbl-erko'),
            dbc.Tab(dig_grid, label=f'Digital Strike × Tenor Data ({len(dig_disp)})', tab_id='exotic-tbl-digital'),
        ], active_tab='exotic-tbl-erko', className='mt-2'),
    ])


from src.dash_app.components.idea_handoff_bar import register_idea_handoff_callbacks as _reg_fxopt_handoff
_reg_fxopt_handoff(app, 'fxopt')


@app.callback(
    Output('fxopt-handoff-ticket', 'data'),
    [
        Input('fxv-erko-grid-graph', 'clickData'),
        Input('fxv-digital-grid-graph', 'clickData'),
    ],
    State('fxopt-cell-ticket-map', 'data'),
    prevent_initial_call=True,
)
def select_exotic_cell_for_handoff(erko_click, dig_click, cell_map):
    """Clicking any ERKO or Digital heatmap cell loads its exact TradeTicket into the 1-click handoff bar."""
    if not isinstance(cell_map, dict):
        return dash.no_update
    ctx = dash.callback_context
    if not ctx.triggered:
        return dash.no_update
    trig = ctx.triggered[0]['prop_id'].split('.')[0]
    click = erko_click if trig == 'fxv-erko-grid-graph' else dig_click
    pts = (click or {}).get('points') or []
    if not pts:
        return dash.no_update
    pt = pts[0]
    x_val = str(pt.get('x') or '')
    y_val = str(pt.get('y') or '')
    bucket = 'erko' if trig == 'fxv-erko-grid-graph' else 'digital'
    mapping = cell_map.get(bucket) or {}
    # Heatmap axes: y = Strike_Label, x = Barrier_Label (ERKO) or Tenor (Digital)
    tk = mapping.get(f'{y_val}||{x_val}') or mapping.get(f'{x_val}||{y_val}')
    return tk if tk is not None else dash.no_update


@app.callback(
    [
        Output('fxv-tabs', 'active_tab', allow_duplicate=True),
        Output('fxv-bt-handoff-store', 'data', allow_duplicate=True),
    ],
    Input('url', 'search'),
    State('global-state', 'data'),
    prevent_initial_call='initial_duplicate',
)
def sync_fxv_tab_from_url_handoff(search, global_state):
    """Honor /fxvol?tab=tab-vol-backtest jumps and hydrate Vol Backtester from active TradeTicket."""
    from urllib.parse import parse_qs
    from src.core.trade_ticket import extract_active_ticket
    q = parse_qs(str(search or '').lstrip('?'))
    tab_req = (q.get('tab') or [None])[0]
    if not tab_req:
        return dash.no_update, dash.no_update
    tk = extract_active_ticket(global_state)
    prefill = tk.to_fx_vol_backtest_prefill() if (tk is not None and tab_req == 'tab-vol-backtest') else dash.no_update
    return str(tab_req), prefill


@app.callback(
    Output('fxv-exotic-grid-output', 'children'),
    [
        Input('fxv-exotic-grid-pair', 'value'),
        Input('fxv-exotic-grid-side', 'value'),
        Input('fxv-exotic-grid-tenor', 'value'),
        Input('fxv-exotic-grid-lookback', 'value'),
        Input('fxv-exotic-grid-metric', 'value'),
        Input('fxv-exotic-grid-payout', 'value'),
        Input('fxv-exotic-grid-strike-step', 'value'),
        Input('fxv-exotic-grid-barrier-step', 'value'),
        Input('fxv-exotic-grid-regime', 'value'),
    ],
)
def update_exotics_strike_barrier_grids(
    pair,
    side,
    tenor_m,
    lookback_years,
    metric,
    payout_ccy='USD',
    strike_step_pct=0.5,
    barrier_step_pct=0.5,
    regime_filter='all',
):
    if not pair:
        return dash.no_update
    try:
        s_step = 0.5 if strike_step_pct in (None, '') else float(strike_step_pct)
        b_step = 0.5 if barrier_step_pct in (None, '') else float(barrier_step_pct)
        pack = _cached_exotics_grids(
            str(pair),
            str(side or 'CALL'),
            int(tenor_m or 3),
            int(lookback_years or 3),
            str(payout_ccy or 'USD'),
            s_step,
            b_step,
            str(regime_filter or 'all'),
        )
        return _build_exotics_grid_views(pack, metric=metric or 'max_payout_x')
    except Exception as exc:
        return dbc.Alert(
            f'Digital & ERKO Strike × Barrier grid unavailable for {pair}: {exc}',
            color='warning',
            className='my-2',
        )


@app.callback(
    Output('fxv-smile-refresh-status', 'children'),
    Input('fxv-smile-refresh-btn', 'n_clicks'),
    prevent_initial_call=True,
)
def refresh_live_fx_smile_callback(n_clicks):
    if not n_clicks:
        return dash.no_update
    try:
        from src.pricing.fx_exotics_grid_engine import refresh_live_fx_smiles
        res = refresh_live_fx_smiles()
        _OPTIONS_SCAN_CACHE.clear()
        _VANILLA_SPREADS_CACHE.clear()
        if cache is not None:
            try:
                cache.clear()
            except Exception:
                pass
        return dbc.Badge(
            f"Synced {res['rows_upserted']} live 5-pillar quotes ({res['pairs_count']} pairs) at {res['timestamp']}",
            color='success',
            className='ms-1',
        )
    except Exception as exc:
        return dbc.Badge(f'Smile sync failed: {exc}', color='danger', className='ms-1')


def _cached_touch_dnt_impl(pair: str, direction: str, tenor_m: int, lookback_years: int, payout_ccy: str = 'BASE', regime_filter: str = 'all'):
    from src.pricing.fx_exotics_grid_engine import compute_touch_dnt_grids
    return compute_touch_dnt_grids(
        pair,
        direction=direction,
        dnt_tenor_months=int(tenor_m),
        lookback_years=int(lookback_years),
        payout_ccy=str(payout_ccy or 'BASE'),
        regime_filter=str(regime_filter or 'all'),
    )


_cached_touch_dnt = cache.memoize(timeout=300)(_cached_touch_dnt_impl) if cache is not None else _cached_touch_dnt_impl


def _build_touch_dnt_views(pack: dict, metric: str = 'max_payout_x'):
    pair = str(pack['pair'])
    side = str(pack['direction'])
    dnt_tenor = str(pack['dnt_tenor'])
    lb = int(pack['lookback_years'])
    pay_ccy = str(pack['payout_ccy'])
    touch_df = pack['touch_df']
    dnt_df = pack['dnt_df']
    m_key = str(metric or 'max_payout_x')

    def _snum(v):
        if v is None or pd.isna(v):
            return None
        fv = float(v)
        return fv if math.isfinite(fv) else None

    # 1. One-Touch Barrier × Tenor Heatmap
    b_labels = list(pack['touch_barrier_labels'])
    t_labels = list(pack['touch_tenor_labels'])
    t_map = {(r['Barrier_Label'], r['Tenor']): r for _, r in touch_df.iterrows()} if not touch_df.empty else {}

    ot_meta = {
        'max_payout_x': ('One-Touch Max Payout (x)', 'Viridis', 'x', None),
        'premium_pct': ('One-Touch Premium (% Payout)', 'YlOrRd', '%', None),
        'hist_prob': ('Hist. OHLC Touch Rate (%)', 'YlGn', '%', None),
        'edge_pct': ('OT Discounted Edge (PV Touch − Mid, %)', 'RdYlGn', '%', 0.0),
        'long_edge': ('OT Net Long Edge (PV Touch − Ask, %)', 'RdYlGn', '%', 0.0),
        'short_edge': ('OT Net Short Edge (Bid − PV Touch, %)', 'RdYlGn', '%', 0.0),
        'roi_pct': ('OT Historical ROI (%)', 'RdYlGn', '%', 0.0),
    }
    ot_ttl, ot_cs, ot_unit, ot_mid = ot_meta.get(m_key, ot_meta['max_payout_x'])
    z_ot, txt_ot, hov_ot = [], [], []
    for bl in b_labels:
        zr, tr, hr = [], [], []
        for tl in t_labels:
            row = t_map.get((bl, tl))
            if row is None:
                zr.append(None); tr.append('—'); hr.append('N/A'); continue
            ot_p = _snum(row.get('OT_Prem_%'))
            nt_p = _snum(row.get('NT_Prem_%'))
            ot_x = _snum(row.get('OT_Payout_x'))
            ht = _snum(row.get('Hist_Touch_%'))
            ed = _snum(row.get('OT_Edge_%'))
            roi = _snum(row.get('OT_ROI_%'))
            nw = int(row.get('N_Windows', 0) or 0)
            ptxt = f'{ot_p:.1f}%' if ot_p is not None else 'N/A'
            xtxt = f'{min(ot_x, 99.9):.1f}x' if ot_x is not None else 'N/A'
            htxt = f'{ht:.0f}%' if ht is not None else 'N/A'
            if m_key == 'max_payout_x':
                zv = min(ot_x, 25.0) if ot_x is not None else None
                ct = f'<b>{xtxt}</b><br>{ptxt}'
            elif m_key == 'premium_pct':
                zv = ot_p; ct = f'<b>{ptxt}</b><br>T:{htxt}'
            elif m_key == 'hist_prob':
                zv = ht; ct = f'<b>{htxt}</b><br>{xtxt}'
            elif m_key == 'edge_pct':
                zv = max(-25.0, min(ed, 25.0)) if ed is not None else None
                ct = f'<b>{ed:+.1f}%</b><br>T:{htxt}' if ed is not None else 'N/A'
            elif m_key == 'long_edge':
                le = _snum(row.get('Long_Edge_%'))
                zv = max(-25.0, min(le, 25.0)) if le is not None else None
                ct = f'<b>{le:+.1f}%</b><br>T:{htxt}' if le is not None else 'N/A'
            elif m_key == 'short_edge':
                se = _snum(row.get('Short_Edge_%'))
                zv = max(-25.0, min(se, 25.0)) if se is not None else None
                ct = f'<b>{se:+.1f}%</b><br>T:{htxt}' if se is not None else 'N/A'
            else:
                zv = max(-100.0, min(roi, 200.0)) if roi is not None else None
                ct = f'<b>{roi:+.0f}%</b><br>{xtxt}' if roi is not None else 'N/A'
            zr.append(round(zv, 3) if zv is not None else None)
            tr.append(ct)
            hr.append(
                f'<b>{pair} {tl} {side} One-Touch ({pay_ccy} Pay)</b><br>'
                f'Barrier: {bl}<br>──────────<br>'
                f'One-Touch (TS-SLV): <b>{ptxt}</b> (Max: <b>{xtxt}</b>)<br>'
                f'No-Touch Parity: <b>{nt_p:.1f}%</b><br>'
                f'Hist. Path Touch ({lb}Y): <b>{ht:.1f}%</b> (N={nw})<br>'
                f'Edge: <b>{ed:+.1f}%</b> | Hist. ROI: <b>{roi:+.1f}%</b>'
                if all(v is not None for v in (nt_p, ht, ed, roi))
                else f'<b>{pair} {tl} One-Touch</b><br>Barrier: {bl}<br>OT: {ptxt}'
            )
        z_ot.append(zr); txt_ot.append(tr); hov_ot.append(hr)

    ot_kw = dict(
        z=z_ot, x=t_labels, y=b_labels, text=txt_ot, texttemplate='%{text}', textfont=dict(size=9),
        customdata=hov_ot, hovertemplate='%{customdata}<extra></extra>',
        colorscale=ot_cs, colorbar=dict(title=ot_unit), xgap=3, ygap=3,
    )
    if ot_mid is not None:
        ot_kw['zmid'] = ot_mid
    fig_ot = go.Figure(data=go.Heatmap(**ot_kw))
    fig_ot.update_layout(
        title=f'{pair} {side} One-Touch ({pay_ccy} Pay) — {ot_ttl}',
        xaxis_title='Tenor', yaxis_title='Touch Barrier', yaxis=dict(autorange='reversed'),
        height=420,
    )
    fig_ot = apply_plotly_theme(fig_ot, collapse_weekends=False)
    fig_ot.update_layout(
        margin=dict(l=145, r=30, t=60, b=50),
        title=dict(font=dict(size=13), x=0.01, xanchor='left'),
    )

    # 2. DNT Lower × Upper Corridor Heatmap
    l_labels = list(pack['dnt_lower_labels'])
    u_labels = list(pack['dnt_upper_labels'])
    d_map = {(r['Lower_Label'], r['Upper_Label']): r for _, r in dnt_df.iterrows()} if not dnt_df.empty else {}
    dnt_meta = {
        'max_payout_x': ('DNT Max Payout (x)', 'Viridis', 'x', None),
        'premium_pct': ('DNT Premium (% Payout)', 'YlOrRd', '%', None),
        'hist_prob': ('Hist. OHLC DNT Survival (%)', 'YlGn', '%', None),
        'edge_pct': ('DNT Discounted Edge (PV Surv − Mid, %)', 'RdYlGn', '%', 0.0),
        'long_edge': ('DNT Net Long Edge (PV Surv − Ask, %)', 'RdYlGn', '%', 0.0),
        'short_edge': ('DNT Net Short Edge (Bid − PV Surv, %)', 'RdYlGn', '%', 0.0),
        'roi_pct': ('DNT Historical ROI (%)', 'RdYlGn', '%', 0.0),
    }
    d_ttl, d_cs, d_unit, d_mid = dnt_meta.get(m_key, dnt_meta['max_payout_x'])
    z_d, txt_d, hov_d = [], [], []
    for ll in l_labels:
        zr, tr, hr = [], [], []
        for ul in u_labels:
            row = d_map.get((ll, ul))
            if row is None:
                zr.append(None); tr.append('—'); hr.append('N/A'); continue
            dp = _snum(row.get('DNT_Prem_%'))
            dx = _snum(row.get('Max_Payout_x'))
            hs = _snum(row.get('Hist_DNT_Surv_%'))
            ed = _snum(row.get('Edge_%'))
            roi = _snum(row.get('Hist_ROI_%'))
            wid = _snum(row.get('Width_%'))
            nw = int(row.get('N_Windows', 0) or 0)
            ptxt = f'{dp:.1f}%' if dp is not None else 'N/A'
            xtxt = f'{min(dx, 99.9):.1f}x' if dx is not None else 'N/A'
            stxt = f'{hs:.0f}%' if hs is not None else 'N/A'
            if m_key == 'max_payout_x':
                zv = min(dx, 20.0) if dx is not None else None
                ct = f'<b>{xtxt}</b><br>{ptxt}'
            elif m_key == 'premium_pct':
                zv = dp; ct = f'<b>{ptxt}</b><br>S:{stxt}'
            elif m_key == 'hist_prob':
                zv = hs; ct = f'<b>{stxt}</b><br>{xtxt}'
            elif m_key == 'edge_pct':
                zv = max(-25.0, min(ed, 25.0)) if ed is not None else None
                ct = f'<b>{ed:+.1f}%</b><br>S:{stxt}' if ed is not None else 'N/A'
            elif m_key == 'long_edge':
                le = _snum(row.get('Long_Edge_%'))
                zv = max(-25.0, min(le, 25.0)) if le is not None else None
                ct = f'<b>{le:+.1f}%</b><br>S:{stxt}' if le is not None else 'N/A'
            elif m_key == 'short_edge':
                se = _snum(row.get('Short_Edge_%'))
                zv = max(-25.0, min(se, 25.0)) if se is not None else None
                ct = f'<b>{se:+.1f}%</b><br>S:{stxt}' if se is not None else 'N/A'
            else:
                zv = max(-100.0, min(roi, 200.0)) if roi is not None else None
                ct = f'<b>{roi:+.0f}%</b><br>{xtxt}' if roi is not None else 'N/A'
            zr.append(round(zv, 3) if zv is not None else None)
            tr.append(ct)
            hr.append(
                f'<b>{pair} {dnt_tenor} Double No-Touch ({pay_ccy} Pay)</b><br>'
                f'Range: {ll} to {ul} (Width {wid:.1f}%)<br>──────────<br>'
                f'DNT Prem (VV): <b>{ptxt}</b> (Max Payout: <b>{xtxt}</b>)<br>'
                f'Hist. Range Survival ({lb}Y): <b>{hs:.1f}%</b> (N={nw})<br>'
                f'Edge: <b>{ed:+.1f}%</b> | Hist. ROI: <b>{roi:+.1f}%</b>'
                if all(v is not None for v in (wid, hs, ed, roi))
                else f'<b>{pair} {dnt_tenor} DNT</b><br>{ll} to {ul}<br>Prem: {ptxt}'
            )
        z_d.append(zr); txt_d.append(tr); hov_d.append(hr)

    d_kw = dict(
        z=z_d, x=u_labels, y=l_labels, text=txt_d, texttemplate='%{text}', textfont=dict(size=9),
        customdata=hov_d, hovertemplate='%{customdata}<extra></extra>',
        colorscale=d_cs, colorbar=dict(title=d_unit), xgap=3, ygap=3,
    )
    if d_mid is not None:
        d_kw['zmid'] = d_mid
    fig_dnt = go.Figure(data=go.Heatmap(**d_kw))
    fig_dnt.update_layout(
        title=f'{pair} {dnt_tenor} DNT Corridor (Lower × Upper KO) — {d_ttl}',
        xaxis_title='Upper Knock-Out Barrier', yaxis_title='Lower Knock-Out Barrier',
        yaxis=dict(autorange='reversed'), height=420,
    )
    fig_dnt = apply_plotly_theme(fig_dnt, collapse_weekends=False)
    fig_dnt.update_layout(
        margin=dict(l=145, r=30, t=60, b=50),
        title=dict(font=dict(size=13), x=0.01, xanchor='left'),
    )

    # KPI cards
    top_ot_str, top_ot_sub = 'N/A', ''
    if not touch_df.empty and touch_df['OT_Edge_%'].notna().any():
        r_ot = touch_df.dropna(subset=['OT_Edge_%']).sort_values('OT_Edge_%', ascending=False).iloc[0]
        top_ot_str = f"{float(r_ot['OT_Edge_%']):+.1f}% Edge ({float(r_ot['OT_Payout_x']):.1f}x)"
        top_ot_sub = f"{r_ot['Tenor']} {r_ot['OTM_%']:g}% · Touch {float(r_ot['Hist_Touch_%']):.1f}% vs {float(r_ot['OT_Prem_%']):.1f}%"

    top_dnt_str, top_dnt_sub = 'N/A', ''
    if not dnt_df.empty and dnt_df['Edge_%'].notna().any():
        r_d = dnt_df.dropna(subset=['Edge_%']).sort_values('Edge_%', ascending=False).iloc[0]
        top_dnt_str = f"{float(r_d['Edge_%']):+.1f}% Edge ({float(r_d['Max_Payout_x']):.1f}x)"
        top_dnt_sub = f"-{r_d['Lower_OTM_%']:g}% / +{r_d['Upper_OTM_%']:g}% · Surv {float(r_d['Hist_DNT_Surv_%']):.1f}% vs {float(r_d['DNT_Prem_%']):.1f}%"

    from src.dash_app.components.ag_grid import create_ag_grid
    ot_grid = create_ag_grid(
        touch_df[['Barrier_Label', 'Tenor', 'OT_Prem_%', 'NT_Prem_%', 'OT_Payout_x', 'Hist_Touch_%', 'OT_Edge_%', 'OT_ROI_%', 'N_Windows']],
        id='fxv-ot-matrix-ag-grid',
        title=f'{pair} {side} One-Touch / No-Touch Table',
        height=300, page_size=10, floating_filter=True,
        csv_filename=f'{pair.lower()}_one_touch_grid.csv',
        pnl_cols=('OT_Edge_%', 'OT_ROI_%'),
    )
    dnt_grid = create_ag_grid(
        dnt_df[['Lower_Label', 'Upper_Label', 'Width_%', 'DNT_Prem_%', 'Max_Payout_x', 'Hist_DNT_Surv_%', 'Edge_%', 'Hist_ROI_%', 'N_Windows']],
        id='fxv-dnt-matrix-ag-grid',
        title=f'{pair} {dnt_tenor} DNT Corridor Table',
        height=300, page_size=10, floating_filter=True,
        csv_filename=f'{pair.lower()}_{dnt_tenor.lower()}_dnt_grid.csv',
        pnl_cols=('Edge_%', 'Hist_ROI_%'),
    )
    return html.Div([
        dbc.Row([
            dbc.Col(dbc.Card(dbc.CardBody([
                html.Small(f'{pair} SPOT, {dnt_tenor} SMILE & CARRY', className='text-muted d-block'),
                html.H5(f"{pack['spot_fmt']} | ATM {pack['atm_vol_pct']:.2f}%", className='text-info mb-0'),
                html.Small(f"25RR {pack['rr25_pct']:+.2f}% · Carry {pack['carry_pct']:+.2f}% · Payout {pay_ccy}", className='text-muted'),
            ]), color='dark', inverse=True, className='h-100'), md=4, sm=12),
            dbc.Col(dbc.Card(dbc.CardBody([
                html.Small(f'TOP ONE-TOUCH EDGE ({lb}Y)', className='text-muted d-block'),
                html.H5(top_ot_str, className='text-warning mb-0'),
                html.Small(top_ot_sub, className='text-muted'),
            ]), color='dark', inverse=True, className='h-100'), md=4, sm=6),
            dbc.Col(dbc.Card(dbc.CardBody([
                html.Small(f'TOP {dnt_tenor} DNT CORRIDOR EDGE ({lb}Y)', className='text-muted d-block'),
                html.H5(top_dnt_str, className='text-success mb-0'),
                html.Small(top_dnt_sub, className='text-muted'),
            ]), color='dark', inverse=True, className='h-100'), md=4, sm=6),
        ], className='mb-3 g-2'),
        dbc.Row([
            dbc.Col(dcc.Graph(id='fxv-ot-grid-graph', figure=fig_ot), lg=6, md=12, className='mb-3'),
            dbc.Col(dcc.Graph(id='fxv-dnt-grid-graph', figure=fig_dnt), lg=6, md=12, className='mb-3'),
        ], className='g-3'),
        dbc.Tabs([
            dbc.Tab(ot_grid, label=f'One-Touch / No-Touch ({len(touch_df)})', tab_id='touch-tbl-ot'),
            dbc.Tab(dnt_grid, label=f'DNT Corridors ({len(dnt_df)})', tab_id='touch-tbl-dnt'),
        ], active_tab='touch-tbl-ot', className='mt-2'),
    ])


@app.callback(
    Output('fxv-touch-dnt-output', 'children'),
    [
        Input('fxv-exotics-suite-tabs', 'active_tab'),
        Input('fxv-touch-pair', 'value'),
        Input('fxv-touch-dir', 'value'),
        Input('fxv-touch-tenor', 'value'),
        Input('fxv-touch-lookback', 'value'),
        Input('fxv-touch-payout', 'value'),
        Input('fxv-touch-metric', 'value'),
        Input('fxv-touch-regime', 'value'),
    ],
)
def update_touch_dnt_grids_callback(active_suite_tab, pair, direction, tenor_m, lookback_years, payout_ccy, metric, regime_filter='all'):
    if active_suite_tab != 'fxv-suite-touch-dnt' or not pair:
        return dash.no_update
    try:
        pack = _cached_touch_dnt(
            str(pair),
            str(direction or 'UP'),
            int(tenor_m or 3),
            int(lookback_years or 3),
            str(payout_ccy or 'BASE'),
            str(regime_filter or 'all'),
        )
        return _build_touch_dnt_views(pack, metric=metric or 'max_payout_x')
    except Exception as exc:
        return dbc.Alert(f'One-Touch / DNT grid unavailable for {pair}: {exc}', color='warning', className='my-2')


_VANILLA_SPREADS_CACHE: dict = {}
_VANILLA_SPREADS_TTL_SEC = 300.0


def _cached_vanilla_spreads(
    pair: str,
    tenor_m: int,
    lookback_years: int,
    strike_step_pct: float = 0.5,
    cap_step_pct: float = 0.5,
    regime_filter: str = 'all',
):
    import time as _t
    from src.pricing.fx_exotics_grid_engine import compute_vanilla_spread_grids
    key = (str(pair), int(tenor_m), int(lookback_years), float(strike_step_pct), float(cap_step_pct), str(regime_filter))
    now = _t.monotonic()
    hit = _VANILLA_SPREADS_CACHE.get(key)
    if hit is not None and (now - hit[0]) < _VANILLA_SPREADS_TTL_SEC:
        return hit[1]
    pack = compute_vanilla_spread_grids(
        pair,
        tenor_months=int(tenor_m),
        lookback_years=int(lookback_years),
        strike_step_pct=float(strike_step_pct),
        cap_step_pct=float(cap_step_pct),
        regime_filter=str(regime_filter or 'all'),
    )
    _VANILLA_SPREADS_CACHE[key] = (now, pack)
    return pack


def _build_vanilla_spread_views(pack: dict, metric: str = 'max_payout_x'):
    """Render side-by-side Vanilla Call Spread & Put Spread heatmaps, KPI cards, handoff bar, and AG Grids."""
    pair = str(pack['pair'])
    tenor = str(pack['tenor'])
    lb = int(pack['lookback_years'])
    call_df = pack['call_spread_df']
    put_df = pack['put_spread_df']
    m_key = str(metric or 'max_payout_x')

    def _snum(v):
        if v is None or pd.isna(v):
            return None
        fv = float(v)
        return fv if math.isfinite(fv) else None

    spread_meta = {
        'max_payout_x': ('Max Payout Multiple (x)', 'Viridis', 'x', None),
        'premium_pct': ('Spread Premium (% Notional)', 'YlOrRd', '%', None),
        'discount_pct': ('Discount vs Outright Vanilla (%)', 'Blues', '%', None),
        'prob_profit_pct': ('Hist. Prob of Profit (%)', 'YlGn', '%', None),
        'max_pay_hit_pct': ('Hist. Max Payout Hit (%)', 'Tealgrn', '%', None),
        'long_edge': ('Net Long Edge (Disc. Payoff − Ask, %)', 'RdYlGn', '%', 0.0),
        'short_edge': ('Net Short Edge (Bid − Disc. Payoff, %)', 'RdYlGn', '%', 0.0),
        'hist_roi_pct': ('Historical Realized ROI (%)', 'RdYlGn', '%', 0.0),
        'roll_1m_pct': ('Signed 1M Roll-Down (Neg = +Carry, %)', 'RdYlGn_r', '%', 0.0),
    }
    m_ttl, m_cs, m_unit, m_mid = spread_meta.get(m_key, spread_meta['max_payout_x'])

    def _build_heatmap(df_side: pd.DataFrame, k1_labels, k2_labels, side_lbl: str, graph_id: str):
        lmap = {(r['K1_Label'], r['K2_Label']): r for _, r in df_side.iterrows()} if (isinstance(df_side, pd.DataFrame) and not df_side.empty) else {}
        z_m, txt_m, hov_m = [], [], []
        for l1 in k1_labels:
            zr, tr, hr = [], [], []
            for l2 in k2_labels:
                row = lmap.get((l1, l2))
                if row is None:
                    zr.append(None)
                    tr.append('—')
                    hr.append(f'<b>{pair} {tenor} {side_lbl}</b><br>Invalid: Cap K2 must be further OTM than K1')
                    continue
                prem = _snum(row.get('Spread_%'))
                bid = _snum(row.get('Bid_%'))
                ask = _snum(row.get('Ask_%'))
                disc = _snum(row.get('Discount_%'))
                max_x = _snum(row.get('Max_Payout_x'))
                max_p = _snum(row.get('Max_Payout_%'))
                prob_p = _snum(row.get('Prob_Profit_%'))
                max_h = _snum(row.get('Max_Pay_Hit_%'))
                le = _snum(row.get('Long_Edge_%'))
                se = _snum(row.get('Short_Edge_%'))
                roi = _snum(row.get('Hist_ROI_%'))
                roll_m = _snum(row.get('Roll_1M_%'))
                avg_p = _snum(row.get('Avg_Payoff_%'))
                be_s = str(row.get('Breakeven_Fmt') or 'N/A')
                nw = int(row.get('N_Windows', 0) or 0)

                x_s = f'{min(max_x, 99.9):.1f}x' if max_x is not None else 'N/A'
                p_s = f'{prem:.2f}%' if prem is not None else 'N/A'
                pr_s = f'{prob_p:.0f}%' if prob_p is not None else 'N/A'

                if m_key == 'max_payout_x':
                    zv = min(max_x, 12.0) if max_x is not None else None
                    ct = f'<b>{x_s}</b><br>{p_s}'
                elif m_key == 'premium_pct':
                    zv = prem
                    ct = f'<b>{p_s}</b><br>P:{pr_s}'
                elif m_key == 'discount_pct':
                    zv = disc
                    ct = f'<b>-{disc:.0f}%</b><br>{x_s}' if disc is not None else 'N/A'
                elif m_key == 'prob_profit_pct':
                    zv = prob_p
                    ct = f'<b>{pr_s}</b><br>{x_s}'
                elif m_key == 'max_pay_hit_pct':
                    zv = max_h
                    mh_s = f'{max_h:.0f}%' if max_h is not None else 'N/A'
                    ct = f'<b>{mh_s}</b><br>{x_s}'
                elif m_key == 'long_edge':
                    zv = max(-1.5, min(le, 1.5)) if le is not None else None
                    ct = f'<b>{le:+.2f}%</b><br>{x_s}' if le is not None else 'N/A'
                elif m_key == 'short_edge':
                    zv = max(-1.5, min(se, 1.5)) if se is not None else None
                    ct = f'<b>{se:+.2f}%</b><br>{x_s}' if se is not None else 'N/A'
                elif m_key == 'roll_1m_pct':
                    zv = max(-40.0, min(roll_m, 40.0)) if roll_m is not None else None
                    ct = f'<b>{roll_m:+.0f}%</b><br>{p_s}' if roll_m is not None else 'N/A'
                else:
                    zv = max(-100.0, min(roi, 200.0)) if roi is not None else None
                    ct = f'<b>{roi:+.0f}%</b><br>{x_s}' if roi is not None else 'N/A'

                zr.append(round(zv, 3) if zv is not None else None)
                tr.append(ct)
                hr.append(
                    f'<b>{pair} {tenor} {side_lbl}</b><br>'
                    f'Long K1: {l1}<br>Short Cap K2: {l2}<br>──────────<br>'
                    f'Spread Mid: <b>{p_s}</b> (Bid {bid:.2f}% / Ask {ask:.2f}%)<br>'
                    f'Disc vs Outright Vanilla: <b>-{disc:.1f}%</b> | Breakeven: <b>{be_s}</b><br>'
                    f'Max Payout: <b>{max_p:.2f}%</b> ({x_s}) | 1M Roll: <b>{roll_m:+.1f}%</b><br>'
                    f'Prob Profit ({lb}Y): <b>{pr_s}</b> | Max Hit: <b>{max_h:.1f}%</b> (N={nw})<br>'
                    f'Disc. Avg Payoff: {avg_p:.3f}% | Long Edge: <b>{le:+.3f}%</b> | Short Edge: <b>{se:+.3f}%</b> | ROI: <b>{roi:+.1f}%</b>'
                    if all(v is not None for v in (bid, ask, disc, max_p, roll_m, max_h, avg_p, le, se, roi))
                    else f'<b>{pair} {tenor} {side_lbl}</b><br>{l1} / {l2}<br>Mid: {p_s}'
                )
            z_m.append(zr); txt_m.append(tr); hov_m.append(hr)

        kw = dict(
            z=z_m, x=k2_labels, y=k1_labels, text=txt_m, texttemplate='%{text}', textfont=dict(size=9),
            customdata=hov_m, hovertemplate='%{customdata}<extra></extra>',
            colorscale=m_cs, colorbar=dict(title=m_unit), xgap=3, ygap=3,
        )
        if m_mid is not None:
            kw['zmid'] = m_mid
        fig = go.Figure(data=go.Heatmap(**kw))
        fig.update_layout(
            title=f'{pair} {tenor} {side_lbl} — {m_ttl}',
            xaxis_title='Short Cap Strike K2 (Level & % OTM)',
            yaxis_title='Long Strike K1 (Level & % OTM)',
            yaxis=dict(autorange='reversed'),
            height=420,
        )
        fig = apply_plotly_theme(fig, collapse_weekends=False)
        fig.update_layout(
            margin=dict(l=145, r=30, t=60, b=50),
            title=dict(font=dict(size=13), x=0.01, xanchor='left'),
        )
        return dcc.Graph(id=graph_id, figure=fig)

    g_call = _build_heatmap(call_df, pack['call_k1_labels'], pack['call_k2_labels'], 'Call Spread', 'fxv-call-spread-grid-graph')
    g_put = _build_heatmap(put_df, pack['put_k1_labels'], pack['put_k2_labels'], 'Put Spread', 'fxv-put-spread-grid-graph')

    from src.core.trade_ticket import TradeTicket
    from src.dash_app.components.ag_grid import create_ag_grid
    from src.dash_app.components.idea_handoff_bar import build_idea_handoff_bar

    def _to_ticket(rd: dict, is_call: bool) -> dict:
        s_name = 'Call Spread' if is_call else 'Put Spread'
        tk = TradeTicket(
            symbol=f'{pair} Curncy',
            asset_class='fx',
            instrument_type='call_spread' if is_call else 'put_spread',
            direction='LONG' if is_call else 'SHORT',
            notional=10_000_000.0,
            entry_level=_snum(pack.get('spot')),
            horizon_days=int(pack.get('tenor_months', 3)) * 30,
            strategy=s_name,
            conviction=min(99.0, max(10.0, _snum(rd.get('Prob_Profit_%')) or 55.0)),
            source_tab='fxvol_vanilla_spreads',
            backtest_target='fx_vol',
            option_spec={
                'pair': pair,
                'side': 'CALL' if is_call else 'PUT',
                'structure': s_name,
                'tenor': tenor,
                'strike_label': str(rd.get('K1_Label') or ''),
                'barrier_label': str(rd.get('K2_Label') or ''),
                'strike_otm_pct': _snum(rd.get('K1_OTM_%')),
                'barrier_otm_pct': _snum(rd.get('K2_OTM_%')),
                'model_premium_pct': _snum(rd.get('Spread_%')),
                'max_payout_x': _snum(rd.get('Max_Payout_x')),
                'hist_survival_pct': _snum(rd.get('Prob_Profit_%')),
                'hist_roi_pct': _snum(rd.get('Hist_ROI_%')),
            },
            signal_snapshot={
                'premium_pct': _snum(rd.get('Spread_%')),
                'max_payout_x': _snum(rd.get('Max_Payout_x')),
                'prob_profit_pct': _snum(rd.get('Prob_Profit_%')),
                'hist_roi_pct': _snum(rd.get('Hist_ROI_%')),
            },
            rationale=f"{pair} {tenor} {s_name} ({rd.get('K1_Label')} / {rd.get('K2_Label')}) · Mid {rd.get('Spread_%')}% · Max {rd.get('Max_Payout_x')}x",
        )
        return tk.to_dict()

    cs_map, ps_map = {}, {}
    default_tk = None
    if isinstance(call_df, pd.DataFrame) and not call_df.empty:
        for _, r in call_df.iterrows():
            rd = r.to_dict()
            cs_map[f"{rd['K1_Label']}||{rd['K2_Label']}"] = _to_ticket(rd, True)
        default_tk = _to_ticket(call_df.sort_values('Max_Payout_x', ascending=False).iloc[0].to_dict(), True)
    if isinstance(put_df, pd.DataFrame) and not put_df.empty:
        for _, r in put_df.iterrows():
            rd = r.to_dict()
            ps_map[f"{rd['K1_Label']}||{rd['K2_Label']}"] = _to_ticket(rd, False)
        if default_tk is None:
            default_tk = _to_ticket(put_df.sort_values('Max_Payout_x', ascending=False).iloc[0].to_dict(), False)

    def _top_summary(df_s: pd.DataFrame, col: str, fmt: str):
        if not isinstance(df_s, pd.DataFrame) or df_s.empty or not df_s[col].notna().any():
            return 'N/A', ''
        r = df_s.dropna(subset=[col]).sort_values(col, ascending=False).iloc[0]
        return f"{float(r[col]):{fmt}}", f"K1 {r['K1_OTM_%']:g}% / K2 {r['K2_OTM_%']:g}% · {float(r['Spread_%']):.2f}% ({float(r['Max_Payout_x']):.1f}x)"

    cs_top_x, cs_top_sub = _top_summary(call_df, 'Max_Payout_x', '.1f')
    cs_top_roi, cs_roi_sub = _top_summary(call_df, 'Hist_ROI_%', '+.0f')
    ps_top_x, ps_top_sub = _top_summary(put_df, 'Max_Payout_x', '.1f')
    ps_top_roi, ps_roi_sub = _top_summary(put_df, 'Hist_ROI_%', '+.0f')

    badges = [
        dbc.Badge(f"Regime: {pack.get('regime_summary', 'All History')}", color='secondary', className='me-2'),
        dbc.Badge(f"25RR {pack['rr25_pct']:+.2f}% · 25BF {pack['bf25_pct']:.2f}% · Carry {pack['carry_pct']:+.2f}%", color='info', className='me-2'),
    ]
    cats = pack.get('catalysts_in_tenor') or []
    if cats:
        badges.append(dbc.Badge(f"Catalysts in {tenor}: " + ', '.join(cats[:4]), color='warning', text_color='dark', className='me-2'))

    kpi_row = dbc.Row([
        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small(f'TOP {tenor} CALL SPREAD MULTIPLE', className='text-muted d-block'),
            html.H5(f'{cs_top_x}x' if cs_top_x != 'N/A' else 'N/A', className='text-info mb-0'),
            html.Small(cs_top_sub, className='text-muted'),
        ]), color='dark', inverse=True, className='h-100'), md=3, sm=6),
        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small(f'PEAK CALL SPREAD ROI ({lb}Y)', className='text-muted d-block'),
            html.H5(f'{cs_top_roi}%' if cs_top_roi != 'N/A' else 'N/A', className='text-success mb-0'),
            html.Small(cs_roi_sub, className='text-muted'),
        ]), color='dark', inverse=True, className='h-100'), md=3, sm=6),
        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small(f'TOP {tenor} PUT SPREAD MULTIPLE', className='text-muted d-block'),
            html.H5(f'{ps_top_x}x' if ps_top_x != 'N/A' else 'N/A', className='text-warning mb-0'),
            html.Small(ps_top_sub, className='text-muted'),
        ]), color='dark', inverse=True, className='h-100'), md=3, sm=6),
        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small(f'PEAK PUT SPREAD ROI ({lb}Y)', className='text-muted d-block'),
            html.H5(f'{ps_top_roi}%' if ps_top_roi != 'N/A' else 'N/A', className='text-primary mb-0'),
            html.Small(ps_roi_sub, className='text-muted'),
        ]), color='dark', inverse=True, className='h-100'), md=3, sm=6),
    ], className='mb-3 g-2')

    tbl_cols = [
        'K1_Label', 'K2_Label', 'Spread_%', 'Bid_%', 'Ask_%', 'Discount_%',
        'Max_Payout_%', 'Max_Payout_x', 'Breakeven_Fmt', 'Roll_1M_%',
        'Prob_Profit_%', 'Max_Pay_Hit_%', 'Long_Edge_%', 'Short_Edge_%', 'Hist_ROI_%', 'N_Windows',
    ]
    ren = {
        'K1_Label': 'Long K1', 'K2_Label': 'Short Cap K2', 'Spread_%': 'Mid (%)',
        'Bid_%': 'Bid (%)', 'Ask_%': 'Ask (%)', 'Discount_%': 'Disc vs Van (%)',
        'Max_Payout_%': 'Max Pay (%)', 'Max_Payout_x': 'Max (x)', 'Breakeven_Fmt': 'Breakeven',
        'Roll_1M_%': '1M Roll (%)', 'Prob_Profit_%': 'Prob Profit (%)',
        'Max_Pay_Hit_%': 'Max Hit (%)', 'Long_Edge_%': 'Long Edge (%)',
        'Short_Edge_%': 'Short Edge (%)', 'Hist_ROI_%': 'Hist ROI (%)', 'N_Windows': 'Windows',
    }
    cs_disp = call_df[[c for c in tbl_cols if c in call_df.columns]].rename(columns=ren) if isinstance(call_df, pd.DataFrame) and not call_df.empty else pd.DataFrame()
    ps_disp = put_df[[c for c in tbl_cols if c in put_df.columns]].rename(columns=ren) if isinstance(put_df, pd.DataFrame) and not put_df.empty else pd.DataFrame()

    cs_grid = create_ag_grid(
        cs_disp, id='fxv-call-spread-ag-grid',
        title=f'{pair} {tenor} Vanilla Call Spread Data',
        height=320, page_size=12, floating_filter=True,
        csv_filename=f'{pair.lower()}_{tenor.lower()}_call_spreads.csv',
        pnl_cols=('Long Edge (%)', 'Short Edge (%)', 'Hist ROI (%)', '1M Roll (%)'),
    )
    ps_grid = create_ag_grid(
        ps_disp, id='fxv-put-spread-ag-grid',
        title=f'{pair} {tenor} Vanilla Put Spread Data',
        height=320, page_size=12, floating_filter=True,
        csv_filename=f'{pair.lower()}_{tenor.lower()}_put_spreads.csv',
        pnl_cols=('Long Edge (%)', 'Short Edge (%)', 'Hist ROI (%)', '1M Roll (%)'),
    )

    return html.Div([
        dcc.Store(id='fxvspr-cell-ticket-map', data={'call': cs_map, 'put': ps_map}),
        build_idea_handoff_bar('fxvspr', initial_ticket=default_tk, backtest_btn_label='⚡ Jump to Vol Backtest', track_btn_label='📌 Track Idea'),
        html.Div(badges, className='mb-2 d-flex flex-wrap align-items-center gap-1'),
        kpi_row,
        html.Small('Tip: Click any Call Spread or Put Spread cell below to load that exact K1 / K2 spread into the 1-click Backtest & Trade Tracker bar.', className='text-muted d-block mb-2'),
        dbc.Row([
            dbc.Col(g_call, lg=6, md=12, className='mb-3'),
            dbc.Col(g_put, lg=6, md=12, className='mb-3'),
        ], className='g-3'),
        dbc.Tabs([
            dbc.Tab(cs_grid, label=f'Call Spread Data ({len(cs_disp)})', tab_id='vspr-tbl-call'),
            dbc.Tab(ps_grid, label=f'Put Spread Data ({len(ps_disp)})', tab_id='vspr-tbl-put'),
        ], active_tab='vspr-tbl-call', className='mt-2'),
    ])


from src.dash_app.components.idea_handoff_bar import register_idea_handoff_callbacks as _reg_fxvspr_handoff
_reg_fxvspr_handoff(app, 'fxvspr')


@app.callback(
    Output('fxvspr-handoff-ticket', 'data'),
    [
        Input('fxv-call-spread-grid-graph', 'clickData'),
        Input('fxv-put-spread-grid-graph', 'clickData'),
    ],
    State('fxvspr-cell-ticket-map', 'data'),
    prevent_initial_call=True,
)
def select_vanilla_spread_cell_for_handoff(cs_click, ps_click, cell_map):
    if not isinstance(cell_map, dict):
        return dash.no_update
    ctx = dash.callback_context
    if not ctx.triggered:
        return dash.no_update
    trig = ctx.triggered[0]['prop_id'].split('.')[0]
    click = cs_click if trig == 'fxv-call-spread-grid-graph' else ps_click
    pts = (click or {}).get('points') or []
    if not pts:
        return dash.no_update
    pt = pts[0]
    bucket = 'call' if trig == 'fxv-call-spread-grid-graph' else 'put'
    mapping = cell_map.get(bucket) or {}
    x_val, y_val = str(pt.get('x') or ''), str(pt.get('y') or '')
    return mapping.get(f'{y_val}||{x_val}') or mapping.get(f'{x_val}||{y_val}') or dash.no_update


@app.callback(
    Output('fxv-van-spread-output', 'children'),
    [
        Input('fxv-exotics-suite-tabs', 'active_tab'),
        Input('fxv-vspr-pair', 'value'),
        Input('fxv-vspr-tenor', 'value'),
        Input('fxv-vspr-lookback', 'value'),
        Input('fxv-vspr-regime', 'value'),
        Input('fxv-vspr-metric', 'value'),
        Input('fxv-vspr-k1-step', 'value'),
        Input('fxv-vspr-k2-step', 'value'),
    ],
)
def update_vanilla_spread_grids_callback(active_suite_tab, pair, tenor_m, lookback_years, regime_filter, metric, k1_step=0.5, k2_step=0.5):
    if active_suite_tab != 'fxv-suite-van-spreads' or not pair:
        return dash.no_update
    try:
        s1 = 0.5 if k1_step in (None, '') else float(k1_step)
        s2 = 0.5 if k2_step in (None, '') else float(k2_step)
        pack = _cached_vanilla_spreads(
            str(pair),
            int(tenor_m or 3),
            int(lookback_years or 3),
            s1,
            s2,
            str(regime_filter or 'all'),
        )
        return _build_vanilla_spread_views(pack, metric=metric or 'max_payout_x')
    except Exception as exc:
        return dbc.Alert(f'Vanilla Call / Put Spread grids unavailable for {pair}: {exc}', color='warning', className='my-2')


def _build_dual_digital_views(pack: dict):
    p1, p2 = pack['pair1'], pack['pair2']
    d1, d2 = pack['dir1'], pack['dir2']
    tenor = pack['tenor']
    ladder_df = pack['corr_ladder_df']
    jdf = pack['joint_grid_df']

    # 1. Correlation Ladder Chart
    fig_lad = go.Figure()
    fig_lad.add_trace(go.Scatter(
        x=ladder_df['Rho'], y=ladder_df['Dual_Prem_%'],
        mode='lines+markers', name='Dual Digital Mid (%)',
        line=dict(color='#38bdf8', width=2.5),
    ))
    fig_lad.add_hline(y=pack['indep_prem_%'], line_dash='dash', line_color='#94a3b8', annotation_text=f"Indep (ρ=0): {pack['indep_prem_%']:.2f}%")
    fig_lad.add_vline(x=pack['rho_used'], line_dash='dot', line_color='#f59e0b', annotation_text=f"Active ρ={pack['rho_used']:+.2f}")
    fig_lad.update_layout(
        title=f'{p1} {d1} ({pack["otm1_pct"]:g}%) × {p2} {d2} ({pack["otm2_pct"]:g}%) {tenor} — Correlation Ladder',
        xaxis_title='Spot Log-Return Correlation (ρ)',
        yaxis_title='Dual Digital Premium (% of USD Payout)',
        height=400, margin=dict(l=55, r=25, t=55, b=45),
    )
    fig_lad = apply_plotly_theme(fig_lad, collapse_weekends=False)

    # 2. 5×5 Strike1 × Strike2 Joint Payout Matrix Heatmap
    l1s, l2s = list(pack['labels1']), list(pack['labels2'])
    jmap = {(r['Strike1_Label'], r['Strike2_Label']): r for _, r in jdf.iterrows()} if not jdf.empty else {}
    z_m, txt_m, hov_m = [], [], []
    for l1 in l1s:
        zr, tr, hr = [], [], []
        for l2 in l2s:
            r = jmap.get((l1, l2))
            if r is None:
                zr.append(None); tr.append('—'); hr.append('N/A'); continue
            pr = float(r['Dual_Prem_%'])
            mx = float(r['Max_Payout_x'])
            hj = r.get('Hist_Joint_%')
            ed = r.get('Edge_%')
            htxt = f'{float(hj):.0f}%' if hj is not None and pd.notna(hj) else 'N/A'
            zr.append(round(min(mx, 40.0), 2))
            tr.append(f'<b>{min(mx, 99.9):.1f}x</b><br>{pr:.1f}% | H:{htxt}')
            hr.append(
                f'<b>{p1} {d1} × {p2} {d2} ({tenor} Dual Digital)</b><br>'
                f'{p1}: {l1}<br>{p2}: {l2}<br>──────────<br>'
                f'Dual Digital Mid (ρ={pack["rho_used"]:+.2f}): <b>{pr:.2f}%</b> (Max: <b>{mx:.1f}x</b>)<br>'
                f'Hist. Joint Hit ({pack["lookback_years"]}Y): <b>{htxt}</b>'
                + (f' | Edge: <b>{float(ed):+.1f}%</b>' if ed is not None and pd.notna(ed) else '')
            )
        z_m.append(zr); txt_m.append(tr); hov_m.append(hr)

    fig_mat = go.Figure(data=go.Heatmap(
        z=z_m, x=l2s, y=l1s, text=txt_m, texttemplate='%{text}', textfont=dict(size=10),
        customdata=hov_m, hovertemplate='%{customdata}<extra></extra>',
        colorscale='Viridis', colorbar=dict(title='Max (x)'), xgap=3, ygap=3,
    ))
    fig_mat.update_layout(
        title=f'{p1} × {p2} {tenor} Joint Max Payout Matrix (ρ = {pack["rho_used"]:+.2f})',
        xaxis_title=f'{p2} {d2} Strike', yaxis_title=f'{p1} {d1} Strike',
        yaxis=dict(autorange='reversed'), height=400, margin=dict(l=125, r=25, t=55, b=45),
    )
    fig_mat = apply_plotly_theme(fig_mat, collapse_weekends=False)

    hj_str = f"{pack['hist_joint_%']:.1f}% (Edge {pack['hist_edge_%']:+.1f}%)" if pack.get('hist_joint_%') is not None else 'N/A'
    from src.dash_app.components.ag_grid import create_ag_grid
    j_grid = create_ag_grid(
        jdf[['Strike1_Label', 'Strike2_Label', 'Dual_Prem_%', 'Max_Payout_x', 'Hist_Joint_%', 'Edge_%', 'Hist_ROI_%', 'N_Windows']],
        id='fxv-dual-dig-ag-grid',
        title=f'{p1} × {p2} {tenor} Dual Digital Matrix (USD Payout)',
        height=300, page_size=10, floating_filter=True,
        csv_filename=f'{p1.lower()}_{p2.lower()}_{tenor.lower()}_dual_digital.csv',
        pnl_cols=('Edge_%', 'Hist_ROI_%'),
    )
    return html.Div([
        dbc.Row([
            dbc.Col(dbc.Card(dbc.CardBody([
                html.Small(f'DUAL DIGITAL MID ({tenor} USD PAY)', className='text-muted d-block'),
                html.H5(f"{pack['dual_prem_%']:.2f}% ({pack['max_payout_x']:.1f}x)", className='text-info mb-0'),
                html.Small(f"{p1} {pack['strike1_fmt']} × {p2} {pack['strike2_fmt']}", className='text-muted'),
            ]), color='dark', inverse=True, className='h-100'), md=3, sm=6),
            dbc.Col(dbc.Card(dbc.CardBody([
                html.Small('STANDALONE LEGS vs INDEP.', className='text-muted d-block'),
                html.H5(f"{pack['leg1_prem_%']:.1f}% × {pack['leg2_prem_%']:.1f}%", className='text-light mb-0'),
                html.Small(f"Independent (ρ=0): {pack['indep_prem_%']:.2f}%", className='text-muted'),
            ]), color='dark', inverse=True, className='h-100'), md=3, sm=6),
            dbc.Col(dbc.Card(dbc.CardBody([
                html.Small('CORRELATION & CEGA (+0.10 ρ)', className='text-muted d-block'),
                html.H5(f"ρ {pack['rho_used']:+.2f} | Cega {pack['cega_per_10pct']:+.2f}%", className='text-warning mb-0'),
                html.Small(f"Hist 3M: {pack['rho_hist_3m']:+.2f} · 1Y: {pack['rho_hist_1y']:+.2f}", className='text-muted'),
            ]), color='dark', inverse=True, className='h-100'), md=3, sm=6),
            dbc.Col(dbc.Card(dbc.CardBody([
                html.Small(f'EMPIRICAL JOINT HIT ({pack["lookback_years"]}Y)', className='text-muted d-block'),
                html.H5(hj_str, className='text-success mb-0'),
                html.Small(f"ROI: {pack['hist_roi_%']:+.0f}% (N={pack['n_windows']})" if pack.get('hist_roi_%') is not None else '', className='text-muted'),
            ]), color='dark', inverse=True, className='h-100'), md=3, sm=6),
        ], className='mb-3 g-2'),
        dbc.Row([
            dbc.Col(dcc.Graph(id='fxv-dd-ladder-graph', figure=fig_lad), lg=6, md=12, className='mb-3'),
            dbc.Col(dcc.Graph(id='fxv-dd-matrix-graph', figure=fig_mat), lg=6, md=12, className='mb-3'),
        ], className='g-3'),
        j_grid,
    ])


@app.callback(
    Output('fxv-dual-digital-output', 'children'),
    [
        Input('fxv-exotics-suite-tabs', 'active_tab'),
        Input('fxv-dd-pair1', 'value'),
        Input('fxv-dd-dir1', 'value'),
        Input('fxv-dd-otm1', 'value'),
        Input('fxv-dd-pair2', 'value'),
        Input('fxv-dd-dir2', 'value'),
        Input('fxv-dd-otm2', 'value'),
        Input('fxv-dd-tenor', 'value'),
        Input('fxv-dd-corr-mode', 'value'),
        Input('fxv-dd-corr-val', 'value'),
    ],
)
def update_dual_digital_callback(active_suite_tab, p1, d1, o1, p2, d2, o2, tenor_m, corr_mode, corr_val):
    if active_suite_tab != 'fxv-suite-dual-dig' or not p1 or not p2:
        return dash.no_update
    try:
        from src.pricing.fx_dual_digital_pricer import compute_dual_digital_analysis
        override = float(corr_val) if (corr_mode == 'custom' and corr_val is not None) else None
        pack = compute_dual_digital_analysis(
            str(p1),
            str(p2),
            dir1=str(d1 or 'CALL'),
            dir2=str(d2 or 'PUT'),
            otm1_pct=float(o1 if o1 is not None else 2.0),
            otm2_pct=float(o2 if o2 is not None else 2.0),
            tenor_months=int(tenor_m or 3),
            lookback_years=3,
            corr_override=override,
        )
        if corr_mode == 'emp_3m':
            pack = compute_dual_digital_analysis(
                str(p1), str(p2),
                dir1=str(d1 or 'CALL'), dir2=str(d2 or 'PUT'),
                otm1_pct=float(o1 if o1 is not None else 2.0),
                otm2_pct=float(o2 if o2 is not None else 2.0),
                tenor_months=int(tenor_m or 3), lookback_years=3,
                corr_override=pack['rho_hist_3m'],
            )
        return _build_dual_digital_views(pack)
    except Exception as exc:
        return dbc.Alert(f'Dual Digital unavailable for {p1} × {p2}: {exc}', color='warning', className='my-2')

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

def _build_microstructure_interactive_figs(
    pair: str,
    full_df: pd.DataFrame,
    vwap_res: dict,
    *,
    vwap_24h: float,
    vwap_1w: float,
    poc_full: float,
    full_vp_df: pd.DataFrame | None,
    vwap_basis: str,
    vol_axis_label: str,
    lookback_days: int,
    show_bands: bool = True,
    sync_vp: bool = True,
    set_xrange: bool = True,
):
    """Build the interactive VWAP summary strip, Price+AVWAP chart, and synced Volume Profile chart."""
    avwap_df = vwap_res['avwap_df']
    active_vwap = float(vwap_res['active_vwap'])
    window_poc = float(vwap_res['window_poc'])
    spot_bps = float(vwap_res['spot_vs_vwap_bps'])
    spot_z = float(vwap_res['spot_zscore'])
    active_label = str(vwap_res['label'])
    win_start = pd.Timestamp(vwap_res['window_start'])
    win_end = pd.Timestamp(vwap_res['window_end'])
    anchor_ts = vwap_res.get('anchor_time')
    active_bars = int(vwap_res['bar_count'])

    # 1. Interactive VWAP Monitor Strip
    dev_color = 'text-success' if spot_bps >= 0 else 'text-danger'
    mode_badge_color = 'warning' if vwap_res.get('mode') == 'anchor' else ('info' if vwap_res.get('mode') == 'zoom' else 'primary')
    summary_strip = dbc.Card(
        dbc.CardBody([
            dbc.Row([
                dbc.Col([
                    dbc.Badge(active_label, color=mode_badge_color, className='me-2'),
                    dbc.Badge(f'{active_bars:,} bars', color='secondary', className='me-2'),
                    html.Small(
                        'Click any bar on the chart to anchor VWAP · Drag/zoom or use slider to resize window',
                        className='text-muted',
                    ),
                ], width=12, className='mb-2'),
                dbc.Col([
                    html.Small('ACTIVE MONITORED VWAP', className='text-muted d-block'),
                    html.H5(_format_fx_micro_price(pair, active_vwap), className='mb-0 text-info'),
                ], md=3, sm=6),
                dbc.Col([
                    html.Small('SPOT VS ACTIVE VWAP', className='text-muted d-block'),
                    html.H5(f'{spot_bps:+.1f} bps ({spot_z:+.2f}σ)', className=f'mb-0 {dev_color}'),
                ], md=3, sm=6),
                dbc.Col([
                    html.Small('ACTIVE WINDOW POC', className='text-muted d-block'),
                    html.H5(_format_fx_micro_price(pair, window_poc), className='mb-0 text-warning'),
                ], md=3, sm=6),
                dbc.Col([
                    html.Small('ACTIVE RANGE', className='text-muted d-block'),
                    html.Div(
                        f"{win_start.strftime('%m-%d %H:%M')} → {win_end.strftime('%m-%d %H:%M')}",
                        className='fw-semibold small mt-1',
                    ),
                ], md=3, sm=6),
            ], className='g-2 align-items-center'),
        ], className='py-2 px-3'),
        className='mb-3 border-info',
    )

    # 2. Interactive Price + Anchored/Window VWAP Chart with Range Slider & Bands
    px_clean = full_df.copy()
    px_clean['close_price'] = pd.to_numeric(px_clean['close_price'], errors='coerce').replace([np.inf, -np.inf], np.nan)
    px_clean = px_clean.dropna(subset=['close_price'])
    x_full = [pd.Timestamp(ts).isoformat() for ts in px_clean.index]
    y_full = px_clean['close_price'].astype(float).tolist()

    av_x = [pd.Timestamp(ts).isoformat() for ts in avwap_df.index]
    av_y = [float(v) for v in pd.to_numeric(avwap_df['vwap'], errors='coerce').ffill().bfill().tolist()]

    fig_px = go.Figure()
    if show_bands and len(av_x) >= 2:
        u2 = [float(v) for v in pd.to_numeric(avwap_df['upper_2s'], errors='coerce').ffill().bfill().tolist()]
        l2 = [float(v) for v in pd.to_numeric(avwap_df['lower_2s'], errors='coerce').ffill().bfill().tolist()]
        u1 = [float(v) for v in pd.to_numeric(avwap_df['upper_1s'], errors='coerce').ffill().bfill().tolist()]
        l1 = [float(v) for v in pd.to_numeric(avwap_df['lower_1s'], errors='coerce').ffill().bfill().tolist()]
        fig_px.add_trace(go.Scatter(
            x=av_x, y=u2, mode='lines', name='VWAP +2σ',
            line=dict(color='rgba(255, 190, 11, 0.45)', width=1, dash='dot'),
            hoverinfo='skip',
        ))
        fig_px.add_trace(go.Scatter(
            x=av_x, y=l2, mode='lines', name='VWAP -2σ',
            line=dict(color='rgba(255, 190, 11, 0.45)', width=1, dash='dot'),
            fill='tonexty', fillcolor='rgba(255, 190, 11, 0.05)',
            hoverinfo='skip',
        ))
        fig_px.add_trace(go.Scatter(
            x=av_x, y=u1, mode='lines', name='VWAP +1σ',
            line=dict(color='rgba(0, 229, 255, 0.50)', width=1, dash='dash'),
            hoverinfo='skip',
        ))
        fig_px.add_trace(go.Scatter(
            x=av_x, y=l1, mode='lines', name='VWAP -1σ',
            line=dict(color='rgba(0, 229, 255, 0.50)', width=1, dash='dash'),
            fill='tonexty', fillcolor='rgba(0, 229, 255, 0.10)',
            hoverinfo='skip',
        ))

    fig_px.add_trace(go.Scatter(
        x=x_full,
        y=y_full,
        mode='lines',
        name=f'{pair} Spot',
        line=dict(color='#cbd5e1', width=1.9),
        hovertemplate='%{x}<br>Spot: %{y:.4f}<extra></extra>',
    ))
    fig_px.add_trace(go.Scatter(
        x=av_x,
        y=av_y,
        mode='lines',
        name=f'Active VWAP ({_format_fx_micro_price(pair, active_vwap)})',
        line=dict(color='#00e5ff', width=2.6),
        hovertemplate='%{x}<br>VWAP: %{y:.4f}<extra></extra>',
    ))

    if anchor_ts is not None:
        a_iso = pd.Timestamp(anchor_ts).isoformat()
        fig_px.add_vline(x=a_iso, line_dash='solid', line_color='#ffbe0b', line_width=2)
        fig_px.add_annotation(
            x=a_iso, y=1.0, yref='paper', text=f"Anchor {pd.Timestamp(anchor_ts).strftime('%m-%d %H:%M')}",
            showarrow=False, font=dict(color='#ffbe0b', size=11), bgcolor='rgba(15,23,42,0.85)',
            yanchor='top',
        )
    if math.isfinite(vwap_24h):
        fig_px.add_hline(y=vwap_24h, line_dash='dot', line_color='rgba(0,229,255,0.45)', annotation_text=f'24h ({_format_fx_micro_price(pair, vwap_24h)})', annotation_position='top left')
    if math.isfinite(vwap_1w):
        fig_px.add_hline(y=vwap_1w, line_dash='dot', line_color='rgba(255,190,11,0.55)', annotation_text=f'1W ({_format_fx_micro_price(pair, vwap_1w)})', annotation_position='bottom left')
    display_poc = window_poc if sync_vp else poc_full
    if math.isfinite(display_poc):
        fig_px.add_hline(y=display_poc, line_dash='dot', line_color='#ff1744', annotation_text=f'POC ({_format_fx_micro_price(pair, display_poc)})')

    xaxis_cfg = dict(
        title='Timestamp (Click bar to anchor VWAP · Drag/slider to change window)',
        rangeslider=dict(visible=True, thickness=0.07),
        rangeselector=dict(
            bgcolor='#1e293b',
            activecolor='#2563eb',
            font=dict(color='#e2e8f0', size=11),
            buttons=[
                dict(count=1, label='1D', step='day', stepmode='backward'),
                dict(count=3, label='3D', step='day', stepmode='backward'),
                dict(count=7, label='1W', step='day', stepmode='backward'),
                dict(count=14, label='2W', step='day', stepmode='backward'),
                dict(step='all', label='All'),
            ],
        ),
    )
    if set_xrange:
        xaxis_cfg['range'] = [win_start.isoformat(), win_end.isoformat()]

    fig_px.update_layout(
        title=f'{pair} Interactive Price & {active_label} ({vwap_basis})',
        xaxis=xaxis_cfg,
        yaxis_title=f'{pair} Spot Price',
        height=460,
        clickmode='event+select',
        legend=dict(orientation='h', yanchor='bottom', y=1.06, xanchor='right', x=1),
        margin=dict(l=55, r=25, t=80, b=40),
    )
    fig_px = apply_plotly_theme(fig_px)

    # 3. Volume Profile (Synced to active VWAP window or full lookback)
    vp_src = vwap_res['volume_profile'] if (sync_vp or full_vp_df is None) else full_vp_df
    vp_df = vp_src.copy()
    vp_df['bin_mid'] = pd.to_numeric(vp_df['bin_mid'], errors='coerce').replace([np.inf, -np.inf], np.nan)
    vp_df['volume'] = pd.to_numeric(vp_df['volume'], errors='coerce').replace([np.inf, -np.inf], np.nan)
    vp_df = vp_df.dropna(subset=['bin_mid', 'volume'])
    vp_title = (
        f'{pair} Volume Profile ({active_label} · {vwap_basis})'
        if sync_vp
        else f'{pair} Volume Profile (Full {lookback_days}D · {vwap_basis})'
    )
    fig_vp = go.Figure()
    fig_vp.add_trace(go.Bar(
        y=vp_df['bin_mid'].astype(float).tolist(),
        x=vp_df['volume'].astype(float).tolist(),
        orientation='h',
        marker_color='rgba(91, 122, 255, 0.65)',
        name='Volume Profile',
        hovertemplate='Price: %{y:.4f}<br>Volume: %{x:.2f}<extra></extra>',
    ))
    if math.isfinite(display_poc):
        fig_vp.add_hline(y=display_poc, line_dash='solid', line_color='#ff1744', annotation_text=f'POC ({_format_fx_micro_price(pair, display_poc)})')
    if math.isfinite(active_vwap):
        fig_vp.add_hline(y=active_vwap, line_dash='dash', line_color='#00e5ff', annotation_text=f'Active VWAP ({_format_fx_micro_price(pair, active_vwap)})')
    fig_vp.update_layout(
        title=vp_title,
        xaxis_title=f'Aggregated {vol_axis_label}',
        yaxis_title='Price Level',
        height=400,
    )
    fig_vp = apply_plotly_theme(fig_vp)

    return summary_strip, fig_px, fig_vp


@app.callback(
    Output('fxv-micro-results', 'children'),
    Input('fxv-micro-btn', 'n_clicks'),
    Input('fxv-micro-pair', 'value'),
    Input('fxv-micro-lb', 'value'),
    Input('fxv-micro-refresh-btn', 'n_clicks'),
)
def compute_microstructure(n_clicks, pair, lookback_days, refresh_clicks=None):
    if not pair:
        return dash.no_update
    try:
        from src.analytics.engines.fx_microstructure_engine import (
            compute_microstructure_analytics,
            compute_window_vwap_profile,
        )

        lb = int(lookback_days or 30)
        force_ref = False
        try:
            ctx_id = getattr(dash.ctx, 'triggered_id', None)
            if ctx_id == 'fxv-micro-refresh-btn':
                force_ref = True
        except Exception:
            force_ref = False
        try:
            df_min, source_name = _load_intraday_microstructure(pair, lb, force_refresh=force_ref)
        except TypeError:
            df_min, source_name = _load_intraday_microstructure(pair, lb)
        meta = dict(getattr(df_min, 'attrs', {}).get('microstructure_meta') or {})
        meta.setdefault('source_name', source_name)
        meta.setdefault('pair', pair)

        analytics = compute_microstructure_analytics(df_min, lookback_days=lb, meta=meta)

        volume_mode = str(analytics['volume_mode'])
        is_estimated = volume_mode != 'reported'
        vol_source_label = str(analytics['volume_source_label'])
        vol_axis_label = (
            'Estimated Volume Index (OHLC Activity, Mean=100)'
            if is_estimated
            else 'Reported Volume / Tick Count'
        )
        vwap_basis = 'Est. Vol' if is_estimated else 'Rep. Vol'
        symbol = str(analytics.get('symbol') or pair)
        data_source = str(analytics.get('data_source') or source_name)
        window_start = pd.Timestamp(analytics['window_start']).strftime('%Y-%m-%d %H:%M')
        window_end = pd.Timestamp(analytics['window_end']).strftime('%Y-%m-%d %H:%M')
        bar_count = int(analytics['bar_count'])
        interval_label = str(analytics.get('bar_interval_label') or 'intraday')
        stale_hours = float(analytics.get('stale_hours', 0.0))
        is_stale = bool(analytics.get('is_stale_or_weekend', False))

        current_spot = float(analytics['current_spot'])
        vwap_24h = float(analytics['vwap_24h'])
        vwap_1w = float(analytics['vwap_1w'])
        poc_price = float(analytics['poc_price'])
        peak_window = str(analytics['peak_liquidity_window'])
        peak_value = float(analytics['peak_liquidity_value'])

        # 1. Data Source & Volume Methodology Banner
        banner_badges = [
            dbc.Badge(
                'Estimated Volume (OHLC Proxy)' if is_estimated else 'Reported Volume',
                color='warning' if is_estimated else 'success',
                className='me-2',
            ),
            dbc.Badge(f'{symbol} · {bar_count:,} bars ({interval_label})', color='secondary', className='me-2'),
        ]
        if is_stale:
            banner_badges.append(
                dbc.Badge(f'Weekend / Stale Window ({stale_hours:.1f}h ago)', color='dark', className='border border-warning text-warning')
            )
        else:
            mins_ago = max(0, int(round(stale_hours * 60.0)))
            banner_badges.append(
                dbc.Badge(f'Live Intraday ({mins_ago}m ago)', color='success', className='me-2')
            )

        methodology_detail = (
            f'Volume Methodology: {vol_source_label}. '
            f'Window: {window_start} → {window_end} | Data Source: {data_source}.'
        )
        banner = dbc.Alert(
            [
                html.Div(banner_badges, className='mb-1'),
                html.Small(methodology_detail, className='d-block'),
            ],
            color='info',
            className='mb-3',
        )

        # 2. 5 Institutional KPI Cards
        kpi_specs = [
            ('CURRENT SPOT', _format_fx_micro_price(pair, current_spot), f'{symbol} latest bar'),
            ('24H VWAP', _format_fx_micro_price(pair, vwap_24h), f'24h {vwap_basis} weighted'),
            ('1W VWAP', _format_fx_micro_price(pair, vwap_1w), f'7d {vwap_basis} weighted'),
            ('POINT OF CONTROL (POC)', _format_fx_micro_price(pair, poc_price), f'Peak {vwap_basis} price bin'),
            ('PEAK ACTIVITY TIME', peak_window, f'Avg {peak_value:.1f} ({vwap_basis})'),
        ]
        metrics = dbc.Row(
            [
                dbc.Col(
                    dbc.Card(
                        dbc.CardBody([
                            html.Small(title, className='text-muted d-block'),
                            html.H4(val, className='mb-0 mt-1'),
                            html.Small(sub, className='text-muted'),
                        ]),
                        className='h-100',
                    ),
                    md=True,
                    sm=6,
                    className='mb-2',
                )
                for title, val, sub in kpi_specs
            ],
            className='mb-3 g-2',
        )

        # 3. Chart 1: Time-of-Day Activity Profile
        tod_df = analytics['tod_profile'].copy()
        tod_df['avg_volume'] = pd.to_numeric(tod_df['avg_volume'], errors='coerce').replace([np.inf, -np.inf], np.nan).fillna(0.0)
        tod_colors = ['#00e5ff' if t == peak_window else '#5b7aff' for t in tod_df['time_str']]
        fig_tod = go.Figure()
        fig_tod.add_trace(
            go.Bar(
                x=tod_df['time_str'].tolist(),
                y=tod_df['avg_volume'].astype(float).tolist(),
                marker_color=tod_colors,
                name='Avg Activity',
                hovertemplate='Time: %{x}<br>Activity: %{y:.2f}<extra></extra>',
            )
        )
        fig_tod.update_layout(
            title=f'{pair} Time-of-Day Activity Profile ({vol_source_label})',
            xaxis_title='Local Time (Weekday Bars)',
            yaxis_title=vol_axis_label,
            height=360,
        )
        fig_tod = apply_plotly_theme(fig_tod)

        # 4 & 5. Interactive VWAP Strip + Price/AVWAP Chart + Synced Volume Profile
        full_px_df = analytics.get('price_series_full', analytics['price_series_1w']).copy()
        vwap_res = compute_window_vwap_profile(full_px_df, preset='1W')
        summary_strip, fig_px, fig_vp = _build_microstructure_interactive_figs(
            pair,
            full_px_df,
            vwap_res,
            vwap_24h=vwap_24h,
            vwap_1w=vwap_1w,
            poc_full=poc_price,
            full_vp_df=analytics['volume_profile'],
            vwap_basis=vwap_basis,
            vol_axis_label=vol_axis_label,
            lookback_days=lb,
            show_bands=True,
            sync_vp=True,
            set_xrange=True,
        )

        # Compact in-memory store for instant (<30ms) interactive zoom/click-anchor/preset recomputation
        store_payload = {
            'pair': pair,
            'lb': lb,
            'vwap_basis': vwap_basis,
            'vol_axis_label': vol_axis_label,
            'vwap_24h': vwap_24h if math.isfinite(vwap_24h) else None,
            'vwap_1w': vwap_1w if math.isfinite(vwap_1w) else None,
            'poc_full': poc_price if math.isfinite(poc_price) else None,
            'ts': [pd.Timestamp(ts).isoformat() for ts in full_px_df.index],
            'px': [round(float(v), 6) for v in pd.to_numeric(full_px_df['close_price'], errors='coerce').fillna(0.0).tolist()],
            'vol': [round(float(v), 3) for v in pd.to_numeric(full_px_df['effective_volume'], errors='coerce').fillna(0.0).tolist()],
        }

        return html.Div([
            dcc.Store(id='fxv-micro-data-store', data=store_payload),
            banner,
            metrics,
            html.Div(id='fxv-micro-vwap-summary', children=summary_strip),
            dcc.Graph(id='fxv-micro-price-graph', figure=fig_px, className='mb-3'),
            html.Hr(),
            dcc.Graph(id='fxv-micro-vp-graph', figure=fig_vp, className='mb-3'),
            html.Hr(),
            dcc.Graph(id='fxv-micro-tod-graph', figure=fig_tod),
        ])
    except Exception as e:
        return dbc.Alert(
            f'Microstructure analysis is blocked: {e}. No modeled intraday prices or volumes were substituted.',
            color='danger',
        )


@app.callback(
    Output('fxv-micro-vwap-summary', 'children'),
    Output('fxv-micro-price-graph', 'figure'),
    Output('fxv-micro-vp-graph', 'figure'),
    Output('fxv-micro-anchor-store', 'data'),
    Input('fxv-micro-vwap-preset', 'value'),
    Input('fxv-micro-custom-hrs', 'value'),
    Input('fxv-micro-vwap-bands', 'value'),
    Input('fxv-micro-sync-vp', 'value'),
    Input('fxv-micro-price-graph', 'clickData'),
    Input('fxv-micro-price-graph', 'relayoutData'),
    Input('fxv-micro-reset-anchor-btn', 'n_clicks'),
    State('fxv-micro-data-store', 'data'),
    State('fxv-micro-anchor-store', 'data'),
    prevent_initial_call=True,
)
def update_microstructure_interactive_vwap(
    preset,
    custom_hrs,
    show_bands,
    sync_vp,
    click_data,
    relayout_data,
    reset_clicks,
    data_store,
    anchor_state,
):
    """Fast in-memory callback for interactive VWAP window zoom, click-to-anchor AVWAP, and preset switches."""
    if not data_store or not data_store.get('ts'):
        return dash.no_update, dash.no_update, dash.no_update, dash.no_update

    from src.analytics.engines.fx_microstructure_engine import (
        _compute_price_volume_profile,
        compute_window_vwap_profile,
    )

    state = dict(anchor_state or {'anchor_time': None, 'window_start': None, 'window_end': None, 'mode': 'preset'})
    trig = None
    try:
        trig = getattr(dash.ctx, 'triggered_id', None)
        if not trig and dash.ctx.triggered:
            trig = dash.ctx.triggered[0]['prop_id'].split('.')[0]
        trig_prop = dash.ctx.triggered[0]['prop_id'] if getattr(dash.ctx, 'triggered', None) else ''
    except Exception:
        trig_prop = ''

    # Determine new anchor / window bounds from user interaction
    win_start = state.get('window_start')
    win_end = state.get('window_end')
    anchor_time = state.get('anchor_time')
    set_xrange = True

    if trig_prop.endswith('.relayoutData'):
        rd = relayout_data or {}
        if 'xaxis.autorange' in rd and rd.get('xaxis.autorange'):
            win_start, win_end = None, None
            preset = 'FULL'
        elif 'xaxis.range[0]' in rd and 'xaxis.range[1]' in rd:
            r0, r1 = str(rd['xaxis.range[0]']), str(rd['xaxis.range[1]'])
            if r0 == state.get('window_start') and r1 == state.get('window_end'):
                return dash.no_update, dash.no_update, dash.no_update, dash.no_update
            win_start, win_end = r0, r1
        elif 'xaxis.range' in rd and isinstance(rd['xaxis.range'], (list, tuple)) and len(rd['xaxis.range']) == 2:
            r0, r1 = str(rd['xaxis.range'][0]), str(rd['xaxis.range'][1])
            if r0 == state.get('window_start') and r1 == state.get('window_end'):
                return dash.no_update, dash.no_update, dash.no_update, dash.no_update
            win_start, win_end = r0, r1
        else:
            return dash.no_update, dash.no_update, dash.no_update, dash.no_update
    elif trig_prop.endswith('.clickData'):
        pts = (click_data or {}).get('points') or []
        if not pts or not pts[0].get('x'):
            return dash.no_update, dash.no_update, dash.no_update, dash.no_update
        anchor_time = str(pts[0]['x'])
    elif trig in ('fxv-micro-vwap-preset', 'fxv-micro-custom-hrs', 'fxv-micro-reset-anchor-btn'):
        anchor_time = None
        win_start, win_end = None, None
    elif trig in ('fxv-micro-vwap-bands', 'fxv-micro-sync-vp'):
        pass

    full_df = pd.DataFrame(
        {
            'close_price': data_store['px'],
            'effective_volume': data_store['vol'],
        },
        index=pd.to_datetime(data_store['ts']),
    )

    vwap_res = compute_window_vwap_profile(
        full_df,
        preset=preset or '1W',
        custom_hours=custom_hrs,
        window_start=win_start,
        window_end=win_end,
        anchor_time=anchor_time,
    )

    full_vp_df = None
    if not bool(sync_vp):
        full_vp_df, _ = _compute_price_volume_profile(full_df['close_price'], full_df['effective_volume'], bins=50)

    summary_strip, fig_px, fig_vp = _build_microstructure_interactive_figs(
        str(data_store['pair']),
        full_df,
        vwap_res,
        vwap_24h=float(data_store['vwap_24h']) if data_store.get('vwap_24h') is not None else float('nan'),
        vwap_1w=float(data_store['vwap_1w']) if data_store.get('vwap_1w') is not None else float('nan'),
        poc_full=float(data_store['poc_full']) if data_store.get('poc_full') is not None else float('nan'),
        full_vp_df=full_vp_df,
        vwap_basis=str(data_store.get('vwap_basis', 'Rep. Vol')),
        vol_axis_label=str(data_store.get('vol_axis_label', 'Reported Volume / Tick Count')),
        lookback_days=int(data_store.get('lb', 30)),
        show_bands=bool(show_bands),
        sync_vp=bool(sync_vp),
        set_xrange=set_xrange,
    )

    new_state = {
        'anchor_time': pd.Timestamp(vwap_res['anchor_time']).isoformat() if vwap_res.get('anchor_time') is not None else None,
        'window_start': pd.Timestamp(vwap_res['window_start']).isoformat(),
        'window_end': pd.Timestamp(vwap_res['window_end']).isoformat(),
        'mode': vwap_res.get('mode', 'preset'),
    }
    return summary_strip, fig_px, fig_vp, new_state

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
register_bimodal_event_callbacks(app)


