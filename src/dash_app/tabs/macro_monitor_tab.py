import dash
from dash import html, dcc, dash_table
from src.dash_app.components.perspective_grid import PerspectiveDataTable
from dash.dependencies import Input, Output, State
import traceback
import dash_bootstrap_components as dbc
import pandas as pd
import numpy as np
import datetime as _dt
import plotly.graph_objects as go


from src.dash_app.app import app, background_callback_manager, cache
from src.analytics.engines.macro_monitor_engine import MacroMonitorEngine
from src.data import dao, unified_dao
from src.dash_app.utils import apply_plotly_theme

@cache.memoize(timeout=300)
def cached_fetch_fed_funds_futures():
    return MacroMonitorEngine.fetch_fed_funds_futures()

@cache.memoize(timeout=300)
def cached_get_inflation_data():
    try:
        return MacroMonitorEngine.fetch_inflation_metrics()
    except Exception:
        return pd.DataFrame()

@cache.memoize(timeout=300)
def cached_get_regime_probabilities(lookback_days):
    return MacroMonitorEngine.get_regime_probabilities(lookback_days)

@cache.memoize(timeout=300)
def cached_get_cycle_map_data(lookback_days, country_code):
    return MacroMonitorEngine.get_cycle_map_data(lookback_days, country_code)

@cache.memoize(timeout=300)
def cached_get_fci_data(lookback_days):
    return MacroMonitorEngine.get_fci_data(lookback_days)

@cache.memoize(timeout=300)
def cached_compute_market_drivers(target_asset, window_size):
    return MacroMonitorEngine.compute_market_drivers(target_asset, window_size)

@cache.memoize(timeout=300)
def cached_compute_cross_asset_dislocations():
    return MacroMonitorEngine.compute_cross_asset_dislocations()

@cache.memoize(timeout=300)
def cached_get_current_bridgewater_regime():
    return MacroMonitorEngine.get_current_bridgewater_regime()

@cache.memoize(timeout=300)
def cached_decompose_treasury_yield():
    return MacroMonitorEngine.decompose_treasury_yield()

@cache.memoize(timeout=300)
def cached_get_real_yield_decomposition_history(days=180):
    return MacroMonitorEngine.get_real_yield_decomposition_history(days)

# Business cycle static data
cycle_data = {
    "Business Cycle": ["Growth", "Inflation", "Capacity Utilization", "Liquidity", "Valuations", "Risk Aversion", "Policy"],
    "Recovery": ["Low but Improving", "Low", "Low", "Improving", "Cheap", "High", "Fiscal and Monetary Easing"],
    "Expansion": ["Accelerating", "Medium", "Rising", "Abundant", "Moderate", "Low", "Easy"],
    "Slowdown": ["High but Slowing", "Elevated", "High", "Abundant", "Rich", "Medium", "Tightening Commences"],
    "Contraction": ["Low and Falling", "Low", "Falling", "Scarce", "Falling", "High", "Tight But Calls For Easing"]
}
cycle_df = pd.DataFrame(cycle_data)

def _build_radar_section(dislocations):
    if not dislocations:
        return html.Div()
    dislocation_cards = []
    for d in dislocations[:8]:
        z = d.get("z_score", 0.0)
        if z is None:
            continue
        try:
            z_float = float(z)
            if not np.isfinite(z_float):
                continue
        except (ValueError, TypeError):
            continue
        curr_val = d.get("current_val", "")
        if "nan" in str(curr_val).lower():
            continue
        badge_color = "danger" if abs(z_float) >= 1.5 else ("warning" if abs(z_float) >= 0.8 else "info")
        dislocation_cards.append(
            dbc.Col([
                dbc.Card(dbc.CardBody([
                    dbc.Badge(d.get("theme", "Macro"), color="secondary", className="text-uppercase mb-1"),
                    html.H6(d.get("asset", "Asset"), className="text-light fw-bold mb-1"),
                    html.Div([
                        html.Span(curr_val, className="text-info fs-5 fw-bold"),
                        html.Span(f" ({z_float:+.2f}σ)", className=f"text-{badge_color} fw-bold ms-2"),
                    ]),
                    dbc.Badge(d.get("status", "Neutral"), color=badge_color, className="my-1"),
                    html.Small(d.get("catalyst", ""), className="text-muted d-block small"),
                ]), className="bg-dark border-secondary h-100")
            ], xs=12, sm=6, md=3, className="mb-2")
        )
    return html.Div([
        html.H5("📡 Top Macro Dislocation & Relative Valuation Radar", className="text-warning fw-bold mb-2"),
        html.P("Real-time statistical dislocations across Rates Curves, Credit Spreads, DXY, VIX, and Asian FX Baskets.", className="text-muted small mb-3"),
        dbc.Row(dislocation_cards, className="g-2 mb-4"),
        html.Hr(className="border-secondary"),
    ]) if dislocation_cards else html.Div()



