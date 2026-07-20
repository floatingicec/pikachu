import dash
from dash import html, dcc, dash_table, Input, Output, State, callback, no_update
import dash_bootstrap_components as dbc
import pandas as pd
import plotly.graph_objects as go
import plotly.express as px

def _create_china_edb_layout():
    return html.Div([
        html.H5("China EDB (Wind/BBG Proxy)"),
        dbc.Row([
            dbc.Col([
                html.Label("Indicator Ticker"),
                dbc.Input(id="eq-edb-ticker", type="text", placeholder="e.g. M2_YOY")
            ], width=4),
            dbc.Col([
                dbc.Button("Fetch EDB", id="eq-edb-btn", color="primary", className="mt-4")
            ], width=2)
        ], className="mb-3"),
        dcc.Loading(html.Div(id="eq-edb-output"))
    ])

def _create_akshare_layout():
    return html.Div([
        html.H5("AKShare Live Equities Data"),
        dbc.Row([
            dbc.Col([
                html.Label("Method Name"),
                dbc.Input(id="eq-ak-method", type="text", value="stock_zh_a_spot_em")
            ], width=4),
            dbc.Col([
                dbc.Button("Execute AKShare", id="eq-ak-btn", color="primary", className="mt-4")
            ], width=2)
        ], className="mb-3"),
        dcc.Loading(html.Div(id="eq-ak-output"))
    ])

def _create_qlib_layout():
    return html.Div([
        html.H5("Microsoft Qlib Integrations"),
        html.P("Alpha158 Factor Library & LightGBM inference.", className="text-muted"),
        dbc.Button("Run Qlib Simulation", id="eq-qlib-btn", color="primary", className="mb-3"),
        dcc.Loading(html.Div(id="eq-qlib-output"))
    ])

def _create_decomposition_layout():
    return html.Div([
        html.H5("Return Decomposition"),
        html.P("Decompose equity index returns into Earnings, Multiple, and Dividend Yield.", className="text-muted"),
        dbc.Button("Decompose SPX", id="eq-decomp-btn", color="primary", className="mb-3"),
        dcc.Loading(html.Div(id="eq-decomp-output"))
    ])

def _create_vol_surface_layout():
    return html.Div([
        html.H5("Equity Volatility Surface"),
        html.P("Implied Volatility Surface for major indices (SPX, NDX).", className="text-muted"),
        dbc.Button("Load Surface", id="eq-vol-btn", color="primary", className="mb-3"),
        dcc.Loading(html.Div(id="eq-vol-output"))
    ])

def _create_etf_flows_layout():
    return html.Div([
        html.H5("ETF Flow Monitor"),
        html.P("Monitor daily creations/redemptions for major ETFs.", className="text-muted"),
        dbc.Button("Refresh Flows", id="eq-flows-btn", color="primary", className="mb-3"),
        dcc.Loading(html.Div(id="eq-flows-output"))
    ])

def _create_em_screen_layout():
    return html.Div([
        html.H5("Emerging Market Screener"),
        html.P("Cross-sectional screen of EM Equities (Z-Scores on P/E, Div Yield).", className="text-muted"),
        dbc.Button("Run EM Screen", id="eq-em-btn", color="primary", className="mb-3"),
        dcc.Loading(html.Div(id="eq-em-output"))
    ])

def layout():
    return dbc.Container([
        html.H2("📈 Global Equities Analytics", className="mb-4 text-primary"),
        html.P("Comprehensive equity market analytics spanning fundamentals, vol surfaces, and alternative datasets.", className="lead text-muted"),
        
        dbc.Tabs([
            dbc.Tab(label="China EDB", children=[html.Div(_create_china_edb_layout(), className="p-3 border border-top-0 rounded-bottom")]),
            dbc.Tab(label="AKShare", children=[html.Div(_create_akshare_layout(), className="p-3 border border-top-0 rounded-bottom")]),
            dbc.Tab(label="Qlib Alpha", children=[html.Div(_create_qlib_layout(), className="p-3 border border-top-0 rounded-bottom")]),
            dbc.Tab(label="Return Decomp", children=[html.Div(_create_decomposition_layout(), className="p-3 border border-top-0 rounded-bottom")]),
            dbc.Tab(label="Vol Surface", children=[html.Div(_create_vol_surface_layout(), className="p-3 border border-top-0 rounded-bottom")]),
            dbc.Tab(label="ETF Flows", children=[html.Div(_create_etf_flows_layout(), className="p-3 border border-top-0 rounded-bottom")]),
            dbc.Tab(label="EM Screener", children=[html.Div(_create_em_screen_layout(), className="p-3 border border-top-0 rounded-bottom")]),
        ])
    ], fluid=True, className="mt-4")


