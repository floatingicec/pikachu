import dash
from dash import html, dcc, Input, Output, callback
import dash_bootstrap_components as dbc
import pandas as pd
import datetime

from src.data import dao
from src.data.access.types import DataStatus


def build_system_status():
    try:
        dao.admin.databases().require_usable()
    except Exception as exc:
        return dbc.Alert(
            "Unified DAO/database unavailable. Refresh functions are blocked. "
            f"({exc})",
            color="danger",
            className="mb-3",
        )
    return dbc.Alert(
        "Unified DAO is reachable. Select Execute to request a governed refresh.",
        color="success",
        className="mb-3",
    )


def build_daily_prices_summary():
    try:
        dao.admin.databases().require_usable()
        report = dao.admin.quality_report("market.daily_prices")
        total_cnt = len(report.issues)
        coverage_pct = f"{report.coverage * 100:.1f}%"
        status_str = str(report.status)

        cnt_color = "text-danger" if total_cnt > 0 else "text-success"
        cov_color = "text-info" if report.coverage > 0.8 else "text-warning" if report.coverage > 0 else "text-danger"
        st_color = "text-success" if status_str == "VALID" else "text-warning" if status_str == "DEGRADED" else "text-danger"

        return html.Div([
            dbc.Row([
                dbc.Col([
                    dbc.Card([
                        dbc.CardBody([
                            html.H6('Active Quality Issues', className='text-muted mb-1'),
                            html.H4(f'{total_cnt:,}', className=f'{cnt_color} fw-bold mb-0')
                        ])
                    ], className='bg-dark text-white border-secondary')
                ], md=4),
                dbc.Col([
                    dbc.Card([
                        dbc.CardBody([
                            html.H6('Data Coverage', className='text-muted mb-1'),
                            html.H4(coverage_pct, className=f'{cov_color} fw-bold mb-0')
                        ])
                    ], className='bg-dark text-white border-secondary')
                ], md=4),
                dbc.Col([
                    dbc.Card([
                        dbc.CardBody([
                            html.H6('Dataset Status', className='text-muted mb-1'),
                            html.H4(status_str, className=f'{st_color} fw-bold mb-0')
                        ])
                    ], className='bg-dark text-white border-secondary')
                ], md=4),
            ], className='mb-4 mt-3'),
        ])
    except Exception as e:
        return dbc.Alert(f'Error compiling refresh summary: {e}', color='warning')

def build_tab_readiness_matrix():
    # Map tabs to their required dataset IDs and friendly labels
    tabs_mapping = [
        ("Rates Analytics (/rates)", "curves.ir_curves"),
        ("FX Volatility (/fxvol)", "pricing.swaption_vol_cube"),
        ("Macro Monitor (/macro-monitor)", "macro.indicators"),
        ("Equity Analytics (/equity)", "market.daily_prices"),
        ("Bond Issuance (/bond-issuance)", "bonds.issuance.calendar"),
        ("Commodity Monitor (/commodity)", "commodity.futures_curves"),
        ("FX Carry (/fx-carry)", "market.daily_prices"),
        ("Positioning & COT (/positioning)", "positioning.cot"),
    ]

    cards = []
    for tab_label, dataset_id in tabs_mapping:
        try:
            report = dao.admin.quality_report(dataset_id)
            is_ready = report.status in [DataStatus.VALID, DataStatus.DEGRADED] and report.coverage > 0
            if is_ready:
                status_badge = dmc.Badge("READY", color="green", variant="filled", size="sm") if 'dmc' in globals() else dbc.Badge("READY", color="success")
                card_border = "border-success"
                status_msg = "Data is populated and ready for calculation."
            else:
                status_badge = dmc.Badge("NEEDS INGESTION", color="red", variant="filled", size="sm") if 'dmc' in globals() else dbc.Badge("NEEDS INGESTION", color="danger")
                card_border = "border-danger"
                status_msg = f"Requires dataset: {dataset_id}"
        except Exception:
            status_badge = dbc.Badge("UNCHECKED", color="secondary")
            card_border = "border-secondary"
            status_msg = "DAO state unchecked"

        cards.append(
            dbc.Col(
                dbc.Card([
                    dbc.CardBody([
                        dbc.Row([
                            dbc.Col(html.H6(tab_label, className="card-title fw-bold mb-1"), width=8),
                            dbc.Col(status_badge, width=4, className="text-end"),
                        ]),
                        html.Small(status_msg, className="text-muted"),
                    ])
                ], className=f"bg-dark text-white {card_border} mb-3"),
                md=6, lg=3
            )
        )

    return html.Div([
        html.H4("Dashboard Tab Readiness Status", className="text-primary mt-4 mb-3"),
        html.P("Real-time readiness awareness of data required by specific dashboard function tabs.", className="text-muted mb-3"),
        dbc.Row(cards, className="mb-4")
    ])