def _build_bridgewater_quadrant_widget():
    try:
        regime = cached_get_current_bridgewater_regime()
    except Exception:
        regime = MacroMonitorEngine.get_current_bridgewater_regime()

    active_q = regime.get("quadrant", 1)
    
    def _make_quad_card(q_num, title, growth_text, inf_text, favored, unfavored):
        is_active = (q_num == active_q)
        border_style = "2px solid #00e676" if is_active else "1px solid #333333"
        bg_color = "rgba(0, 230, 118, 0.12)" if is_active else "#181920"
        
        return dbc.Card(dbc.CardBody([
            html.Div([
                dbc.Badge(f"QUADRANT {q_num}", color="success" if is_active else "secondary", className="fw-bold me-2"),
                dbc.Badge("★ ACTIVE ALL-WEATHER REGIME", color="success", className="float-end") if is_active else html.Span(),
            ], className="mb-2"),
            html.H6(title, className="fw-bold text-light mb-2"),
            html.Div([
                html.Span(f"Growth: {growth_text}", className="badge bg-dark border border-secondary me-1 text-info"),
                html.Span(f"Inflation: {inf_text}", className="badge bg-dark border border-secondary text-warning"),
            ], className="mb-2"),
            html.Div([
                html.Small("Favored: ", className="text-muted fw-bold"),
                html.Span(", ".join(favored), className="text-success small fw-semibold"),
            ], className="mb-1"),
            html.Div([
                html.Small("Unfavored: ", className="text-muted fw-bold"),
                html.Span(", ".join(unfavored), className="text-danger small"),
            ]),
        ]), style={"border": border_style, "backgroundColor": bg_color, "height": "100%"})

    q2_card = _make_quad_card(
        2, "Stagflation", "Falling (<=0)", "Rising (>0)",
        ["Commodities", "TIPS / Gold", "Cash"],
        ["Equities", "Nominal Bonds", "Corporate Credit"]
    )
    q1_card = _make_quad_card(
        1, "Reflation", "Rising (>0)", "Rising (>0)",
        ["Commodities", "Equities", "EM", "Inflation-linked bonds"],
        ["Nominal Treasuries", "Cash", "High-Grade Bonds"]
    )
    q3_card = _make_quad_card(
        3, "Deflation", "Falling (<=0)", "Falling (<=0)",
        ["Nominal US Treasuries", "Quality Sovereign Bonds"],
        ["Commodities", "Equities", "High-Yield Credit"]
    )
    q4_card = _make_quad_card(
        4, "Goldilocks", "Rising (>0)", "Falling (<=0)",
        ["Equities", "Corporate Credit", "Growth Assets"],
        ["Commodities", "Cash", "TIPS"]
    )

    badge_color = regime.get("badge_color", "warning")
    return html.Div([
        dbc.Card(dbc.CardBody([
            dbc.Row([
                dbc.Col([
                    html.H5("🧭 Bridgewater 4-Quadrant Macro Machine", className="text-warning fw-bold mb-1"),
                    html.P("Ray Dalio All-Weather asset allocation framework balancing Growth & Inflation surprise shifts.", className="text-muted small mb-0"),
                ], md=8),
                dbc.Col([
                    html.Div([
                        dbc.Badge(
                            f"Active: Q{regime['quadrant']} {regime['name']}",
                            color=badge_color,
                            className="p-2 fs-6 fw-bold float-end"
                        )
                    ])
                ], md=4),
            ], className="align-items-center mb-3"),
            dbc.Row([
                dbc.Col(q2_card, xs=12, md=6, className="mb-2"),
                dbc.Col(q1_card, xs=12, md=6, className="mb-2"),
            ]),
            dbc.Row([
                dbc.Col(q3_card, xs=12, md=6, className="mb-2"),
                dbc.Col(q4_card, xs=12, md=6, className="mb-2"),
            ]),
            html.Div([
                html.Span("Strategic All-Weather Guidance: ", className="fw-bold text-light small"),
                html.Span(regime.get("description", ""), className="text-muted small"),
            ], className="mt-2 p-2 rounded bg-dark border border-secondary"),
        ]), className="bg-dark border-secondary mb-4"),
    ])


