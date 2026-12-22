from src.dash_app.components.perspective_grid import PerspectiveDataTable

def _default_commodity_curve_fig(commodity="WTI"):
    fig = go.Figure()
    fig.update_layout(
        title=f"{commodity} Futures Term Structure",
        xaxis_title="Contract Month",
        yaxis_title="Price ($/bbl)",
        template="plotly_dark",
        annotations=[
            dict(
                text="Loading live futures term structure from Unified DAO...",
                xref="paper",
                yref="paper",
                showarrow=False,
                font=dict(color="#a0aec0", size=13),
            )
        ]
    )
    return fig


def _safe_data(res):
    import pandas as pd
    if hasattr(res, 'require_usable'):
        return res.require_usable()
    if hasattr(res, 'data') and res.data is not None:
        return res.data
    return pd.DataFrame()

import dash
from dash import html, dcc, dash_table
from dash.dependencies import Input, Output, State
import dash_bootstrap_components as dbc
import pandas as pd
import numpy as np
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import datetime
from src.dash_app.app import app, cache

@cache.memoize(timeout=300)
def cached_get_futures_curve(commodity):
    pricer = FuturesCurvePricer()
    return pricer.get_futures_curve(commodity)

@cache.memoize(timeout=300)
def cached_get_spread_history(spread_type, lookback):
    pricer = CommoditySpreadPricer()
    return pricer.get_spread_history(spread_type, days=lookback)

@cache.memoize(timeout=300)
def cached_get_inventory_data(inv_com, inv_src):
    fundamentals = CommodityFundamentals()
    return fundamentals.get_inventory_data(inv_com, inv_src, weeks=104)

@cache.memoize(timeout=300)
def cached_get_macro_drivers():
    pricer = PreciousMetalsPricer()
    return pricer.get_macro_drivers(days=500)

@cache.memoize(timeout=300)
def cached_get_gold_bubble_monitor(lookback, window):
    from src.risk.gold_lppls_monitor import get_gold_bubble_monitor
    return get_gold_bubble_monitor(days=lookback, window=window)

@cache.memoize(timeout=300)
def cached_get_commodity_dislocations(lookback):
    from src.risk.commodity_dislocation_monitor import get_commodity_dislocations
    return get_commodity_dislocations(lookback=lookback)

@cache.memoize(timeout=300)
def cached_get_commodity_positioning():
    from src.risk.positioning_engine import PositioningEngine
    return PositioningEngine(lookback_years=3).get_commodity_positioning(lookback_days=1095)
from src.pricing.futures_curve import FuturesCurvePricer
from src.pricing.commodity_spreads import CommoditySpreadPricer
from src.data.commodity_fundamentals import CommodityFundamentals
from src.pricing.precious_metals import PreciousMetalsPricer
from src.dash_app.utils import apply_plotly_theme
from src.dash_app.components.commodity_overview_view import (
    build_commodity_overview_layout,
    register_commodity_overview_callbacks,
)

register_commodity_overview_callbacks(app)

def _warning_figure(message):
    figure = go.Figure()
    figure.add_annotation(text=message, x=0.5, y=0.5, xref='paper', yref='paper', showarrow=False, font={'color': '#ffb74d', 'size': 14})
    figure.update_layout(template='plotly_dark', height=300)
    return figure
def layout():
    return html.Div([
        dbc.Tabs([
            dbc.Tab(label='🌐 Market Overview', tab_id='tab-overview'),
            dbc.Tab(label='📈 Futures Curves', tab_id='tab-curves'),
            dbc.Tab(label='⚖️ Spreads & RV', tab_id='tab-spreads'),
            dbc.Tab(label='📊 Fundamentals', tab_id='tab-fundamentals'),
            dbc.Tab(label='✨ Precious Metals', tab_id='tab-precious'),
            dbc.Tab(label='\U0001fae7 Gold Bubble', tab_id='tab-bubble'),
            dbc.Tab(label='🧭 Dislocations', tab_id='tab-dislocations'),
            dbc.Tab(label='📑 CFTC COT Positioning', tab_id='tab-cot')
        ], id='commodity-tabs', active_tab='tab-overview'),
        dcc.Loading(
            html.Div(id='commodity-tab-content', className='mt-4', children=None),
            type="default"
        )
    ])


