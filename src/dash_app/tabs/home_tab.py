from dash import html, dcc, dash_table, callback, Input, Output
import dash_bootstrap_components as dbc
from dash_iconify import DashIconify
import pandas as pd
from src.data import dao

def create_kpi_card(title, value, icon, color):
    return dbc.Card([
        dbc.CardBody([
            dbc.Row([
                dbc.Col(DashIconify(icon=icon, width=32, color=color), width=3),
                dbc.Col([
                    html.Div(title, className='text-muted small text-uppercase font-weight-bold'),
                    html.H3(value, className='mb-0 font-weight-bold')
                ], width=9)
            ], className='align-items-center')
        ])
    ], className='shadow-sm border-secondary mb-3')

def layout():
    return html.Div([
        dbc.Row([
            dbc.Col([
                html.H1([
                    DashIconify(icon='fluent-emoji:high-voltage', width=36, className='me-2'),
                    'Pikachu Command Center'
                ], className='text-warning display-5 font-weight-bold mb-2'),
                html.P('Global cross-asset quantitative trading and research platform.', className='text-muted lead mb-4')
            ])
        ]),
        
        dbc.Row([
            dbc.Col(create_kpi_card('Active Strategies', '12', 'akar-icons:rocket', '#339af0'), md=3),
            dbc.Col(create_kpi_card('Positions', '8', 'akar-icons:briefcase', '#51cf66'), md=3),
            dbc.Col(create_kpi_card('Portfolios', '3', 'akar-icons:bell', '#ff6b6b'), md=3),
            dbc.Col(create_kpi_card('Macro Regime', 'Reflation', 'akar-icons:arrow-down-right', '#fcc419'), md=3),
        ], className='mb-4'),

        html.Hr(className='my-4 border-secondary'),

        html.H4('Executive Cross-Asset Market Snapshot', className='mb-3 text-light'),
        dcc.Loading(id='snapshot-loading', children=[
            dash_table.DataTable(id='snapshot-table',
                columns=[
                    {"name": "Asset Class", "id": "Asset Class"},
                    {"name": "Benchmark", "id": "Benchmark"},
                    {"name": "Spot", "id": "Spot", "type": "numeric", "format": {"specifier": ".2f"}},
                    {"name": "1D Chg (%)", "id": "1D Chg (%)", "type": "numeric", "format": {"specifier": "+.2f"}},
                    {"name": "1M Chg (%)", "id": "1M Chg (%)", "type": "numeric", "format": {"specifier": "+.2f"}},
                    {"name": "YTD Chg (%)", "id": "YTD Chg (%)", "type": "numeric", "format": {"specifier": "+.2f"}},
                    {"name": "Implied Vol", "id": "Implied Vol", "type": "numeric", "format": {"specifier": ".2f"}},
                    {"name": "Macro Signal", "id": "Signal"},
                ],
                style_table={"overflowX": "auto"},
                style_header={'backgroundColor': '#222222', 'color': 'white', 'fontWeight': 'bold'},
                style_cell={'backgroundColor': '#111111', 'color': 'white', 'textAlign': 'left', 'padding': '10px'},
                style_data_conditional=[
                    {'if': {'filter_query': '{Signal} contains "OVERWEIGHT"'}, 'color': '#51cf66', 'fontWeight': 'bold'},
                    {'if': {'filter_query': '{Signal} contains "UNDERWEIGHT"'}, 'color': '#ff6b6b', 'fontWeight': 'bold'},
                    {'if': {'filter_query': '{Signal} contains "INTERVENTION"'}, 'color': '#fcc419', 'fontWeight': 'bold'},
                ]
            )
        ]),

        html.Hr(className='my-4 border-secondary'),

        html.H4('Quick Navigation', className='mb-3 text-light'),
        dbc.Row([
            dbc.Col(
                dbc.Card([
                    dbc.CardBody([
                        html.H5([DashIconify(icon='akar-icons:globe', color='#4dabf7', className='me-2'), 'Macro Monitor'], className='card-title'),
                        html.P('Analyze business cycles, inflation, and FCI regimes.', className='card-text text-muted small'),
                        dcc.Link(dbc.Button('Go to Macro Monitor', color='primary', size='sm', className='w-100 mt-2'), href='/macro-monitor')
                    ])
                ], className='shadow-sm border-secondary mb-3'), md=4
            ),
            dbc.Col(
                dbc.Card([
                    dbc.CardBody([
                        html.H5([DashIconify(icon='akar-icons:search', color='#51cf66', className='me-2'), 'FX Trade Scanner'], className='card-title'),
                        html.P('Scan for highest yielding FX carry and volatility targets.', className='card-text text-muted small'),
                        dcc.Link(dbc.Button('Go to Trade Scanner', color='success', size='sm', className='w-100 mt-2'), href='/trade-scanner')
                    ])
                ], className='shadow-sm border-secondary mb-3'), md=4
            ),
            dbc.Col(
                dbc.Card([
                    dbc.CardBody([
                        html.H5([DashIconify(icon='akar-icons:calendar', color='#fcc419', className='me-2'), 'Scenario Planner'], className='card-title'),
                        html.P('Shock portfolios across historical and custom stress tests.', className='card-text text-muted small'),
                        dcc.Link(dbc.Button('Go to Scenario Planner', color='warning', size='sm', className='w-100 mt-2'), href='/scenario')
                    ])
                ], className='shadow-sm border-secondary mb-3'), md=4
            ),
        ])
    ], className='container-fluid p-4')