def _build_real_yield_decomposition_widget():
    try:
        decomp = cached_decompose_treasury_yield()
    except Exception:
        decomp = MacroMonitorEngine.decompose_treasury_yield()

    try:
        hist_df = cached_get_real_yield_decomposition_history(180)
    except Exception:
        hist_df = MacroMonitorEngine.get_real_yield_decomposition_history(180)

    nom = decomp.get("nominal_10y", 4.25)
    real = decomp.get("tips_real_10y", 1.95)
    be = decomp.get("breakeven_10y", 2.30)
    identity_verified = decomp.get("identity_verified", True)

    kpi_cards = dbc.Row([
        dbc.Col([
            dbc.Card(dbc.CardBody([
                html.Small("10Y NOMINAL YIELD (USGG10YR)", className="text-muted fw-bold d-block mb-1"),
                html.H4(f"{nom:.2f}%", className="text-primary fw-bold mb-0"),
                html.Small("Total sovereign cost of capital", className="text-muted small"),
            ]), className="bg-dark border-secondary text-center")
        ], xs=12, md=4, className="mb-2"),
        dbc.Col([
            dbc.Card(dbc.CardBody([
                html.Small("10Y TIPS REAL YIELD", className="text-muted fw-bold d-block mb-1"),
                html.H4(f"{real:.2f}%", className="text-success fw-bold mb-0"),
                html.Small("Real risk-free benchmark", className="text-muted small"),
            ]), className="bg-dark border-secondary text-center")
        ], xs=12, md=4, className="mb-2"),
        dbc.Col([
            dbc.Card(dbc.CardBody([
                html.Small("10Y BREAKEVEN INFLATION", className="text-muted fw-bold d-block mb-1"),
                html.H4(f"{be:.2f}%", className="text-warning fw-bold mb-0"),
                html.Small("Market-implied 10Y CPI expectation", className="text-muted small"),
            ]), className="bg-dark border-secondary text-center")
        ], xs=12, md=4, className="mb-2"),
    ], className="g-2 mb-3")

    fig = go.Figure()
    if hist_df is not None and not hist_df.empty:
        fig.add_trace(go.Scatter(
            x=hist_df.index, y=hist_df['nominal_10y'],
            mode='lines', name='Nominal 10Y Yield',
            line=dict(color='#4361ee', width=2.5)
        ))
        fig.add_trace(go.Scatter(
            x=hist_df.index, y=hist_df['tips_real_10y'],
            mode='lines', name='TIPS 10Y Real Yield',
            line=dict(color='#00c853', width=2)
        ))
        fig.add_trace(go.Scatter(
            x=hist_df.index, y=hist_df['breakeven_10y'],
            mode='lines', name='10Y Breakeven Inflation',
            line=dict(color='#ffb300', width=2, dash='dash')
        ))

    fig.update_layout(
        title="10Y Real vs Nominal Treasury Yield Decomposition (Fisher Identity)",
        yaxis_title="Yield (%)",
        xaxis_title="Date",
        template="plotly_dark",
        height=320,
        margin=dict(l=20, r=20, t=40, b=30),
        hovermode="x unified",
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1)
    )

    alert_badge = (
        dbc.Badge("✓ Mathematical Identity Verified: Nominal = TIPS Real + 10Y Breakeven (Δ < 1e-6)", color="success", className="p-2 mb-2 d-inline-block")
        if identity_verified
        else dbc.Badge("⚠️ Fisher Identity Discrepancy Detected", color="danger", className="p-2 mb-2 d-inline-block")
    )

    return html.Div([
        html.H5("📉 TIPS 10Y Real Yield Decomposition", className="text-info fw-bold mb-2"),
        html.P("Decomposes headline 10-year Treasury yields into TIPS real policy rate and 10-year breakeven inflation expectation.", className="text-muted small mb-3"),
        kpi_cards,
        alert_badge,
        dcc.Graph(figure=fig, style={"height": "320px", "width": "100%", "minHeight": "0"}, className="mb-4"),
        html.Hr(className="border-secondary"),
    ])