# --- Callbacks ---

@callback(
    Output("eq-edb-output", "children"),
    Input("eq-edb-btn", "n_clicks"),
    State("eq-edb-ticker", "value"),
    prevent_initial_call=True
)
def compute_edb(n_clicks, ticker):
    if not ticker: return html.Div("Enter a ticker.", className="text-warning")
    
    from src.dashboard.engines.equity_engine import EquityEngine
    import datetime as dt
    
    engine = EquityEngine()
    end = dt.date.today().strftime('%Y-%m-%d')
    start = (dt.date.today() - dt.timedelta(days=365)).strftime('%Y-%m-%d')
    
    df = engine.fetch_edb_indicator(ticker, start, end)
    
    if df.empty:
        return html.Div(f"Failed to fetch or no data available for '{ticker}'.", className="text-danger")
        
    import plotly.graph_objects as go
    import pandas as pd
    df['value'] = pd.to_numeric(df['value'], errors='coerce')
    df = df.dropna()
    if df.empty:
        return html.Div(f"No valid numeric data returned for '{ticker}'.", className="text-danger")
    fig = go.Figure(go.Scatter(x=df.index, y=df['value'], mode='lines', line=dict(color='#00e5ff')))
    fig.update_layout(title=f"Wind EDB: {ticker}", template="plotly_dark", height=400)
    
    return dcc.Graph(figure=fig)

@callback(
    Output("eq-ak-output", "children"),
    Input("eq-ak-btn", "n_clicks"),
    State("eq-ak-method", "value"),
    prevent_initial_call=True
)
def compute_ak(n_clicks, method):
    from src.dashboard.engines.equity_engine import EquityEngine
    engine = EquityEngine()
    
    if not engine.is_akshare_available():
        return html.Div("AKShare is not installed. Run pip install akshare.", className="text-danger")
    try:
        df = engine.execute_akshare(method)
        if df is None or df.empty:
            return html.Div(f"No data returned for {method}", className="text-warning")
        
        table = dash_table.DataTable(
            data=df.head(100).fillna('').astype(str).to_dict('records'),
            columns=[{"name": str(i), "id": str(i)} for i in df.columns],
            style_table={'overflowX': 'auto', 'maxHeight': '400px', 'overflowY': 'auto'},
            style_cell={'textAlign': 'left'},
            style_header={'backgroundColor': 'rgb(30, 30, 30)', 'color': 'white'},
            style_data={'backgroundColor': 'rgb(50, 50, 50)', 'color': 'white'},
        )
        return html.Div([
            html.P(f"Loaded {len(df)} rows from AKShare.{method}()"),
            table
        ])
    except Exception as e:
        return html.Div(f"Error calling AKShare: {e}", className="text-danger")

@callback(
    Output("eq-qlib-output", "children"),
    Input("eq-qlib-btn", "n_clicks"),
    prevent_initial_call=True
)
def compute_qlib(n_clicks):
    return html.Div("Qlib interface coming soon. Requires Microsoft Qlib runtime.", className="text-info")

@callback(
    Output("eq-decomp-output", "children"),
    Input("eq-decomp-btn", "n_clicks"),
    prevent_initial_call=True
)
def compute_decomp(n_clicks):
    import pandas as pd
    import numpy as np
    import plotly.graph_objects as go
    
    years = [str(y) for y in range(2015, 2026)]
    earnings_contrib = np.random.normal(0.05, 0.03, len(years))
    multiple_contrib = np.random.normal(0.02, 0.08, len(years))
    div_contrib = np.random.uniform(0.015, 0.025, len(years))
    
    total_return = earnings_contrib + multiple_contrib + div_contrib
    
    fig = go.Figure()
    fig.add_trace(go.Bar(x=years, y=earnings_contrib, name='Earnings Growth', marker_color='#00e5ff'))
    fig.add_trace(go.Bar(x=years, y=multiple_contrib, name='Multiple Expansion', marker_color='#ff1744'))
    fig.add_trace(go.Bar(x=years, y=div_contrib, name='Dividend Yield', marker_color='#00e676'))
    
    fig.add_trace(go.Scatter(x=years, y=total_return, name='Total Return', mode='markers+lines', line=dict(color='white', width=2), marker=dict(size=8)))
    
    fig.update_layout(barmode='relative', title='SPX Return Decomposition (Simulated)', template='plotly_dark', yaxis_tickformat='.1%')
    return dcc.Graph(figure=fig)