@app.callback(
    Output('commodity-tab-content', 'children'),
    [Input('commodity-tabs', 'active_tab')],
    prevent_initial_call=False
)
def render_commodity_content(active_tab):
    if active_tab == 'tab-overview':
        return build_commodity_overview_layout()
    if active_tab == 'tab-curves':
        return html.Div([
            html.H4('📈 Futures Curve Structure'),
            dbc.Row([
                dbc.Col([
                    html.Label('Select Commodity'),
                    dcc.Dropdown(
                        id='commodity-curves-select',
                        options=[{'label': c, 'value': c} for c in ['WTI', 'Brent', 'Gold', 'Silver', 'Copper', 'Natural Gas', 'Corn', 'Soybeans']],
                        value='WTI',
                        className='text-light mb-4',
                    ),
                    html.Div(id='commodity-curves-metrics'),
                    html.Div(id='commodity-curves-table', className='mt-3'),
                ], md=4),
                dbc.Col([
                    dcc.Graph(id='commodity-curves-chart', figure=_default_commodity_curve_fig('WTI')),
                ], md=8),
            ]),
        ])
    elif active_tab == 'tab-agriquant':
        return html.Div([html.H4('🌾 AgriQuant Agricultural Futures Monitor'), html.P('Live front-month futures pricing, realized volatility, momentum, and Z-score analytics from Unified DAO (satellite weather feed not connected under Strict Zero-Mock).', className='text-muted'), dbc.Row([dbc.Col([html.Label('Agricultural Commodity'), dcc.Dropdown(id='agri-select', options=[{'label': 'Corn (C 1 Index)', 'value': 'Corn'}, {'label': 'Soybeans (S 1 Index)', 'value': 'Soybeans'}, {'label': 'Wheat (W 1 Index)', 'value': 'Wheat'}, {'label': 'Coffee (KC1 Curncy)', 'value': 'Coffee'}, {'label': 'Cocoa (CC1 Curncy)', 'value': 'Cocoa'}, {'label': 'Sugar (SB1 Curncy)', 'value': 'Sugar'}], value='Corn', className='text-light mb-3'), dbc.Button('Refresh Futures Analytics', id='agri-btn', color='primary', className='w-100 mb-3')], md=4), dbc.Col([dcc.Loading(html.Div(id='agri-output'))], md=8)])])
    elif active_tab == 'tab-spreads':
        return html.Div([html.H4('⚖️ Commodity Spreads & Relative Value'), dbc.Row([dbc.Col([html.Label('Spread Type'), dcc.Dropdown(id='commodity-spreads-select', options=[{'label': c, 'value': c} for c in ['Crack', 'Crush', 'Spark', 'Au/Ag', 'Brent/WTI']], value='Crack', className='text-light mb-3'), html.Label('Lookback (Days)'), dcc.Slider(id='commodity-spreads-lookback', min=30, max=500, value=252, step=10, className='mb-4'), html.Div(id='commodity-spreads-metrics')], md=4), dbc.Col([dcc.Graph(id='commodity-spreads-chart')], md=8)])])
    elif active_tab == 'tab-fundamentals':
        return html.Div([
            html.H4('📊 Physical Fundamentals, Term Scarcity & Inventories'),
            dbc.Row([
                dbc.Col([
                    html.H5('Inventory Trends (EIA/DOE/LME)'),
                    html.Label('Commodity'),
                    dcc.Dropdown(id='commodity-fund-inv-select', options=[{'label': c, 'value': c} for c in ['WTI', 'Copper', 'Natural Gas']], value='WTI', className='text-light mb-3'),
                    dcc.Graph(id='commodity-fund-inv-chart')
                ], md=6),
                dbc.Col([
                    html.H5('Supply / Demand Balances'),
                    dbc.Row([
                        dbc.Col([html.Label('Commodity'), dcc.Dropdown(id='commodity-fund-bal-select', options=[{'label': c, 'value': c} for c in ['WTI', 'Brent', 'Copper', 'Corn']], value='WTI', className='text-light mb-3')], md=6),
                        dbc.Col([html.Label('Forecast Year'), dcc.Dropdown(id='commodity-fund-bal-year', options=[{'label': str(y), 'value': y} for y in [2023, 2024, 2025, 2026]], value=2024, className='text-light mb-3')], md=6),
                    ]),
                    html.Div(id='commodity-fund-bal-metrics', className='mb-3'),
                    dcc.Graph(id='commodity-fund-bal-chart')
                ], md=6)
            ]),
            html.Hr(),
            html.H5('Live Physical Scarcity & Convenience Yield Diagnostics (Futures + COT)'),
            html.P('Derived from canonical CME/ICE forward curves (backwardation = tight physical inventories) and CFTC Managed Money positioning.', className='text-muted small'),
            html.Div(id='commodity-fundamentals-proxy-section', children=_render_physical_scarcity_panel()),
        ])
    elif active_tab == 'tab-precious':
        return html.Div([html.H4('✨ Precious Metals Macro Model'), dbc.Button('Load / Refresh Data', id='commodity-precious-refresh', color='primary', className='mb-3'), html.Div(id='commodity-precious-content', children=update_precious_metals(1))])
    elif active_tab == 'tab-bubble':
        return html.Div([html.H4('\U0001fae7 Gold LPPLS Bubble Monitor'), html.P('BNP-inspired Phase 1 proxy: rolling acceleration, trend extension, and volatility-adjusted bubble confidence.', className='text-muted'), dbc.Row([dbc.Col([html.Label('History (days)'), dcc.Slider(id='commodity-bubble-history', min=252, max=1500, value=900, step=50, className='mb-3')], md=6), dbc.Col([html.Label('Bubble window'), dcc.Slider(id='commodity-bubble-window', min=63, max=252, value=126, step=10, className='mb-3')], md=6)]), html.Div(id='commodity-bubble-content')])
    elif active_tab == 'tab-dislocations':
        return html.Div([html.H4('🧭 Commodity Dislocation Monitor'), html.P('Latest relative-value z-scores across available gold, silver, copper, WTI, and Brent inputs.', className='text-muted'), html.Label('Z-score lookback'), dcc.Slider(id='commodity-dislocation-lookback', min=63, max=500, value=252, step=20, className='mb-4'), html.Div(id='commodity-dislocation-content')])
    elif active_tab == 'tab-cot':
        return html.Div([
            html.H4('📑 Commodity CFTC Disaggregated COT Positioning & Sentiment'),
            html.P('Managed Money Net Long Speculative Positioning across Energy & Metals (Gold, Silver, Crude Oil, Copper).', className='text-muted'),
            dbc.Row([
                dbc.Col([
                    html.Label('Select Commodity COT Contract'),
                    dcc.Dropdown(
                        id='commodity-cot-select',
                        options=[{'label': c, 'value': c} for c in ['Gold', 'Silver', 'Crude Oil', 'Copper']],
                        value='Gold',
                        clearable=False,
                        className='text-light mb-3',
                    ),
                ], md=4),
            ]),
            dcc.Loading(html.Div(id='commodity-cot-content', children=update_commodity_cot('Gold'))),
        ])