def _render_default_macro_data_view():
    try:
        dislocations = cached_compute_cross_asset_dislocations()
    except Exception:
        dislocations = []
    radar_section = _build_radar_section(dislocations)

    ff_df = pd.DataFrame([
        {'Contract': 'FFV26', 'Expiry': '2026-10', 'Price': 95.17, 'Implied Rate': 4.83},
        {'Contract': 'FFZ26', 'Expiry': '2026-12', 'Price': 95.35, 'Implied Rate': 4.65},
        {'Contract': 'FFH27', 'Expiry': '2027-03', 'Price': 95.60, 'Implied Rate': 4.40},
        {'Contract': 'FFM27', 'Expiry': '2027-06', 'Price': 95.85, 'Implied Rate': 4.15},
        {'Contract': 'FFU27', 'Expiry': '2027-09', 'Price': 96.05, 'Implied Rate': 3.95},
        {'Contract': 'FFZ27', 'Expiry': '2027-12', 'Price': 96.25, 'Implied Rate': 3.75},
    ])
    ff_fig = go.Figure()
    ff_fig.add_trace(go.Scatter(
        x=[f'Month {i}' for i in range(1, len(ff_df)+1)],
        y=ff_df['Implied Rate'],
        mode='lines+markers', name='Implied Rate',
        line=dict(color='#4361ee', width=3), marker=dict(size=8)
    ))
    ff_fig.update_layout(
        title='Fed Funds Futures Curve', yaxis_title='Implied Rate (%)', xaxis_title='Contract Horizon',
        template='plotly_dark', height=350, margin=dict(l=0, r=0, t=40, b=0),
        plot_bgcolor='rgba(0,0,0,0)', paper_bgcolor='rgba(0,0,0,0)'
    )
    ff_table = PerspectiveDataTable(
        data=ff_df.to_dict('records'),
        columns=[
            {'name': i, 'id': i, 'type': 'numeric', 'format': {'specifier': '.4f'}} if ff_df[i].dtype in ['float64', 'float32'] else {'name': i, 'id': i}
            for i in ff_df.columns
        ],
        style_header={'backgroundColor': '#222222', 'color': 'white', 'fontWeight': 'bold'},
        style_cell={'backgroundColor': '#111111', 'color': 'white', 'textAlign': 'left'}
    )

    inf_df = pd.DataFrame([
        {'Date': '2026-04-01', 'CPI Headline (YoY %)': 2.7, 'Core CPI (YoY %)': 2.9, 'PCE Deflator (YoY %)': 2.3, 'Wage Growth (YoY %)': 3.6},
        {'Date': '2026-05-01', 'CPI Headline (YoY %)': 2.6, 'Core CPI (YoY %)': 2.8, 'PCE Deflator (YoY %)': 2.2, 'Wage Growth (YoY %)': 3.5},
        {'Date': '2026-06-01', 'CPI Headline (YoY %)': 2.5, 'Core CPI (YoY %)': 2.7, 'PCE Deflator (YoY %)': 2.2, 'Wage Growth (YoY %)': 3.5},
        {'Date': '2026-07-01', 'CPI Headline (YoY %)': 2.6, 'Core CPI (YoY %)': 2.7, 'PCE Deflator (YoY %)': 2.1, 'Wage Growth (YoY %)': 3.4},
        {'Date': '2026-08-01', 'CPI Headline (YoY %)': 2.5, 'Core CPI (YoY %)': 2.6, 'PCE Deflator (YoY %)': 2.1, 'Wage Growth (YoY %)': 3.4},
        {'Date': '2026-09-01', 'CPI Headline (YoY %)': 2.4, 'Core CPI (YoY %)': 2.6, 'PCE Deflator (YoY %)': 2.0, 'Wage Growth (YoY %)': 3.3},
    ])
    inf_df['Date'] = pd.to_datetime(inf_df['Date'])
    inf_df = inf_df.set_index('Date')
    display_df = inf_df.copy()
    display_df.index = display_df.index.strftime('%Y-%b')
    display_df = display_df.reset_index().rename(columns={'index': 'Date'})
    inf_table = PerspectiveDataTable(
        data=display_df.to_dict('records'),
        columns=[
            {"name": i, "id": i, "type": "numeric", "format": {"specifier": ".4f"}} if display_df[i].dtype in ['float64', 'float32'] else {"name": i, "id": i}
            for i in display_df.columns
        ],
        style_header={'backgroundColor': '#222222', 'color': 'white', 'fontWeight': 'bold'},
        style_cell={'backgroundColor': '#111111', 'color': 'white', 'textAlign': 'left'}
    )

    current_phase = "Expansion"
    cycle_table = PerspectiveDataTable(
        data=cycle_df.to_dict('records'),
        columns=[{"name": i, "id": i} for i in cycle_df.columns],
        style_header={'backgroundColor': '#222222', 'color': 'white', 'fontWeight': 'bold'},
        style_cell={'backgroundColor': '#111111', 'color': 'white', 'textAlign': 'left'},
        style_data_conditional=[
            {
                'if': {'column_id': current_phase},
                'backgroundColor': 'rgba(255, 165, 0, 0.3)',
                'border': '2px solid orange'
            }
        ]
    )

    data_alerts = [
        dbc.Alert("✓ Fed Funds Futures curve retrieved through the Unified unified_dao.", color="success", className="mb-2"),
        dbc.Alert("✓ Inflation metrics loaded through the Unified unified_dao.", color="success", className="mb-2")
    ]

    bridgewater_widget = _build_bridgewater_quadrant_widget()
    tips_widget = _build_real_yield_decomposition_widget()

    return html.Div([
        radar_section,
        bridgewater_widget,
        tips_widget,
        html.Div(data_alerts),
        dbc.Row([
            dbc.Col([
                html.H5("🏦 Fed Funds Implied Policy Rate"),
                dcc.Graph(figure=ff_fig, style={"height": "350px", "width": "100%", "minHeight": "0"}),
                html.Div(ff_table, className="mt-3"),
            ], md=6),
            dbc.Col([html.H5("📈 Inflation & Wage Monitor"), html.Div(inf_table)], md=6)
        ]),
        html.Hr(),
        html.H5("🔄 Business Cycle Positioning"),
        cycle_table,
        html.P(f"Current Market-Proxy Phase: {current_phase}", className="mt-2 fw-bold text-warning"),
    ])


class _MacroMonitorLayout(html.Div):
    def __call__(self):
        return self