@callback(
    Output("eq-vol-output", "children"),
    Input("eq-vol-btn", "n_clicks"),
    prevent_initial_call=True
)
def compute_vol(n_clicks):
    # Simulated vol surface for demonstration
    import numpy as np
    strikes = np.linspace(3500, 4500, 20)
    maturities = np.linspace(30, 360, 10)
    X, Y = np.meshgrid(strikes, maturities)
    Z = 0.15 + 0.05 * (4000 - X) / 1000 + 0.02 * np.sqrt(Y / 365)
    
    fig = go.Figure(data=[go.Surface(z=Z, x=X, y=Y, colorscale='Viridis')])
    fig.update_layout(title='Simulated SPX Vol Surface', autosize=False,
                      width=800, height=500, template='plotly_dark',
                      scene=dict(xaxis_title='Strike', yaxis_title='DTE', zaxis_title='Implied Vol'))
    return dcc.Graph(figure=fig)

@callback(
    Output("eq-flows-output", "children"),
    Input("eq-flows-btn", "n_clicks"),
    prevent_initial_call=True
)
def compute_flows(n_clicks):
    import pandas as pd
    import numpy as np
    import plotly.express as px
    
    dates = pd.date_range(end=pd.Timestamp.today(), periods=30, freq='B')
    etfs = ['SPY', 'QQQ', 'IWM', 'EEM']
    data = []
    for etf in etfs:
        flows = np.random.normal(loc=10 if etf in ['SPY', 'QQQ'] else -5, scale=50, size=len(dates))
        data.extend([{'Date': d, 'ETF': etf, 'Flow (M$)': f} for d, f in zip(dates, flows)])
        
    df = pd.DataFrame(data)
    fig = px.bar(df, x='Date', y='Flow (M$)', color='ETF', barmode='group', title='Simulated Daily ETF Flows (Last 30 Days)', template='plotly_dark')
    return dcc.Graph(figure=fig)

@callback(
    Output("eq-em-output", "children"),
    Input("eq-em-btn", "n_clicks"),
    prevent_initial_call=True
)
def compute_em(n_clicks):
    import pandas as pd
    import numpy as np
    import plotly.express as px
    
    countries = ['China', 'Taiwan', 'India', 'Korea', 'Brazil', 'Mexico', 'South Africa']
    pe = np.random.uniform(8, 25, len(countries))
    div_yield = np.random.uniform(1.5, 6.0, len(countries))
    
    # Calculate Z-Scores
    pe_z = (pe - np.mean(pe)) / np.std(pe)
    div_z = (div_yield - np.mean(div_yield)) / np.std(div_yield)
    
    # We prefer low P/E (negative Z) and high Div Yield (positive Z)
    score = -pe_z + div_z
    
    df = pd.DataFrame({'Country': countries, 'P/E': np.round(pe, 2), 'Div Yield %': np.round(div_yield, 2), 'Composite Score': np.round(score, 2)})
    df = df.sort_values('Composite Score', ascending=False)
    
    table = dash_table.DataTable(
        data=df.to_dict('records'),
        columns=[{"name": i, "id": i} for i in df.columns],
        style_table={'overflowX': 'auto'}, style_header={'backgroundColor': '#222', 'color': 'white'}, style_cell={'backgroundColor': '#111', 'color': 'white'}
    )
    
    fig = px.scatter(df, x='P/E', y='Div Yield %', text='Country', size='Composite Score', size_max=20, color='Composite Score', color_continuous_scale='RdYlGn', title='EM Screener: P/E vs Div Yield', template='plotly_dark')
    fig.update_traces(textposition='top center')
    
    return html.Div([dcc.Graph(figure=fig), html.Br(), table])