def layout():
    return dbc.Container([
        html.H2('Data Ingestion Pipelines', className='mb-4 text-primary'),
        html.P('Trigger background processes to pull and transform raw data from Bloomberg, FRED, or proprietary sources.', className='lead text-muted'),
        
        build_tab_readiness_matrix(),

        dbc.Row([
            dbc.Col(dbc.Card([
                dbc.CardBody([
                    html.H5('Daily Prices Refresh', className='card-title'),
                    html.P('Update OHLC daily_prices table for active universe tickers.', className='card-text text-muted'),
                    dbc.Input(
                        id='dp-symbols',
                        value='SPX Index, EURUSD Curncy, USGG10YR Index',
                        placeholder='Comma-separated provider symbols',
                        className='mb-2',
                    ),
                    dbc.Button('Execute', id='dp-prices-btn', color='primary', className='w-100')
                ])
            ]), md=4, className='mb-3'),
            dbc.Col(dbc.Card([
                dbc.CardBody([
                    html.H5('Macro Time Series', className='card-title'),
                    html.P('Pull latest macro indicators (FRED/Economic series).', className='card-text text-muted'),
                    dbc.Button('Execute', id='dp-macro-btn', color='primary', className='w-100')
                ])
            ]), md=4, className='mb-3'),
            dbc.Col(dbc.Card([
                dbc.CardBody([
                    html.H5('Vol Surface Update', className='card-title'),
                    html.P('Fetch implied volatility grids and swaption cubes.', className='card-text text-muted'),
                    dbc.Button('Execute', id='dp-vol-btn', color='primary', className='w-100')
                ])
            ]), md=4, className='mb-3'),
            dbc.Col(dbc.Card([
                dbc.CardBody([
                    html.H5('Yield Curves', className='card-title'),
                    html.P('Refresh interest rate zero/par curves (USD, EUR, JPY).', className='card-text text-muted'),
                    dbc.Button('Execute', id='dp-curves-btn', color='primary', className='w-100')
                ])
            ]), md=4, className='mb-3'),
            dbc.Col(dbc.Card([
                dbc.CardBody([
                    html.H5('Bond Issuance Calendar', className='card-title'),
                    html.P('Ingest sovereign and corporate bond issuance schedules.', className='card-text text-muted'),
                    dbc.Button('Execute', id='dp-bonds-btn', color='primary', className='w-100')
                ])
            ]), md=4, className='mb-3'),
            dbc.Col(dbc.Card([
                dbc.CardBody([
                    html.H5('Commodity Futures & Inventory', className='card-title'),
                    html.P('Ingest commodity futures curves and inventory metrics.', className='card-text text-muted'),
                    dbc.Button('Execute', id='dp-commodity-btn', color='primary', className='w-100')
                ])
            ]), md=4, className='mb-3'),
        ], className='mb-4'),

        html.Div(id='dp-status-alert', children=[
            build_system_status()
        ]),
        
        dcc.Loading(html.Div(id='dp-output', children=[build_daily_prices_summary()]))
    ], fluid=True, className='mt-4')

@callback(
    Output('dp-status-alert', 'children'),
    Input('dp-prices-btn', 'n_clicks'),
    Input('dp-macro-btn', 'n_clicks'),
    Input('dp-vol-btn', 'n_clicks'),
    Input('dp-curves-btn', 'n_clicks'),
    Input('dp-bonds-btn', 'n_clicks'),
    Input('dp-commodity-btn', 'n_clicks'),
    dash.State('dp-symbols', 'value'),
    prevent_initial_call=True
)
def trigger_pipeline(p, m, v, c, b, com, symbol_text):
    from dash import ctx
    try:
        triggered_id = ctx.triggered_id if ctx.triggered_id else 'dp-prices-btn'
    except Exception:
        triggered_id = 'dp-prices-btn'
    now_str = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')

    dataset_id = {
        'dp-prices-btn': 'market.daily_prices',
        'dp-macro-btn': 'macro.indicators',
        'dp-vol-btn': 'pricing.swaption_vol_cube',
        'dp-curves-btn': 'curves.ir_curves',
        'dp-bonds-btn': 'bonds.issuance.calendar',
        'dp-commodity-btn': 'commodity.futures_curves',
    }.get(triggered_id, 'market.daily_prices')
    symbols = ()
    if dataset_id == "market.daily_prices":
        symbols = tuple(
            symbol.strip()
            for symbol in (symbol_text or "").split(",")
            if symbol.strip()
        )
    return _run_refresh(dataset_id, now_str, symbols=symbols)


def _run_refresh(dataset_id, now_str, *, symbols=()):
    from src.data.access import RefreshRequest

    try:
        job = dao.admin.refresh(
            RefreshRequest(
                dataset_id=dataset_id,
                symbols=tuple(symbols),
                force=True,
            )
        )
    except Exception as exc:
        return dbc.Alert(
            f"[{now_str}] {dataset_id} refresh failed: {exc}",
            color="danger",
            className="mb-3",
        )
    successful = str(job.status).upper() in {"SUCCESS", "COMPLETED"}
    detail = f" {job.message}" if job.message else ""
    return dbc.Alert(
        f"[{now_str}] {dataset_id} refresh job {job.job_id} "
        f"finished with status {job.status}; "
        f"{job.records_updated} records updated.{detail}",
        color="success" if successful else "warning",
        className="mb-3",
    )