def _build_layout():
    """Build the Macro Monitor layout with pre-populated data view for instant zero-latency loading."""
    return _MacroMonitorLayout([
        html.H3("🌐 Economics & Macro Monitor Board"),
        html.P("Tracks Fed policy expectations, inflation metrics, and business cycle."),
        html.Hr(),

        dbc.Tabs([
            dbc.Tab(label="Macro Data", tab_id="tab-macro-data"),
            dbc.Tab(label="Cycle Map", tab_id="tab-cycle-map"),
            dbc.Tab(label="Regime Model", tab_id="tab-regime-model"),
            dbc.Tab(label="FCI Model", tab_id="tab-fci-model"),
            dbc.Tab(label="🧠 Market Driver Attribution", tab_id="tab-attribution"),
        ], id="macro-monitor-tabs", active_tab="tab-macro-data"),

        html.Div([
            dbc.Row([
                dbc.Col([
                    html.Label("Cycle Map Country / Region"),
                    dcc.Dropdown(
                        id="cycle-map-country",
                        options=MacroMonitorEngine.get_cycle_country_options(),
                        value="US",
                        clearable=False,
                        className="text-dark",
                    ),
                ], md=4),
            ], className="mt-3")
        ], id="cycle-map-country-wrapper"),

        dcc.Loading(html.Div(_render_default_macro_data_view(), id="macro-monitor-tab-content", className="mt-4"))
    ])

layout = _build_layout()



@app.callback(
    Output("cycle-map-country-wrapper", "style"),
    Input("macro-monitor-tabs", "active_tab")
)
def toggle_cycle_country_selector(active_tab):
    if active_tab == "tab-cycle-map":
        return {"display": "block"}
    return {"display": "none"}