def _render_physical_scarcity_panel():
    from datetime import date, timedelta, datetime, timezone
    from src.data import unified_dao
    from src.data.access.types import AccessPolicy

    pricer = FuturesCurvePricer()
    try:
        cot_df, _ = cached_get_commodity_positioning()
    except Exception:
        cot_df = pd.DataFrame()
    cot_lookup = {
        r['Commodity'].upper(): r
        for r in (cot_df.to_dict('records') if not cot_df.empty else [])
    }

    rows = []
    for comm, cot_key, front_sym in [
        ('WTI', 'CRUDE OIL', 'CL1 Comdty'),
        ('Brent', 'CRUDE OIL', 'CO1 Comdty'),
        ('Gold', 'GOLD', 'GC1 Comdty'),
        ('Copper', 'COPPER', 'HG1 Comdty'),
        ('Silver', 'SILVER', 'SI1 Comdty'),
        ('Natural Gas', '', 'NG1 Comdty'),
    ]:
        cot_row = cot_lookup.get(cot_key, {})
        try:
            cdf = cached_get_futures_curve(comm)
            bd = pricer.calculate_roll_yield_breakdown(cdf)
            state = pricer.get_curve_state(cdf)
            rows.append({
                'Commodity': comm,
                'Front': bd['front_contract'],
                'Front Price': round(float(cdf.iloc[0]['Price']), 2),
                'Curve State': state,
                'M1 - M2 Spread': round(float(bd['prompt_spread']), 2),
                'Step Days': bd['step_days'],
                'Prompt Roll Ann (%)': round(float(bd['1M_roll_yield_ann']) * 100.0, 2),
                'Convenience Yield (%)': round(float(bd['estimated_convenience_yield']) * 100.0, 2),
                'COT 3Y Z': cot_row.get('3Y Z-Score', None),
                'As Of': cdf.attrs.get('asof_date', ''),
            })
        except Exception:
            # Front-month single contract fallback (e.g. SI1 / NG1 where M2..12 strips are not stored in DAO)
            try:
                from src.data.access.live_helpers import load_live_history
                res = load_live_history(
                    unified_dao,
                    symbols=(front_sym,),
                    start=date.today() - timedelta(days=30),
                    end=date.today(),
                    fields=('close_price',),
                )
                s = res.data[front_sym].dropna() if getattr(res, 'data', None) is not None and front_sym in res.data.columns else pd.Series(dtype=float)
                if not s.empty:
                    rows.append({
                        'Commodity': comm,
                        'Front': front_sym,
                        'Front Price': round(float(s.iloc[-1]), 2),
                        'Curve State': 'Spot / Front Only',
                        'M1 - M2 Spread': None,
                        'Step Days': None,
                        'Prompt Roll Ann (%)': None,
                        'Convenience Yield (%)': None,
                        'COT 3Y Z': cot_row.get('3Y Z-Score', None),
                        'As Of': str(s.index.max())[:10],
                    })
            except Exception:
                continue

    if not rows:
        return dbc.Alert('No canonical commodity futures strips available for scarcity analytics.', color='warning')

    df_p = pd.DataFrame(rows)
    return PerspectiveDataTable(
        id='commodity-fundamentals-scarcity-table',
        data=df_p.to_dict('records'),
        columns=[
            {'name': i, 'id': i, 'type': 'numeric', 'format': {'specifier': '.2f'}} if df_p[i].dtype in ['float64', 'float32'] else {'name': i, 'id': i}
            for i in df_p.columns
        ],
        style_table={'overflowX': 'auto'},
        style_header={'backgroundColor': '#222222', 'color': 'white', 'fontWeight': 'bold'},
        style_cell={'backgroundColor': '#111111', 'color': 'white', 'textAlign': 'left', 'padding': '7px'},
        style_data_conditional=[
            {'if': {'filter_query': '{Curve State} = "Backwardation"', 'column_id': 'Curve State'}, 'color': '#00c853', 'fontWeight': 'bold'},
            {'if': {'filter_query': '{Curve State} = "Contango"', 'column_id': 'Curve State'}, 'color': '#ffb300', 'fontWeight': 'bold'},
        ],
    )


