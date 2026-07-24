from dash import html, dcc
import dash_bootstrap_components as dbc
from dash_iconify import DashIconify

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