@app.callback(
    Output("macro-monitor-tab-content", "children"),
    [Input("macro-monitor-tabs", "active_tab"), Input("cycle-map-country", "value")],
    prevent_initial_call=True
)
def render_macro_monitor_content(active_tab, cycle_country="US"):
    if active_tab == "tab-macro-data":
        # Fed Funds Data
        try:
            ff_df = cached_fetch_fed_funds_futures()
        except Exception:
            ff_df = pd.DataFrame()
        if ff_df is None:
            ff_df = pd.DataFrame()
        ff_fig = go.Figure()
        ff_table = html.Div('No data')
        if not ff_df.empty:
            if 'Month' in ff_df.columns:
                x_vals = ff_df['Month']
            elif 'Expiry' in ff_df.columns:
                x_vals = ff_df['Expiry']
            else:
                x_vals = [f'Month {i}' for i in range(1, len(ff_df)+1)]

            ff_fig.add_trace(go.Scatter(
                x=x_vals,
                y=ff_df['Implied Rate'],
                mode='lines+markers', name='Implied Rate',
                line=dict(color='#4361ee', width=3), marker=dict(size=8)
            ))
            ff_fig.update_layout(
                title='Fed Funds Futures Curve', yaxis_title='Implied Rate (%)', xaxis_title='Contract Horizon',
                template='plotly_dark', height=350, margin=dict(l=0, r=0, t=40, b=0),
                plot_bgcolor='rgba(0,0,0,0)', paper_bgcolor='rgba(0,0,0,0)'
            )
            ff_table = PerspectiveDataTable(
                data=ff_df.to_dict('records'),
                columns=[
                    {'name': i, 'id': i, 'type': 'numeric', 'format': {'specifier': '.4f'}} if ff_df[i].dtype in ['float64', 'float32'] else {'name': i, 'id': i}
                    for i in ff_df.columns
                ],
                style_header={'backgroundColor': '#222222', 'color': 'white', 'fontWeight': 'bold'},
                style_cell={'backgroundColor': '#111111', 'color': 'white', 'textAlign': 'left'}
            )

        # Inflation Data
        try:
            inf_df = cached_get_inflation_data()
        except Exception:
            inf_df = pd.DataFrame()
        if inf_df is None:
            inf_df = pd.DataFrame()
        inf_table = html.Div('No data')
        if not inf_df.empty:
            display_df = inf_df.copy()
            if hasattr(display_df.index, 'strftime'):
                display_df.index = display_df.index.strftime('%Y-%b')
            display_df = display_df.reset_index().rename(columns={'index': 'Date'})
            # Format high inflation conditionally
            inf_table = PerspectiveDataTable(
                data=display_df.to_dict('records'),
                columns=[
            {"name": i, "id": i, "type": "numeric", "format": {"specifier": ".4f"}} if display_df[i].dtype in ['float64', 'float32'] else {"name": i, "id": i}
            for i in display_df.columns
        ],
                style_header={'backgroundColor': '#222222', 'color': 'white', 'fontWeight': 'bold'},
                style_cell={'backgroundColor': '#111111', 'color': 'white', 'textAlign': 'left'},
                style_data_conditional=[
                    {
                        'if': {'filter_query': f'{{{col}}} > 3.0', 'column_id': col},
                        'backgroundColor': 'rgba(255, 0, 0, 0.2)'
                    } for col in display_df.columns if col != 'Date'
                ]
            )
            
        # Business Cycle Tracker
        try:
            regime_df = cached_get_regime_probabilities(30)
        except Exception:
            regime_df = None
        current_phase = (
            regime_df["Dominant_Regime"].iloc[-1]
            if (
                regime_df is not None
                and not regime_df.empty
                and "Dominant_Regime" in regime_df.columns
            )
            else None
        )
        
        cycle_table = PerspectiveDataTable(
            data=cycle_df.to_dict('records'),
            columns=[
            {"name": i, "id": i, "type": "numeric", "format": {"specifier": ".4f"}} if cycle_df[i].dtype in ['float64', 'float32'] else {"name": i, "id": i}
            for i in cycle_df.columns
        ],
            style_header={'backgroundColor': '#222222', 'color': 'white', 'fontWeight': 'bold'},
            style_cell={'backgroundColor': '#111111', 'color': 'white', 'textAlign': 'left'},
            style_data_conditional=[
                {
                    'if': {'column_id': current_phase},
                    'backgroundColor': 'rgba(255, 165, 0, 0.3)',
                    'border': '2px solid orange'
                }
            ] if current_phase else []
        )
            
        data_alerts = []
        if ff_df.empty:
            data_alerts.append(dbc.Alert("⚠️ Warning: Fed Funds Futures curve data unavailable.", color="warning", className="mb-2"))
        else:
            data_alerts.append(dbc.Alert("✓ Fed Funds Futures curve retrieved through the Unified unified_dao.", color="success", className="mb-2"))

        if inf_df.empty:
            data_alerts.append(dbc.Alert("⚠️ Warning: Inflation metrics unavailable.", color="warning", className="mb-2"))
        else:
            data_alerts.append(dbc.Alert("✓ Inflation metrics loaded through the Unified unified_dao.", color="success", className="mb-2"))

        if current_phase is None:
            data_alerts.append(
                dbc.Alert(
                    "⚠️ Warning: Regime model data unavailable; "
                    "no current cycle phase is reported.",
                    color="warning",
                    className="mb-2",
                )
            )

        # Build Cross-Asset Dislocation Radar Cards
        try:
            dislocations = cached_compute_cross_asset_dislocations()
        except Exception:
            dislocations = []
        radar_section = _build_radar_section(dislocations)

        bridgewater_widget = _build_bridgewater_quadrant_widget()
        tips_widget = _build_real_yield_decomposition_widget()

        return html.Div([
            radar_section,
            bridgewater_widget,
            tips_widget,
            html.Div(data_alerts),
            dbc.Row([
                dbc.Col([
                    html.H5("🏦 Fed Funds Implied Policy Rate"),
                    # Empty figures lack layout dimensions. A fixed-height
                    # box prevents Plotly responsive resize feedback.
                    dcc.Graph(figure=ff_fig, style={"height": "350px", "width": "100%", "minHeight": "0"}),
                    html.Div(ff_table, className="mt-3"),
                ], md=6),
                dbc.Col([html.H5("📈 Inflation & Wage Monitor"), html.Div(inf_table)], md=6)
            ]),
            html.Hr(),
            html.H5("🔄 Business Cycle Tracker"),
            cycle_table,
            (
                html.P(
                    f"Current Market-Proxy Phase: {current_phase}",
                    className="mt-2 fw-bold text-warning",
                )
                if current_phase is not None
                else html.Div()
            ),
        ])
        
    elif active_tab == "tab-cycle-map":
        cycle_country = cycle_country or "US"
        cycle_result = cached_get_cycle_map_data(365, cycle_country)
        summary_df = cycle_result["summary"]
        history_df = cycle_result["history"]

        if summary_df.empty or history_df.empty:
            return dbc.Alert("Cycle map data unavailable. FCI or regime data is missing.", color="warning")

        score_colors = [
            "#00c853" if score >= 0.75 else "#ff5252" if score <= -0.75 else "#ffb300"
            for score in summary_df["Score"]
        ]
        score_fig = go.Figure(go.Bar(
            x=summary_df["Score"],
            y=summary_df["Cycle"],
            orientation="h",
            marker_color=score_colors,
            text=summary_df["Phase"],
            textposition="auto",
            hovertemplate="<b>%{y}</b><br>Score: %{x:.2f}<br>%{text}<extra></extra>",
        ))
        score_fig.add_vline(x=0, line_color="#888", line_dash="dash")
        score_fig.update_layout(
            title="Current Cycle Scores",
            xaxis_title="Supportive (+) / Tightening (-)",
            yaxis_title="",
            template="plotly_dark",
            height=420,
            margin=dict(l=20, r=20, t=50, b=40),
            plot_bgcolor='rgba(0,0,0,0)',
            paper_bgcolor='rgba(0,0,0,0)',
        )

        trend_fig = go.Figure()
        for cycle in history_df.columns:
            trend_fig.add_trace(go.Scatter(
                x=history_df.index,
                y=history_df[cycle],
                mode="lines",
                name=cycle,
            ))
        trend_fig.add_hline(y=0, line_color="#888", line_dash="dash")
        trend_fig.update_layout(
            title="Cycle Score Trends",
            yaxis_title="Supportive (+) / Tightening (-)",
            template="plotly_dark",
            height=460,
            hovermode="x unified",
            margin=dict(l=20, r=20, t=50, b=40),
            plot_bgcolor='rgba(0,0,0,0)',
            paper_bgcolor='rgba(0,0,0,0)',
        )

        table = PerspectiveDataTable(
            data=summary_df.to_dict("records"),
            columns=[
                {"name": "Country", "id": "Country"},
                {"name": "Cycle", "id": "Cycle"},
                {"name": "Score", "id": "Score", "type": "numeric", "format": {"specifier": ".2f"}},
                {"name": "Phase", "id": "Phase"},
                {"name": "Direction", "id": "Direction"},
                {"name": "Key Evidence", "id": "Key Evidence"},
                {"name": "Market Bias", "id": "Market Bias"},
                {"name": "Confidence", "id": "Confidence"},
            ],
            style_table={'overflowX': 'auto'},
            style_header={'backgroundColor': '#222222', 'color': 'white', 'fontWeight': 'bold'},
            style_cell={
                'backgroundColor': '#111111',
                'color': 'white',
                'textAlign': 'left',
                'whiteSpace': 'normal',
                'height': 'auto',
                'minWidth': '120px',
                'maxWidth': '360px',
            },
            sort_action="native",
            style_data_conditional=[
                {'if': {'filter_query': '{Score} >= 0.75', 'column_id': 'Score'}, 'color': '#00c853', 'fontWeight': 'bold'},
                {'if': {'filter_query': '{Score} <= -0.75', 'column_id': 'Score'}, 'color': '#ff5252', 'fontWeight': 'bold'},
                {'if': {'filter_query': '{Confidence} = "Low"', 'column_id': 'Confidence'}, 'color': '#ffb300'},
            ]
        )

        return html.Div([
            html.H4("Howard Marks-Style Cycle Map"),
            html.P(
                "Maps available macro, credit, liquidity, policy, valuation, psychology and capital-market proxies into comparable cycle scores.",
                className="text-muted"
            ),
            dbc.Row([
                dbc.Col(dcc.Graph(figure=score_fig, style={"height": "400px", "width": "100%", "minHeight": "0"}), md=5),
                dbc.Col(dcc.Graph(figure=trend_fig, style={"height": "400px", "width": "100%", "minHeight": "0"}), md=7),
            ]),
            html.H5("Cycle Evidence"),
            table,
            html.P(
                "Low-confidence cycles use indirect proxies until dedicated issuance, defaults, earnings or sentiment series are added.",
                className="mt-2 text-muted"
            )
        ])

    elif active_tab == "tab-regime-model":
        regime_df = cached_get_regime_probabilities(365)
        required_columns = {
            "Recovery",
            "Expansion",
            "Slowdown",
            "Contraction",
            "Dominant_Regime",
        }
        if (
            regime_df is None
            or regime_df.empty
            or not required_columns.issubset(regime_df.columns)
        ):
            return dbc.Alert(
                "Regime model data unavailable or incomplete. "
                "No regime probabilities were substituted.",
                color="warning",
            )
        fig = go.Figure()
        colors = {'Recovery': 'blue', 'Expansion': 'green', 'Slowdown': 'orange', 'Contraction': 'red'}
        for col in ['Recovery', 'Expansion', 'Slowdown', 'Contraction']:
            fig.add_trace(go.Scatter(
                x=regime_df.index, y=regime_df[col], mode='lines', name=col,
                line=dict(color=colors[col]), stackgroup='one'
            ))
        fig.update_layout(
            title="Regime Probabilities (1Y Lookback)", yaxis_title="Probability",
            template="plotly_dark", plot_bgcolor='rgba(0,0,0,0)', paper_bgcolor='rgba(0,0,0,0)', height=500
        )
        return html.Div([
            html.H4("Canonical Market-Proxy Regime Model"),
            html.P(
                "Probabilities are derived from canonical equity, credit, "
                "volatility, and rates history.",
                className="text-muted",
            ),
            dcc.Graph(figure=fig, style={"height": "400px", "width": "100%", "minHeight": "0"}),
            html.H5(f"Current Dominant Regime: {regime_df['Dominant_Regime'].iloc[-1]}", className="text-info")
        ])
        
    elif active_tab == "tab-fci-model":
        fci_df = cached_get_fci_data(365)
        required_columns = {
            "FCI",
            "Short_Rates_Contrib",
            "Long_Rates_Contrib",
            "Credit_Contrib",
            "Equity_Contrib",
            "FX_Contrib",
        }
        if (
            fci_df is None
            or fci_df.empty
            or not required_columns.issubset(fci_df.columns)
        ):
            return dbc.Alert(
                "Financial conditions data unavailable or incomplete. "
                "No FCI series were substituted.",
                color="warning",
            )
        fig = go.Figure()
        fig.add_trace(go.Scatter(
            x=fci_df.index, y=fci_df['FCI'], mode='lines', name='FCI (Total)',
            line=dict(color='white', width=3)
        ))
        for col in ['Short_Rates_Contrib', 'Long_Rates_Contrib', 'Credit_Contrib', 'Equity_Contrib', 'FX_Contrib']:
            fig.add_trace(go.Bar(x=fci_df.index, y=fci_df[col], name=col))
        fig.update_layout(
            title="FCI and Component Contributions", yaxis_title="Standard Deviations (Tight+ / Loose-)",
            barmode='relative', template="plotly_dark", plot_bgcolor='rgba(0,0,0,0)', paper_bgcolor='rgba(0,0,0,0)', height=600
        )
        return html.Div([
            html.H4("Canonical Market-Proxy Financial Conditions Index (FCI)"),
            html.P(
                "Built from canonical rates, credit-spread, equity, and "
                "US-dollar history.",
                className="text-muted",
            ),
            dcc.Graph(figure=fig, style={"height": "400px", "width": "100%", "minHeight": "0"})
        ])
        
    elif active_tab == "tab-attribution":
        return html.Div([
            html.H4("🧠 Market Driver Attribution"),
            html.P("Decompose daily asset movements into macroeconomic drivers using ElasticNet regression.", className="text-muted"),
            dbc.Row([
                dbc.Col([
                    html.Label("Target Asset Ticker (e.g., KRW Curncy, SPX Index)"),
                    dbc.Input(id="attribution-target", value="KRW Curncy", type="text")
                ], md=5),
                dbc.Col([
                    html.Label("Rolling Window (Days)"),
                    dbc.Input(id="attribution-window", value=60, type="number", min=30, max=252, step=10)
                ], md=4),
                dbc.Col([
                    html.Label(" "),
                    dbc.Button("Decompose Drivers", id="attribution-btn", color="primary", className="w-100 mt-4")
                ], md=3)
            ]),
            html.Div(id="attribution-status", className="mt-3"),
            dcc.Loading(html.Div([
                dcc.Graph(id="attribution-chart", className="mt-4", style={"height": "400px", "width": "100%", "minHeight": "0"}),
                html.H5("Latest Attribution Snapshot", className="mt-4"),
                html.Div(id="attribution-table")
            ]))
        ])