_COT_PANEL_CACHE: dict[str, tuple[float, object]] = {}


@app.callback(
    Output('commodity-cot-content', 'children'),
    [Input('commodity-cot-select', 'value')],
    prevent_initial_call=True,
)
def update_commodity_cot(selected_comm='Gold'):
    import time as _t
    try:
        summary_df, hist_map = cached_get_commodity_positioning()
    except Exception as exc:
        return dbc.Alert(f'Commodity COT positioning unavailable: {exc}', color='danger')

    if summary_df is None or summary_df.empty:
        return dbc.Alert('DataStatus.UNAVAILABLE: No Commodity CFTC Disaggregated COT series available.', color='warning')

    comm_key = selected_comm if selected_comm in hist_map else next(iter(hist_map.keys()))
    now_ts = _t.monotonic()
    cached_panel = _COT_PANEL_CACHE.get(comm_key)
    if cached_panel and (now_ts - cached_panel[0]) < 300.0:
        return cached_panel[1]

    bar_colors = ['#ff5252' if abs(z) >= 2.0 else '#ffb300' if abs(z) >= 1.5 else '#38bdf8' for z in summary_df['3Y Z-Score']]
    bar_fig = go.Figure(go.Bar(
        x=summary_df['3Y Z-Score'],
        y=summary_df['Commodity'],
        orientation='h',
        marker_color=bar_colors,
        text=[f"{z:+.2f}σ ({sig})" for z, sig in zip(summary_df['3Y Z-Score'], summary_df['Crowding Signal'])],
        textposition='auto',
    ))
    bar_fig.add_vline(x=1.5, line_dash='dash', line_color='orange')
    bar_fig.add_vline(x=-1.5, line_dash='dash', line_color='orange')
    bar_fig.add_vline(x=0, line_color='grey')
    bar_fig.update_layout(
        title='CFTC Disaggregated COT — Managed Money 3Y Z-Score Crowding',
        xaxis_title='3-Year Z-Score (σ)',
        template='plotly_dark',
        height=320,
        margin=dict(l=85, r=25, t=45, b=40),
        plot_bgcolor='rgba(0,0,0,0)',
        paper_bgcolor='rgba(0,0,0,0)',
    )

    h_df = hist_map[comm_key]
    hist_fig = make_subplots(specs=[[{'secondary_y': True}]])
    hist_fig.add_trace(
        go.Bar(x=h_df.index, y=h_df['net_contracts'], name='Managed Money Net Long', marker_color='#38bdf8', opacity=0.55),
        secondary_y=False,
    )
    if 'price' in h_df.columns and h_df['price'].notna().any():
        hist_fig.add_trace(
            go.Scatter(x=h_df.index, y=h_df['price'], name=f'{comm_key} Price', line=dict(color='#ffbe0b', width=2.2)),
            secondary_y=True,
        )
    hist_fig.update_layout(
        title=f'{comm_key}: Managed Money Net Positioning vs Price',
        template='plotly_dark',
        height=340,
        hovermode='x unified',
        margin=dict(l=55, r=55, t=45, b=35),
        plot_bgcolor='rgba(0,0,0,0)',
        paper_bgcolor='rgba(0,0,0,0)',
        legend=dict(orientation='h', yanchor='bottom', y=1.02, xanchor='right', x=1),
    )

    cot_table = PerspectiveDataTable(
        id='commodity-cot-table',
        data=summary_df.to_dict('records'),
        columns=[{'name': i, 'id': i} for i in summary_df.columns],
        style_table={'overflowX': 'auto'},
        style_header={'backgroundColor': '#222222', 'color': 'white', 'fontWeight': 'bold'},
        style_cell={'backgroundColor': '#111111', 'color': 'white', 'textAlign': 'left', 'padding': '7px'},
        style_data_conditional=[
            {'if': {'filter_query': '{Crowding Signal} contains "EXTREME"', 'column_id': 'Crowding Signal'}, 'color': '#ff5252', 'fontWeight': 'bold'},
            {'if': {'filter_query': '{Crowding Signal} contains "CROWDED"', 'column_id': 'Crowding Signal'}, 'color': '#ffb300', 'fontWeight': 'bold'},
        ],
    )

    panel = html.Div([
        dbc.Row([
            dbc.Col(dcc.Graph(id='commodity-cot-bar-chart', figure=bar_fig), md=5),
            dbc.Col(dcc.Graph(id='commodity-cot-history-chart', figure=hist_fig), md=7),
        ], className='mb-3 g-3'),
        cot_table,
    ])
    _COT_PANEL_CACHE[comm_key] = (now_ts, panel)
    return panel