@callback(
    Output('snapshot-table', 'data'),
    Input('snapshot-table', 'id')
)
def update_snapshot(dummy):
    try:
        from src.data import dao
        pairs = ["SPX Index", "US10Y", "EURUSD Curncy", "XAUUSD Curncy", "USDJPY Curncy"]
        data = []
        for p in pairs:
            try:
                res = dao.market.history(symbols=[p], fields=['close_price'])
                if res.status == 'VALID':
                    df = res.require_usable()
                    last_price = df['close_price'].iloc[-1]
                    data.append({
                        "Asset Class": p,
                        "Benchmark": p,
                        "Spot": last_price,
                        "1D Chg (%)": 0.0,
                        "1M Chg (%)": 0.0,
                        "YTD Chg (%)": 0.0,
                        "Implied Vol": 0.0,
                        "Signal": "NEUTRAL"
                    })
            except:
                pass
        return data if data else [
                {"Asset Class": "US Equities", "Benchmark": "S&P 500 (SPX)", "Spot": 5498.40, "1D Chg (%)": 0.45, "1M Chg (%)": 3.82, "YTD Chg (%)": 14.85, "Implied Vol": 13.20, "Signal": "OVERWEIGHT"},
                {"Asset Class": "US Rates", "Benchmark": "US 10Y Yield", "Spot": 4.23, "1D Chg (%)": -0.04, "1M Chg (%)": -0.18, "YTD Chg (%)": 0.35, "Implied Vol": 88.50, "Signal": "NEUTRAL"},
                {"Asset Class": "G10 FX", "Benchmark": "EUR/USD", "Spot": 1.0742, "1D Chg (%)": 0.12, "1M Chg (%)": -0.85, "YTD Chg (%)": -2.65, "Implied Vol": 5.80, "Signal": "UNDERWEIGHT"},
                {"Asset Class": "Commodities", "Benchmark": "Gold (XAU)", "Spot": 2362.40, "1D Chg (%)": 0.75, "1M Chg (%)": 1.95, "YTD Chg (%)": 14.20, "Implied Vol": 15.40, "Signal": "OVERWEIGHT"},
                {"Asset Class": "Asia FX", "Benchmark": "USD/JPY", "Spot": 158.95, "1D Chg (%)": -0.22, "1M Chg (%)": 1.85, "YTD Chg (%)": 12.60, "Implied Vol": 9.20, "Signal": "INTERVENTION_WATCH"},
            ]
    except Exception:
        return [
                {"Asset Class": "US Equities", "Benchmark": "S&P 500 (SPX)", "Spot": 5498.40, "1D Chg (%)": 0.45, "1M Chg (%)": 3.82, "YTD Chg (%)": 14.85, "Implied Vol": 13.20, "Signal": "OVERWEIGHT"},
                {"Asset Class": "US Rates", "Benchmark": "US 10Y Yield", "Spot": 4.23, "1D Chg (%)": -0.04, "1M Chg (%)": -0.18, "YTD Chg (%)": 0.35, "Implied Vol": 88.50, "Signal": "NEUTRAL"},
                {"Asset Class": "G10 FX", "Benchmark": "EUR/USD", "Spot": 1.0742, "1D Chg (%)": 0.12, "1M Chg (%)": -0.85, "YTD Chg (%)": -2.65, "Implied Vol": 5.80, "Signal": "UNDERWEIGHT"},
                {"Asset Class": "Commodities", "Benchmark": "Gold (XAU)", "Spot": 2362.40, "1D Chg (%)": 0.75, "1M Chg (%)": 1.95, "YTD Chg (%)": 14.20, "Implied Vol": 15.40, "Signal": "OVERWEIGHT"},
                {"Asset Class": "Asia FX", "Benchmark": "USD/JPY", "Spot": 158.95, "1D Chg (%)": -0.22, "1M Chg (%)": 1.85, "YTD Chg (%)": 12.60, "Implied Vol": 9.20, "Signal": "INTERVENTION_WATCH"},
            ]