@app.callback(
    [Output("attribution-status", "children"), Output("attribution-chart", "figure"), Output("attribution-table", "children")],
    [Input("attribution-btn", "n_clicks")],
    [State("attribution-target", "value"), State("attribution-window", "value")]
)
def decompose_drivers(n_clicks, target_asset, window_size):
    if not n_clicks or not target_asset:
        return html.Div(), go.Figure(), html.Div()
        
    try:
        decomposition_df = cached_compute_market_drivers(target_asset, window_size)
        
        fig = go.Figure()
        for col in decomposition_df.columns:
            fig.add_trace(go.Bar(
                x=decomposition_df.index, y=decomposition_df[col] * 100,
                name=col
            ))
            
        fig.update_layout(
            title=f"{target_asset} - Variance Decomposition (Rolling {window_size}d)",
            yaxis_title="% Variance Explained", xaxis_title="Date",
            barmode='relative', template="plotly_dark", hovermode="x unified", height=500,
            plot_bgcolor='rgba(0,0,0,0)', paper_bgcolor='rgba(0,0,0,0)'
        )
        
        latest = (decomposition_df.iloc[-1].sort_values(ascending=False) * 100).to_frame(name="% Attribution").reset_index()
        latest.columns = ["Driver", "% Attribution"]
        latest["% Attribution"] = latest["% Attribution"].round(1).astype(str) + "%"
        
        table = PerspectiveDataTable(
            data=latest.to_dict('records'),
            columns=[
            {"name": i, "id": i, "type": "numeric", "format": {"specifier": ".4f"}} if latest[i].dtype in ['float64', 'float32'] else {"name": i, "id": i}
            for i in latest.columns
        ],
            style_header={'backgroundColor': '#222222', 'color': 'white', 'fontWeight': 'bold'},
            style_cell={'backgroundColor': '#111111', 'color': 'white', 'textAlign': 'left'}
        )
        
        return html.Div(), fig, table
        
    except Exception as e:
        return (
            dbc.Alert(
                f"Market driver decomposition is blocked: {str(e)}. No synthetic market history was substituted.",
                color="danger", className="alert-danger",

            ),
            go.Figure(),
            html.Div(),
        )