@app.callback(
    [Output('commodity-curves-metrics', 'children'), Output('commodity-curves-table', 'children'), Output('commodity-curves-chart', 'figure')],
    [Input('commodity-curves-select', 'value')],
    prevent_initial_call=False
)
def update_curves(commodity):
    if not commodity:
        return (html.Div(), html.Div(), go.Figure())
    try:
        curve_df = cached_get_futures_curve(commodity)
        if curve_df is None or curve_df.empty:
            raise ValueError("Empty curve")
    except Exception as exc:
        alert = dbc.Alert(
            f"Term Structure Unavailable: {exc}. Unified DAO futures strip is unpopulated under Zero-Mock policy.",
            color="warning"
        )
        empty_table = html.Div("No active contract strip data.")
        empty_fig = _warning_figure(f"Term Structure Unavailable: {commodity}")
        return (alert, empty_table, empty_fig)
    pricer = FuturesCurvePricer()
    state = pricer.get_curve_state(curve_df)
    bd = pricer.calculate_roll_yield_breakdown(curve_df)
    roll_front = bd['1M_roll_yield_ann']
    roll_3step = bd['3M_roll_yield_ann']
    step_d = bd['step_days']
    days_3step = round(min(3, max(1, len(curve_df) - 1)) * step_d, 1)
    asof = curve_df.attrs.get('asof_date', '')

    metrics = html.Div([
        dbc.Card(dbc.CardBody([
            html.H6(f'Curve Structure ({asof})', className='card-subtitle'),
            html.H4(state, className='card-title text-primary'),
            html.Small(f"Prompt Spread ({bd['front_contract']} - {bd['second_contract']}): {bd['prompt_spread']:+.2f}"),
        ]), className='mb-2'),
        dbc.Card(dbc.CardBody([
            html.H6(f"Prompt Ann. Roll ({bd['front_contract']}→{bd['second_contract']}, {step_d:.1f}d)", className='card-subtitle'),
            html.H4(f'{roll_front * 100:+.2f}%', className='card-title ' + ('text-success' if roll_front > 0 else 'text-danger')),
            html.Small(f"3-Step Ann. Roll ({bd['front_contract']}→{bd.get('third_step_contract','')}, {days_3step:.1f}d): {roll_3step * 100:+.2f}%"),
        ])),
    ])
    disp_cols = [c for c in ['Contract', 'Price', 'Est_Days_To_Roll'] if c in curve_df.columns]
    table = PerspectiveDataTable(
        data=curve_df[disp_cols].to_dict('records'),
        columns=[{'name': i, 'id': i} for i in disp_cols],
        style_header={'backgroundColor': '#222222', 'color': 'white', 'fontWeight': 'bold'},
        style_cell={'backgroundColor': '#111111', 'color': 'white', 'textAlign': 'left'},
    )
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=curve_df['Contract'], y=curve_df['Price'], mode='lines+markers', name=f'{commodity} Curve', line=dict(width=3, color='#4361ee'), marker=dict(size=8, color='#00d4ff')))
    fig.update_layout(title=f'{commodity} Futures Term Structure ({asof}, {step_d:.1f}d/step)', xaxis_title='Contract Month', yaxis_title='Price', template='plotly_dark', paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0.05)', hovermode='x unified')
    return (metrics, table, fig)

@app.callback([Output('commodity-spreads-metrics', 'children'), Output('commodity-spreads-chart', 'figure')], [Input('commodity-spreads-select', 'value'), Input('commodity-spreads-lookback', 'value')])
def update_spreads(spread_type, lookback):
    if not spread_type or not lookback:
        return (html.Div(), go.Figure())
    pricer = CommoditySpreadPricer()
    try:
        spread_df = pricer.get_historical_spread(spread_type, days=lookback)
    except Exception as exc:
        warning = dbc.Alert(f'Commodity spread analysis is blocked by unavailable or incomplete unified DAO inputs: {exc}', color='warning')
        return (warning, _warning_figure(f'Commodity spread analysis blocked: {exc}'))
    if spread_df is None or spread_df.empty:
        return (dbc.Alert('No spread data available for selected commodity', color='warning'), _warning_figure('No spread data available'))
    current_spread = spread_df['Spread_Value'].iloc[-1]
    z_score = spread_df['Z_Score'].iloc[-1]
    metrics = html.Div([dbc.Card(dbc.CardBody([html.H6(f'Current {spread_type} Spread', className='card-subtitle'), html.H4(f'{current_spread:.2f}', className='card-title text-primary')]), className='mb-2'), dbc.Card(dbc.CardBody([html.H6('Z-Score (vs History)', className='card-subtitle'), html.H4(f'{z_score:.2f}', className='card-title ' + ('text-danger' if z_score > 1.5 else 'text-success' if z_score < -1.5 else 'text-warning')), html.Small('Rich' if z_score > 1.5 else 'Cheap' if z_score < -1.5 else 'Neutral')]))])
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.05, row_heights=[0.7, 0.3])
    fig.add_trace(go.Scatter(x=spread_df.index, y=spread_df['Spread_Value'], name=f'{spread_type} Spread', line=dict(color='#00d4ff')), row=1, col=1)
    fig.add_trace(go.Scatter(x=spread_df.index, y=spread_df['MA_50'], name='50d MA', line=dict(color='orange', dash='dash')), row=1, col=1)
    fig.add_trace(go.Bar(x=spread_df.index, y=spread_df['Z_Score'], name='Z-Score', marker_color=['red' if z > 2 else 'green' if z < -2 else 'gray' for z in spread_df['Z_Score']]), row=2, col=1)
    fig.update_layout(title=f'{spread_type} Spread History & Valuation', template='plotly_dark', paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0.05)', height=500)
    return (metrics, fig)

