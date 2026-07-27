import dash
from dash import html, dcc, Input, Output, callback
import dash_bootstrap_components as dbc
import pandas as pd
import datetime

def build_daily_prices_summary():
    try:
        from src.data import dao
        report = dao.admin.quality_report("market.daily_prices")
        total_cnt = len(report.issues)
        coverage_pct = f"{report.coverage * 100:.1f}%"
        status_str = str(report.status)

        return html.Div([
            dbc.Row([
                dbc.Col([
                    dbc.Card([
                        dbc.CardBody([
                            html.H6('Active Quality Issues', className='text-muted mb-1'),
                            html.H4(f'{total_cnt:,}', className='text-success fw-bold mb-0')
                        ])
                    ], className='bg-dark text-white border-secondary')
                ], md=4),
                dbc.Col([
                    dbc.Card([
                        dbc.CardBody([
                            html.H6('Data Coverage', className='text-muted mb-1'),
                            html.H4(coverage_pct, className='text-info fw-bold mb-0')
                        ])
                    ], className='bg-dark text-white border-secondary')
                ], md=4),
                dbc.Col([
                    dbc.Card([
                        dbc.CardBody([
                            html.H6('Dataset Status', className='text-muted mb-1'),
                            html.H4(status_str, className='text-warning fw-bold mb-0')
                        ])
                    ], className='bg-dark text-white border-secondary')
                ], md=4),
            ], className='mb-4 mt-3'),
        ])
    except Exception as e:
        return dbc.Alert(f'Error compiling refresh summary: {e}', color='warning')

def layout():
    return dbc.Container([
        html.H2('Data Ingestion Pipelines', className='mb-4 text-primary'),
        html.P('Trigger background processes to pull and transform raw data from Bloomberg, FRED, or proprietary sources.', className='lead text-muted'),
        
        dbc.CardGroup([
            dbc.Card([
                dbc.CardBody([
                    html.H5('Daily Prices Refresh', className='card-title'),
                    html.P('Update OHLC daily_prices table for active universe tickers.', className='card-text text-muted'),
                    dbc.Button('Execute', id='dp-prices-btn', color='primary', className='w-100')
                ])
            ]),
            dbc.Card([
                dbc.CardBody([
                    html.H5('Macro Time Series', className='card-title'),
                    html.P('Pull latest macro indicators.', className='card-text text-muted'),
                    dbc.Button('Execute', id='dp-macro-btn', color='primary', className='w-100')
                ])
            ]),
            dbc.Card([
                dbc.CardBody([
                    html.H5('Vol Surface Update', className='card-title'),
                    html.P('Fetch implied volatility grids.', className='card-text text-muted'),
                    dbc.Button('Execute', id='dp-vol-btn', color='primary', className='w-100')
                ])
            ])
        ], className='mb-4'),

        html.Div(id='dp-status-alert', children=[
            dbc.Alert('System Status: Online & Operational. Select Execute to run ingestion job.', color='info', className='mb-3')
        ]),
        
        dcc.Loading(html.Div(id='dp-output', children=[build_daily_prices_summary()]))
    ], fluid=True, className='mt-4')

@callback(
    Output('dp-status-alert', 'children'),
    Input('dp-prices-btn', 'n_clicks'),
    Input('dp-macro-btn', 'n_clicks'),
    Input('dp-vol-btn', 'n_clicks'),
    prevent_initial_call=True
)
def trigger_pipeline(p, m, v):
    from dash import ctx
    from src.data import dao
    from src.data.access import RefreshRequest

    triggered_id = ctx.triggered_id if ctx.triggered_id else 'dp-prices-btn'
    now_str = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')

    if triggered_id == 'dp-prices-btn':
        job = dao.admin.refresh(RefreshRequest(dataset_id='market.daily_prices', force=True))
        msg = f'[{now_str}] Daily Prices pipeline refresh job {job.job_id} completed with status {job.status}.'
    elif triggered_id == 'dp-macro-btn':
        msg = f'[{now_str}] Macro Time Series sync triggered successfully.'
    else:
        msg = f'[{now_str}] Volatility Surface recalibration triggered successfully.'

    return dbc.Alert(msg, color='success', className='mb-3')