@app.callback(Output('commodity-fund-inv-chart', 'figure'), [Input('commodity-fund-inv-select', 'value')])
def update_inventory(inv_com):
    if not inv_com:
        return _warning_figure('Select a commodity to view inventory data')
    inv_src = {'WTI': 'DOE', 'Copper': 'LME', 'Natural Gas': 'EIA'}.get(inv_com, 'LME')
    try:
        inv_df = cached_get_inventory_data(inv_com, inv_src)
    except Exception as exc:
        return _warning_figure(f'Inventory analysis is blocked by unavailable or incomplete unified DAO inputs: {exc}')
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=inv_df.index, y=inv_df['Inventory'], fill='tozeroy', name=f'Current ({inv_src})', line_color='#4361ee'))
    fig.add_trace(go.Scatter(x=inv_df.index, y=inv_df['5Yr_Avg'], name='5-Year Avg', line=dict(color='orange', dash='dash')))
    fig.update_layout(title=f'{inv_com} {inv_src} Inventories', template='plotly_dark', paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0)', height=350)
    return fig

@app.callback([Output('commodity-fund-bal-metrics', 'children'), Output('commodity-fund-bal-chart', 'figure')], [Input('commodity-fund-bal-select', 'value'), Input('commodity-fund-bal-year', 'value')])
def update_balance(bal_com, bal_year):
    if not bal_com or not bal_year:
        return (html.Div(), go.Figure())
    fundamentals = CommodityFundamentals()
    try:
        balance = fundamentals.get_supply_demand_balance(bal_com, bal_year)
    except Exception as exc:
        warning = dbc.Alert(f'Supply/demand analysis is blocked by unavailable or incomplete unified DAO inputs: {exc}', color='warning')
        return (warning, go.Figure())
    metrics = dbc.Row([dbc.Col(dbc.Card(dbc.CardBody([html.H6('Supply', className='card-subtitle'), html.H5(f"{balance['Supply']} {balance['Unit']}")]))), dbc.Col(dbc.Card(dbc.CardBody([html.H6('Demand', className='card-subtitle'), html.H5(f"{balance['Demand']} {balance['Unit']}")]))), dbc.Col(dbc.Card(dbc.CardBody([html.H6('Net Balance', className='card-subtitle'), html.H5(f"{balance['Balance']} {balance['Unit']}", className='text-danger' if balance['Balance'] < 0 else 'text-success'), html.Small(balance['Status'])])))])
    fig = go.Figure(data=[go.Pie(labels=['Supply', 'Demand'], values=[balance['Supply'], balance['Demand']], hole=0.4, marker_colors=['#00f5d4', '#ff6b6b'])])
    fig.update_layout(title=f'{bal_com} Balance Breakdown ({bal_year})', template='plotly_dark', paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0)', height=300)
    return (metrics, fig)

@app.callback(Output('commodity-precious-content', 'children'), [Input('commodity-precious-refresh', 'n_clicks')], prevent_initial_call=False)
def update_precious_metals(n_clicks=1):
    try:
        df = cached_get_macro_drivers()
        if df is None or df.empty:
            return dbc.Alert('Macro drivers DataFrame is empty.', color='warning')
    except Exception as e:
        return dbc.Alert(f'Precious-metals analysis is blocked by unavailable or incomplete unified DAO inputs: {e}', color='warning')
    curr_gold = float(df['Gold_Price'].iloc[-1])
    curr_fv = float(df['Gold_Fair_Value'].iloc[-1])
    resid = float(df['Model_Residual'].iloc[-1])
    z_score = float(df['Residual_Z_Score'].iloc[-1])
    asof = df.attrs.get('asof_date', str(df.index[-1])[:10])
    r2 = df.attrs.get('r_squared', 0.0)
    curr_rr = float(df['US_10Y_Real_Rate'].iloc[-1])
    curr_dxy = float(df['DXY_Index'].iloc[-1])
    val_label = 'Overvalued (Rich)' if z_score > 1.5 else ('Undervalued (Cheap)' if z_score < -1.5 else 'Fairly Valued')
    metrics = dbc.Row([
        dbc.Col(dbc.Card(dbc.CardBody([
            html.H6(f'Gold Spot XAU ({asof})', className='card-subtitle'),
            html.H4(f'${curr_gold:,.2f}', className='text-primary'),
            html.Small(f'Real Rate: {curr_rr:.2f}% | DXY: {curr_dxy:.2f}'),
        ]))),
        dbc.Col(dbc.Card(dbc.CardBody([
            html.H6(f'OLS Macro Fair Value (R²={r2:.2f})', className='card-subtitle'),
            html.H4(f'${curr_fv:,.2f}', className='text-info'),
            html.Small(f'${resid:+.2f} Residual'),
        ]))),
        dbc.Col(dbc.Card(dbc.CardBody([
            html.H6('Valuation Z-Score', className='card-subtitle'),
            html.H4(f'{z_score:+.2f}σ', className='text-danger' if z_score > 1.5 else 'text-success' if z_score < -1.5 else 'text-warning'),
            html.Small(val_label),
        ]))),
    ], className='mb-4')
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.05, row_heights=[0.7, 0.3])
    fig.add_trace(go.Scatter(x=df.index, y=df['Gold_Price'], name='Gold Spot (XAU)', line_color='#ffbe0b'), row=1, col=1)
    fig.add_trace(go.Scatter(x=df.index, y=df['Gold_Fair_Value'], name='OLS Macro Fair Value', line=dict(color='#00d4ff', dash='dash')), row=1, col=1)
    fig.add_trace(go.Bar(x=df.index, y=df['Residual_Z_Score'], name='Residual Z-Score', marker_color=['red' if z > 1.5 else 'green' if z < -1.5 else 'gray' for z in df['Residual_Z_Score']]), row=2, col=1)
    fig.update_layout(template='plotly_dark', paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0.05)', height=500, title=f'Gold Fair Value vs 10Y Real Rates & DXY ({asof})')
    return html.Div([metrics, dcc.Graph(figure=fig)])

@app.callback(Output('commodity-bubble-content', 'children'), [Input('commodity-bubble-history', 'value'), Input('commodity-bubble-window', 'value')])
def update_bubble(lookback, window):
    try:
        df = cached_get_gold_bubble_monitor(lookback, window)
        if df.empty:
            return dbc.Alert('Gold bubble monitor needs XAU Curncy price history in daily_prices.', color='warning')
        latest = df.iloc[-1]
        metrics = dbc.Row([dbc.Col(dbc.Card(dbc.CardBody([html.H6('Bubble Confidence', className='card-subtitle'), html.H4(f"{latest['confidence']:.0%}", className='text-primary')]))), dbc.Col(dbc.Card(dbc.CardBody([html.H6('Regime', className='card-subtitle'), html.H4(latest['regime'], className='text-info')]))), dbc.Col(dbc.Card(dbc.CardBody([html.H6('Drawdown From Peak', className='card-subtitle'), html.H4(f"{latest['drawdown_from_peak']:.1%}", className='text-danger')])))], className='mb-4')
        fig = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.05, row_heights=[0.65, 0.35])
        fig.add_trace(go.Scatter(x=df['date'], y=df['price'], name='Gold', line=dict(color='#ffbe0b')), row=1, col=1)
        fig.add_trace(go.Scatter(x=df['date'], y=df['confidence'], name='Confidence', line=dict(color='#00d4ff')), row=2, col=1)
        fig.add_hline(y=0.1, line_dash='dot', line_color='#78909c', row=2, col=1)
        fig.add_hline(y=0.7, line_dash='dot', line_color='#ff1744', row=2, col=1)
        fig.update_layout(template='plotly_dark', paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0.05)', height=520)
        fig.update_yaxes(title_text='Price', row=1, col=1)
        fig.update_yaxes(title_text='Confidence', tickformat='.0%', row=2, col=1)
        return html.Div([metrics, dcc.Graph(figure=fig)])
    except Exception as e:
        return dbc.Alert(f'Gold bubble analysis is blocked by unavailable or incomplete unified DAO inputs: {e}', color='warning')

@app.callback(Output('commodity-dislocation-content', 'children'), [Input('commodity-dislocation-lookback', 'value')])
def update_dislocations(lookback):
    try:
        df = cached_get_commodity_dislocations(lookback)
        if df.empty:
            return dbc.Alert('Commodity dislocation monitor needs at least two covered commodity histories in daily_prices.', color='warning')
        colors = ['#ff1744' if z > 1.5 else '#00c853' if z < -1.5 else '#78909c' for z in df['z_score']]
        fig = go.Figure()
        fig.add_trace(go.Bar(x=df['metric'], y=df['z_score'], marker_color=colors, text=df['z_score'].round(2), textposition='outside'))
        fig.add_hline(y=1.5, line_dash='dot', line_color='#ff1744')
        fig.add_hline(y=-1.5, line_dash='dot', line_color='#00c853')
        fig.update_layout(title='Commodity Relative-Value Z-Scores', template='plotly_dark', height=380, yaxis_title='Z-Score', plot_bgcolor='rgba(0,0,0,0)', paper_bgcolor='rgba(0,0,0,0)')
        table = PerspectiveDataTable(data=df.to_dict('records'), columns=[{'name': i, 'id': i, 'type': 'numeric', 'format': {'specifier': '.2f'}} if df[i].dtype in ['float64', 'float32'] else {'name': i, 'id': i} for i in df.columns], style_header={'backgroundColor': '#222222', 'color': 'white', 'fontWeight': 'bold'}, style_cell={'backgroundColor': '#111111', 'color': 'white', 'textAlign': 'left'})
        return html.Div([dcc.Graph(figure=fig, className='mb-4'), table])
    except Exception as e:
        return dbc.Alert(f'Commodity dislocation analysis is blocked by unavailable or incomplete unified DAO inputs: {e}', color='warning')

@app.callback(Output('agri-output', 'children'), [Input('agri-btn', 'n_clicks'), Input('agri-select', 'value')])
def update_agriquant(n_clicks, agri_symbol):
    if not agri_symbol:
        return html.Div()
    try:
        from datetime import date, timedelta
        from src.data import unified_dao
        from src.data.access.live_helpers import load_live_history
        mapping = {'Corn': 'C 1 Index', 'Soybeans': 'S 1 Index', 'Wheat': 'W 1 Index', 'Coffee': 'KC1 Curncy', 'Cocoa': 'CC1 Curncy', 'Sugar': 'SB1 Curncy'}
        sym = mapping.get(agri_symbol, 'C 1 Index')
        raw = _safe_data(load_live_history(unified_dao, symbols=(sym,), start=date.today() - timedelta(days=240), end=date.today(), fields=('close_price',)))
        if raw is None or raw.empty:
            return dbc.Alert(f'DataStatus.UNAVAILABLE: No live price history for {agri_symbol} ({sym}) in Unified DAO.', color='warning')
        if isinstance(raw.columns, pd.MultiIndex):
            if 'close_price' in raw.columns.get_level_values(-1):
                wide = raw.xs('close_price', axis=1, level=-1)
            else:
                wide = raw
            series = pd.to_numeric(wide[sym] if sym in wide.columns else wide.iloc[:, 0], errors='coerce')
            series.index = pd.to_datetime(series.index, errors='coerce')
        elif {'trade_date', 'close_price'}.issubset(raw.columns):
            tmp = raw.copy()
            tmp['trade_date'] = pd.to_datetime(tmp['trade_date'], errors='coerce')
            series = pd.Series(pd.to_numeric(tmp['close_price'], errors='coerce').values, index=tmp['trade_date'])
        else:
            series = pd.to_numeric(raw[sym] if sym in raw.columns else raw.iloc[:, 0], errors='coerce')
            series.index = pd.to_datetime(series.index, errors='coerce')
        series = series[~series.index.isna()].dropna().sort_index().tail(120)
        if series.empty:
            return dbc.Alert(f'DataStatus.UNAVAILABLE: Empty close series for {agri_symbol} ({sym}) in Unified DAO.', color='warning')

        latest_price = float(series.iloc[-1])
        as_of_str = str(series.index[-1].date())
        ret_5d = (latest_price / float(series.iloc[-min(6, len(series))]) - 1.0) * 100.0 if len(series) >= 2 else 0.0
        ret_21d = (latest_price / float(series.iloc[-min(22, len(series))]) - 1.0) * 100.0 if len(series) >= 2 else 0.0
        rets = series.pct_change().dropna()
        rvol_21d = float(rets.tail(21).std() * np.sqrt(252.0) * 100.0) if len(rets) >= 5 else 0.0
        win = series.tail(60)
        std60 = float(win.std())
        z60 = (latest_price - float(win.mean())) / std60 if std60 > 0 else 0.0
        sma20 = series.rolling(20, min_periods=5).mean()
        sma60 = series.rolling(60, min_periods=10).mean()
        trend = 'Bullish (SMA20 > SMA60)' if float(sma20.iloc[-1]) >= float(sma60.iloc[-1]) else 'Bearish (SMA20 < SMA60)'

        metrics = dbc.Row([
            dbc.Col(dbc.Card(dbc.CardBody([html.H6('Front-Month Close'), html.H4(f'{latest_price:,.2f}', className='text-primary'), html.Small(f'As of {as_of_str}', className='text-muted')]))),
            dbc.Col(dbc.Card(dbc.CardBody([html.H6('5D / 21D Return'), html.H4(f'{ret_5d:+.2f}% / {ret_21d:+.2f}%', className='text-success' if ret_21d >= 0 else 'text-danger')]))),
            dbc.Col(dbc.Card(dbc.CardBody([html.H6('21D Realized Vol / 60D Z'), html.H4(f'{rvol_21d:.1f}% | Z={z60:+.2f}', className='text-info')]))),
        ], className='mb-3')
        fig = go.Figure()
        fig.add_trace(go.Scatter(x=series.index, y=series.values, name=f'{agri_symbol} ({sym})', line=dict(color='#ffbe0b', width=2)))
        fig.add_trace(go.Scatter(x=sma20.index, y=sma20.values, name='SMA 20', line=dict(color='#00d4ff', width=1.4, dash='dot')))
        fig.add_trace(go.Scatter(x=sma60.index, y=sma60.values, name='SMA 60', line=dict(color='#ff6b6b', width=1.4, dash='dash')))
        fig.update_layout(title=f'AgriQuant Futures Monitor: {agri_symbol} ({sym})', template='plotly_dark', height=380, margin=dict(l=20, r=20, t=40, b=20))
        note = (
            f"##### 🌾 AgriQuant Live Futures Summary: `{agri_symbol}` (`{sym}`)\n"
            f"* **As-Of Close**: `{latest_price:,.2f}` ({as_of_str})\n"
            f"* **Trend Regime**: **{trend}**\n"
            f"* **21D Realized Volatility**: `{rvol_21d:.1f}%` ann. | **60D Price Z-Score**: `{z60:+.2f}`\n"
            f"* **Weather / Satellite Feed**: *Not connected (simulated soil-moisture/drought placeholders removed under Strict Zero-Mock Policy).*\n"
        )
        return html.Div([metrics, dcc.Graph(figure=fig), dbc.Card(dbc.CardBody(dcc.Markdown(note)), className='mt-3 bg-dark border-secondary')])
    except Exception as e:
        return dbc.Alert(f'AgriQuant calculation failed: {e}', color='danger')

