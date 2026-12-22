import base64
import io
import ast
import traceback
import pandas as pd
import numpy as np
import plotly.graph_objects as go
from dash import html, dcc, dash_table, Input, Output, State, callback, ctx
from src.dash_app.components.perspective_grid import PerspectiveDataTable
import dash_bootstrap_components as dbc
from src.data import dao, unified_dao
from src.data.access import DataStatus
from src.analytics.engines.data_analysis_engine import DataAnalysisEngine

engine = DataAnalysisEngine()

def _safe_data(res):
    if hasattr(res, 'require_usable'):
        return res.require_usable()
    if hasattr(res, 'data') and res.data is not None:
        return res.data
    return pd.DataFrame()

def _unavailable_option(label):
    return {'label': f'{label} — review Data Hub warnings', 'value': '__unavailable__', 'disabled': True}

SAMPLE_MODES = [
    {'label': 'Database (via DataHub)', 'value': 'db'},
    {'label': 'USD/JPY Market Data (DAO)', 'value': 'sample'},
    {'label': 'Upload CSV', 'value': 'csv'}
]

ANALYSIS_MODES = [
    'Risk Scoring (VAR)',
    'Historical Event Analysis',
    'Momentum Analysis',
    'Stress Test',
    'JPY Intervention Detector',
    'Bubble Detection'
]

def _create_data_table(result_df: pd.DataFrame, max_rows: int = 50) -> dash_table.DataTable:
    if result_df.empty:
        return PerspectiveDataTable(data=[], columns=[])
    if not isinstance(result_df.index, pd.RangeIndex) or result_df.index.name:
        res_reset = result_df.reset_index()
        if "index" in res_reset.columns:
            res_reset = res_reset.rename(columns={"index": "Period / Key"})
    else:
        res_reset = result_df
    if not isinstance(res_reset, pd.DataFrame):
        res_reset = pd.DataFrame(res_reset)
    cols = []
    for col in res_reset.columns:
        col_str = str(col)
        if pd.api.types.is_float_dtype(res_reset[col]):
            cols.append({'name': col_str, 'id': col_str, 'type': 'numeric', 'format': {'specifier': '.4f'}})
        elif pd.api.types.is_integer_dtype(res_reset[col]):
            cols.append({'name': col_str, 'id': col_str, 'type': 'numeric', 'format': {'specifier': 'd'}})
        else:
            cols.append({'name': col_str, 'id': col_str})
    return PerspectiveDataTable(
        data=res_reset.head(max_rows).to_dict('records'),
        columns=cols,
        page_size=10,
        style_header={'backgroundColor': '#222222', 'color': 'white', 'fontWeight': 'bold'},
        style_cell={'backgroundColor': '#111111', 'color': 'white', 'textAlign': 'left', 'padding': '6px'},
        style_table={'overflowX': 'auto'}
    )

DA_STORE = dcc.Store(id='da-data-store', data=None)

def layout():
    return html.Div([
        DA_STORE,
        html.H3('Data Analysis'),
        html.P('Quantitative research workbench powered by the DataHub (DAO) layer and analytical engines.', className='text-muted'),
        html.Hr(),
        dbc.Row([
            dbc.Col([
                html.Label('Data Source'),
                dcc.Dropdown(id='da-source', options=SAMPLE_MODES, value='sample', className='text-light')
            ], md=4),
            dbc.Col([
                html.Label('Database'),
                dcc.Dropdown(id='da-database', className='text-light')
            ], md=3),
            dbc.Col([
                html.Label('Table'),
                dcc.Dropdown(id='da-table', className='text-light')
            ], md=3),
            dbc.Col([
                html.Label('Row Limit'),
                dbc.Input(id='da-limit', type='number', value=2000, min=100, max=50000, step=100)
            ], md=2)
        ], className='mb-3'),
        html.Div(id='da-database-catalog-status'),
        html.Div(id='da-table-catalog-status'),
        dbc.Row([
            dbc.Col([
                html.Div(id='da-load-ui', className='mb-2'),
                dcc.Upload(
                    id='da-csv-upload',
                    children=html.Div(['Drag & Drop or ', html.A('Select CSV file')]),
                    style={
                        'width': '100%',
                        'height': '60px',
                        'lineHeight': '60px',
                        'borderWidth': '1px',
                        'borderStyle': 'dashed',
                        'borderRadius': '5px',
                        'textAlign': 'center',
                        'backgroundColor': '#1a1a1a',
                        'color': '#cccccc',
                        'display': 'none'
                    }
                ),
                dbc.Button('Load Data', id='da-load-btn', color='primary')
            ])
        ], className='mb-3'),
        html.Div(id='da-status'),
        dcc.Loading(html.Div(id='da-data-preview', children=[], className='mb-4')),
        html.Hr(),
        html.H4('Analysis Tools'),
        dcc.Dropdown(
            id='da-analysis-type',
            options=[{'label': m, 'value': m} for m in ANALYSIS_MODES],
            value='Risk Scoring (VAR)',
            className='text-dark mb-3'
        ),
        html.Div(id='da-analysis-controls'),
        html.Div(id='da-analysis-results'),
        html.Hr(),
        html.H4('Multi-Asset Cross-Correlation, Rolling Vol & Summary Stats'),
        html.P('Compare return correlations, annualized volatility, and Sharpe across multiple canonical tickers.', className='text-muted small'),
        dbc.Row([
            dbc.Col([
                dcc.Dropdown(
                    id='da-multi-tickers',
                    options=[
                        {'label': s, 'value': s}
                        for s in ['USDJPY Curncy', 'EURUSD Curncy', 'USDCNH Curncy', 'GBPUSD Curncy', 'SPX Index', 'NDX Index', 'USGG10YR Index', 'XAU Curncy', 'CL1 Comdty']
                    ],
                    value=['USDJPY Curncy', 'EURUSD Curncy', 'USDCNH Curncy', 'SPX Index', 'USGG10YR Index', 'XAU Curncy'],
                    multi=True,
                    className='text-dark',
                )
            ], md=9),
            dbc.Col([
                dbc.Button('Run Cross-Asset Stats', id='da-multi-btn', color='info', className='w-100')
            ], md=3),
        ], className='mb-3 g-2'),
        dcc.Loading(html.Div(id='da-multi-output')),
    ])

@callback(
    Output('da-database', 'options'),
    Output('da-database', 'value'),
    Output('da-database-catalog-status', 'children'),
    Input('da-source', 'value')
)
def populate_databases(source):
    if source == 'sample':
        return ([], None, dbc.Alert('USD/JPY market data via Unified DAO selected. Click "Load Data" to fetch institutional price series.', color='info', className='py-2 my-1'))
    if source != 'db':
        return ([], None, html.Div())
    try:
        active_dao = globals().get('dao', None) or unified_dao
        dbs = _safe_data(active_dao.admin.databases())
    except Exception:
        return ([_unavailable_option('Database catalog unavailable')], None, dbc.Alert('Database catalog unavailable from the unified unified_dao. Database-backed analysis is blocked; review Data Hub warnings.', color='danger'))
    if hasattr(dbs, 'empty') and dbs.empty or not dbs:
        return ([_unavailable_option('Database catalog unavailable')], None, dbc.Alert('Database catalog unavailable from the unified unified_dao. Database-backed analysis is blocked; review Data Hub warnings.', color='danger'))
    opts = [{'label': db, 'value': db} for db in dbs]
    if not opts:
        return ([], None, dbc.Alert('The unified DAO returned an empty database catalog. Database-backed analysis is blocked.', color='warning'))
    return (opts, opts[0]['value'], html.Div())

@callback(
    Output('da-table', 'options'),
    Output('da-table', 'value'),
    Output('da-table-catalog-status', 'children'),
    Input('da-database', 'value')
)
def populate_tables(db_name):
    if not db_name or db_name == '__unavailable__':
        return ([], None, html.Div())
    try:
        active_dao = globals().get('dao', None) or unified_dao
        tables = _safe_data(active_dao.admin.tables(db_name))
    except Exception:
        return ([_unavailable_option('Table catalog unavailable')], None, dbc.Alert(f'Table catalog unavailable for {db_name} from the unified unified_dao. Database-backed analysis is blocked.', color='danger'))
    if hasattr(tables, 'empty') and tables.empty or not tables:
        return ([_unavailable_option('Table catalog unavailable')], None, dbc.Alert(f'Table catalog unavailable for {db_name} from the unified unified_dao. Database-backed analysis is blocked.', color='danger'))
    opts = [{'label': t, 'value': t} for t in tables]
    if not opts:
        return ([], None, dbc.Alert(f'The unified DAO returned no tables for {db_name}. Database-backed analysis is blocked.', color='warning'))
    return (opts, opts[0]['value'], html.Div())

@callback(
    Output('da-load-ui', 'children'),
    Output('da-csv-upload', 'style'),
    Input('da-source', 'value')
)
def render_load_ui(source):
    if source == 'csv':
        upload_style = {
            'width': '100%',
            'height': '60px',
            'lineHeight': '60px',
            'borderWidth': '1px',
            'borderStyle': 'dashed',
            'borderRadius': '5px',
            'textAlign': 'center',
            'backgroundColor': '#1a1a1a',
            'color': '#cccccc',
            'display': 'block',
            'marginBottom': '10px'
        }
        return (
            dbc.Alert('Upload a CSV file with date and price columns for research analysis.', color='secondary', className='py-1 mb-2'),
            upload_style
        )
    upload_style = {'display': 'none'}
    if source == 'sample':
        return (
            dbc.Alert('Institutional market data loader (USD/JPY series via Unified DAO).', color='info', className='py-2 mb-2'),
            upload_style
        )
    return (html.Div(), upload_style)

def _parse_csv_contents(contents, filename):
    try:
        content_type, content_string = contents.split(',')
        decoded = base64.b64decode(content_string)
        df = pd.read_csv(io.StringIO(decoded.decode('utf-8', errors='replace')))
        for dt_candidate in ['datetime', 'Date', 'date', 'Timestamp', 'time']:
            if dt_candidate in df.columns:
                df[dt_candidate] = pd.to_datetime(df[dt_candidate], errors='coerce')
                df = df.dropna(subset=[dt_candidate]).sort_values(by=dt_candidate).reset_index(drop=True)
                break
        return df, None
    except Exception as e:
        return None, str(e)

@callback(
    Output('da-data-store', 'data'),
    Output('da-status', 'children'),
    Input('da-load-btn', 'n_clicks'),
    State('da-source', 'value'),
    State('da-database', 'value'),
    State('da-table', 'value'),
    State('da-limit', 'value'),
    State('da-csv-upload', 'contents'),
    State('da-csv-upload', 'filename'),
    prevent_initial_call=False
)
def load_data(n_clicks, source, db_name, table_name, limit, csv_contents=None, csv_filename=None, ticker='USDJPY'):
    if source == 'sample':
        target_ticker = ticker or 'USDJPY'
        try:
            from datetime import date
            from src.data.access.live_helpers import load_live_history
            res = load_live_history(
                unified_dao,
                symbols=(target_ticker,),
                start=date(2023, 1, 1),
                end=date.today(),
            )
            df = _safe_data(res)
            if df is None or df.empty:
                return (
                    None,
                    dbc.Alert(
                        f"DataStatus.UNAVAILABLE: Market data for {target_ticker} is unavailable in Unified DAO. "
                        f"Synthetic fallback is prohibited under institutional compliance rules.",
                        color="warning"
                    )
                )
            if isinstance(df.columns, pd.Index) and target_ticker in df.columns:
                df = df.rename(columns={target_ticker: 'close_price'})
            elif 'close' in df.columns and 'close_price' not in df.columns:
                df = df.rename(columns={'close': 'close_price'})
            msg = dbc.Alert(f'Loaded {len(df)} rows of {target_ticker} market data from Unified DAO.', color='success')
            return (df.reset_index().to_dict('records'), msg)
        except Exception as e:
            return (
                None,
                dbc.Alert(
                    f"DataStatus.UNAVAILABLE: Market data for {target_ticker} is unavailable in Unified DAO. "
                    f"Synthetic fallback is prohibited under institutional compliance rules.",
                    color="warning"
                )
            )

    elif source == 'csv':
        if not csv_contents:
            return (None, dbc.Alert('Please upload a CSV file above before clicking Load Data.', color='warning'))
        df, err = _parse_csv_contents(csv_contents, csv_filename)
        if err:
            return (None, dbc.Alert(f'Failed to parse CSV file: {err}', color='danger'))
        if df is None or df.empty:
            return (None, dbc.Alert('Uploaded CSV file is empty.', color='warning'))
        msg = dbc.Alert(f'Loaded {len(df)} rows from {csv_filename or "uploaded CSV"}.', color='success')
        return (df.to_dict('records'), msg)

    elif source == 'db':
        if not db_name or not table_name:
            return (None, dbc.Alert('Select a database and table.', color='warning'))
        try:
            df = _safe_data(unified_dao.admin.browse(database=db_name, table=table_name, limit=limit or 2000))
        except Exception as e:
            return (None, dbc.Alert(f'Database query failed or data unavailable: {e}', color='danger'))
        if df.empty:
            return (None, dbc.Alert('No data returned from DataHub.', color='warning'))
        msg = dbc.Alert(f'Loaded {len(df)} rows from {db_name}.{table_name} via DataHub.', color='success')
        return (df.to_dict('records'), msg)

    return (None, html.Div())

@callback(Output('da-data-preview', 'children'), Input('da-data-store', 'data'))
def show_preview(store_data):
    if store_data is None:
        return html.Div()
    if isinstance(store_data, list):
        if len(store_data) == 0:
            return html.Div()
        df = pd.DataFrame(store_data)
    elif isinstance(store_data, pd.DataFrame):
        if store_data.empty:
            return html.Div()
        df = store_data
    else:
        return html.Div()
    if df.empty:
        return html.Div()
    return html.Div([
        html.H5(f'Data Preview ({len(df)} rows)'),
        _create_data_table(df, max_rows=50)
    ])

@callback(Output('da-analysis-controls', 'children'), Input('da-analysis-type', 'value'))
def render_analysis_controls(analysis_type):
    def visibility(mode):
        return {'display': 'block' if analysis_type == mode else 'none'}

    return html.Div([
        # 1. VAR Risk Scoring
        html.Div([
            html.H5('VAR Risk Scoring'),
            dbc.Row([
                dbc.Col([
                    html.Label('Lookback Periods (days)'),
                    dcc.Dropdown(
                        id='da-var-periods',
                        options=[{'label': f'{p}d', 'value': p} for p in [1, 5, 10, 20, 60]],
                        value=[5, 20],
                        multi=True,
                        className='text-light'
                    )
                ], md=4),
                dbc.Col([
                    html.Label('Confidence Level'),
                    dcc.Slider(
                        id='da-var-confidence',
                        min=0.9,
                        max=0.99,
                        value=0.95,
                        step=0.01,
                        marks={0.9: '90%', 0.95: '95%', 0.99: '99%'}
                    )
                ], md=4),
                dbc.Col([
                    html.Label(' '),
                    dbc.Button('Calculate Risk Scores', id='da-var-btn', color='primary', className='w-100 mt-4')
                ], md=4)
            ])
        ], style=visibility('Risk Scoring (VAR)')),

        # 2. Historical Event Analysis
        html.Div([
            html.H5('Historical Event Analysis'),
            dbc.Row([
                dbc.Col([
                    html.Label('Event Dates (YYYY-MM-DD, comma separated)'),
                    dbc.Input(id='da-event-dates', value='2023-06-01, 2023-09-01, 2023-12-01')
                ], md=4),
                dbc.Col([
                    html.Label('Period Window'),
                    dbc.Input(id='da-event-period', value='[-3,-1,0,1,3,5,10]')
                ], md=3),
                dbc.Col([
                    html.Label('Mode'),
                    dcc.Dropdown(
                        id='da-event-mode',
                        options=[
                            {'label': 'Actual Return / Level (A)', 'value': 'A'},
                            {'label': 'Mean (M)', 'value': 'M'},
                            {'label': 'Cumulative Return (C)', 'value': 'C'},
                            {'label': 'Standard Deviation (SD)', 'value': 'SD'}
                        ],
                        value='A',
                        className='text-light'
                    )
                ], md=2),
                dbc.Col([
                    html.Label(' '),
                    dbc.Button('Run Analysis', id='da-event-btn', color='primary', className='w-100 mt-4')
                ], md=3)
            ])
        ], style=visibility('Historical Event Analysis')),

        # 3. Momentum Analysis
        html.Div([
            html.H5('Momentum Analysis'),
            dbc.Row([
                dbc.Col([
                    html.Label('Lookback'),
                    dbc.Input(id='da-mom-lb', type='number', value=2500, min=100, max=5000, step=100)
                ], md=3),
                dbc.Col([
                    html.Label('Z-Lookback'),
                    dbc.Input(id='da-mom-zlb', type='number', value=252, min=20, max=500, step=1)
                ], md=3),
                dbc.Col([
                    html.Label('Average Type'),
                    dcc.Dropdown(
                        id='da-mom-avg',
                        options=[{'label': 'Simple (S)', 'value': 'S'}, {'label': 'Exponential (E)', 'value': 'E'}],
                        value='S',
                        className='text-light'
                    )
                ], md=2),
                dbc.Col([
                    html.Label(' '),
                    dbc.Button('Calculate Momentum', id='da-mom-btn', color='primary', className='w-100 mt-4')
                ], md=4)
            ])
        ], style=visibility('Momentum Analysis')),

        # 4. JPY Intervention Detector
        html.Div([
            html.H5('JPY Intervention Detector'),
            html.P('Identify market intervention signatures (Volume Z-Score surge, sharp price moves, momentum anomalies).', className='text-muted'),
            dbc.Row([
                dbc.Col([
                    html.Label('Volume Z-Score Threshold'),
                    dbc.Input(id='da-jpy-vol-z', type='number', value=2.0, step=0.1)
                ], md=4),
                dbc.Col([
                    html.Label('Price Change % (e.g., -1.5)'),
                    dbc.Input(id='da-jpy-px-pct', type='number', value=-1.5, step=0.1)
                ], md=4),
                dbc.Col([
                    html.Label(' '),
                    dbc.Button('Detect Interventions', id='da-jpy-btn', color='danger', className='w-100 mt-4')
                ], md=4)
            ])
        ], style=visibility('JPY Intervention Detector')),

        # 5. Stress Test
        html.Div([
            html.H5('Stress Test'),
            dbc.Row([
                dbc.Col([
                    html.Label('Shock Percentages (comma separated)'),
                    dbc.Input(id='da-stress-shocks', value='-5, -10, -15, -20, -25')
                ], md=4),
                dbc.Col([
                    html.Label(' '),
                    dbc.Button('Run Stress Test', id='da-stress-btn', color='primary', className='w-100 mt-4')
                ], md=3)
            ])
        ], style=visibility('Stress Test')),

        # 6. Bubble Detection
        html.Div([
            html.H5('Market Bubble Detection'),
            html.P('Evaluate asset valuation bubbles using moving average divergence, volatility spikes, and momentum expansion.', className='text-muted'),
            dbc.Row([
                dbc.Col([
                    dbc.Button('Run Bubble Detection', id='da-bubble-btn', color='warning', className='w-100 mt-2')
                ], md=4)
            ])
        ], style=visibility('Bubble Detection'))
    ])

@callback(
    Output('da-analysis-results', 'children'),
    Input('da-var-btn', 'n_clicks'),
    Input('da-event-btn', 'n_clicks'),
    Input('da-mom-btn', 'n_clicks'),
    Input('da-stress-btn', 'n_clicks'),
    Input('da-jpy-btn', 'n_clicks'),
    Input('da-bubble-btn', 'n_clicks'),
    State('da-data-store', 'data'),
    State('da-var-periods', 'value'),
    State('da-var-confidence', 'value'),
    State('da-event-dates', 'value'),
    State('da-event-period', 'value'),
    State('da-event-mode', 'value'),
    State('da-mom-lb', 'value'),
    State('da-mom-zlb', 'value'),
    State('da-mom-avg', 'value'),
    State('da-stress-shocks', 'value'),
    State('da-jpy-vol-z', 'value'),
    State('da-jpy-px-pct', 'value'),
    Input('da-analysis-type', 'value'),
    prevent_initial_call=True
)
def run_analysis(*args, **kwargs):
    # Map arguments dynamically to handle both Dash callback execution and programmatic positional calls
    store_data = None
    var_periods = [5, 20]
    var_confidence = 0.95
    event_dates = '2023-06-01, 2023-09-01, 2023-12-01'
    event_period = '[-3,-1,0,1,3,5,10]'
    event_mode = 'A'
    mom_lb = 2500
    mom_zlb = 252
    mom_avg = 'S'
    stress_shocks = '-5, -10, -15, -20, -25'
    jpy_vol_z = 2.0
    jpy_px_pct = -1.5
    analysis_type_selected = None

    # If full callback args passed (18+ arguments from Dash)
    if len(args) >= 18:
        (
            var_clicks, event_clicks, mom_clicks, stress_clicks, jpy_clicks, bubble_clicks,
            store_data, var_periods, var_confidence, event_dates, event_period, event_mode,
            mom_lb, mom_zlb, mom_avg, stress_shocks, jpy_vol_z, jpy_px_pct
        ) = args[:18]
        if len(args) >= 19:
            analysis_type_selected = args[18]
    elif len(args) == 17:
        (
            var_clicks, event_clicks, mom_clicks, stress_clicks, jpy_clicks,
            store_data, var_periods, var_confidence, event_dates, event_period, event_mode,
            mom_lb, mom_zlb, mom_avg, stress_shocks, jpy_vol_z, jpy_px_pct
        ) = args[:17]
    else:
        for arg in args:
            if isinstance(arg, (pd.DataFrame, list)) and not isinstance(arg, (str, int, float, bool)):
                if isinstance(arg, list) and len(arg) > 0 and isinstance(arg[0], (int, float)):
                    continue
                store_data = arg
                break

    if store_data is None:
        return dbc.Alert('Load data first before running analysis.', color='warning')

    if isinstance(store_data, list):
        if len(store_data) == 0:
            return dbc.Alert('Load data first before running analysis.', color='warning')
        df = pd.DataFrame(store_data)
    elif isinstance(store_data, pd.DataFrame):
        if store_data.empty:
            return dbc.Alert('Load data first before running analysis.', color='warning')
        df = store_data.copy()
    else:
        return dbc.Alert('Load data first before running analysis.', color='warning')

    # Ensure Date/Datetime is parsed and set as index for time series and plots
    for date_col in ['datetime', 'Date', 'date', 'trade_date', 'timestamp', 'Timestamp']:
        if date_col in df.columns:
            df[date_col] = pd.to_datetime(df[date_col], errors='coerce')
            df = df.dropna(subset=[date_col]).set_index(date_col).sort_index()
            break

    trigger = None
    triggered_list = []
    try:
        trigger = ctx.triggered_id
        triggered_list = list(getattr(ctx, 'triggered', None) or [])
    except Exception:
        trigger = None
        triggered_list = []

    triggered_ids = [t.get('prop_id', '').split('.')[0] for t in triggered_list if isinstance(t, dict)]
    if trigger == 'da-analysis-type' or 'da-analysis-type' in triggered_ids:
        return dbc.Alert(
            f"Switched tool to '{analysis_type_selected or 'Selected Tool'}'. Configure parameters above and click the tool button to run.",
            color='info',
            className='py-2 mb-2',
        )

    # When render_analysis_controls remounts buttons after switching tools, all button values are None/0
    if triggered_list and all(
        (t.get('value') in (None, 0) and t.get('prop_id', '').split('.')[0].endswith('-btn'))
        for t in triggered_list
        if isinstance(t, dict)
    ):
        return dbc.Alert(
            f"Switched tool to '{analysis_type_selected or 'Selected Tool'}'. Configure parameters above and click the tool button to run.",
            color='info',
            className='py-2 mb-2',
        )

    if not trigger:
        if len(args) >= 6:
            for btn_id, c in [
                ('da-var-btn', args[0]),
                ('da-event-btn', args[1]),
                ('da-mom-btn', args[2]),
                ('da-stress-btn', args[3]),
                ('da-jpy-btn', args[4]),
                ('da-bubble-btn', args[5]),
            ]:
                if isinstance(c, (int, float)) and c:
                    trigger = btn_id
                    break
        if not trigger:
            trigger = 'da-var-btn'

    try:
        # 1. VAR Risk Scoring
        if trigger == 'da-var-btn':
            periods = var_periods if var_periods is not None else [5, 20]
            confidence = float(var_confidence) if var_confidence is not None else 0.95
            result = engine.run_risk_scoring(df, periods, confidence)
            
            fig = go.Figure()
            if not result.empty:
                for col in result.columns:
                    fig.add_trace(go.Bar(name=col, x=result.index, y=result[col]))
                fig.update_layout(
                    title='Value at Risk (VAR) & Expected Shortfall (CVAR)',
                    barmode='group',
                    template='plotly_dark',
                    height=350,
                    plot_bgcolor='rgba(0,0,0,0)',
                    paper_bgcolor='rgba(0,0,0,0)',
                    margin=dict(l=20, r=20, t=40, b=20)
                )
            return html.Div([
                dbc.Alert('Risk scoring complete.', color='success', className='py-2 mb-2'),
                _create_data_table(result),
                dcc.Graph(figure=fig)
            ])

        # 2. Historical Event Analysis
        elif trigger == 'da-event-btn':
            dates = [d.strip() for d in (event_dates or '').split(',') if d.strip()]
            if not dates:
                return dbc.Alert('Enter at least one valid event date (YYYY-MM-DD).', color='warning')
            try:
                period_list = ast.literal_eval(event_period or '[-3,-1,0,1,3,5,10]')
            except Exception:
                period_list = [-3, -1, 0, 1, 3, 5, 10]
            mode = event_mode or 'A'
            result = engine.run_historical_event_analysis(df, dates, period_list, mode)
            
            fig = go.Figure()
            if not result.empty:
                for idx in result.index:
                    fig.add_trace(go.Scatter(x=result.columns, y=result.loc[idx], mode='lines+markers', name=str(idx)))
                fig.update_layout(
                    title=f'Event Study Trajectory ({mode} Mode)',
                    xaxis_title='Days Relative to Event',
                    yaxis_title='Metric Value',
                    template='plotly_dark',
                    height=350,
                    plot_bgcolor='rgba(0,0,0,0)',
                    paper_bgcolor='rgba(0,0,0,0)',
                    margin=dict(l=20, r=20, t=40, b=20)
                )
            return html.Div([
                dbc.Alert('Historical event analysis complete.', color='success', className='py-2 mb-2'),
                _create_data_table(result),
                dcc.Graph(figure=fig)
            ])

        # 3. Momentum Analysis
        elif trigger == 'da-mom-btn':
            lb = int(mom_lb or 2500)
            zlb = int(mom_zlb or 252)
            avg = str(mom_avg or 'S')
            result = engine.run_momentum_analysis(df, lb, zlb, avg)
            
            fig = go.Figure()
            if result is not None and not result.empty:
                # Mask initial burn-in window to prevent cold-start variance Z-score spikes (>10 sigma)
                burn_in = min(max(zlb // 2, 30), max(len(result) - 10, 0))
                result_plot = result.iloc[burn_in:].copy() if len(result) > 40 else result.copy()
                chart_cols = [c for c in result_plot.columns if 'Score' in str(c) or 'aggSZ' in str(c) or 'csZ' in str(c)]
                if not chart_cols:
                    chart_cols = list(result_plot.columns[:5])
                for col in chart_cols[:5]:
                    s_col = pd.to_numeric(result_plot[col], errors='coerce').clip(-6.0, 6.0)
                    fig.add_trace(go.Scatter(x=result_plot.index, y=s_col, mode='lines', name=str(col)))
                fig.update_layout(
                    title=f'Momentum Ribbon Signals & Z-Scores (Burn-in {burn_in}d Masked)',
                    template='plotly_dark',
                    height=380,
                    yaxis_title='Z-Score',
                    legend=dict(orientation='h', yanchor='top', y=-0.18, x=0.0),
                    plot_bgcolor='rgba(0,0,0,0)',
                    paper_bgcolor='rgba(0,0,0,0)',
                    margin=dict(l=45, r=25, t=55, b=75)
                )
            return html.Div([
                dbc.Alert('Momentum analysis complete (warm-up burn-in masked).', color='success', className='py-2 mb-2'),
                _create_data_table(result.tail(20)),
                dcc.Graph(figure=fig)
            ])

        # 4. Stress Test
        elif trigger == 'da-stress-btn':
            shocks = [float(s.strip()) for s in (stress_shocks or '-5,-10,-15,-20,-25').split(',') if s.strip()]
            result = engine.run_stress_test(df, shocks)
            if not result.empty:
                result['Return Impact (%)'] = result['shock_pct'].round(2)
                result['PnL ($1M Notional)'] = (1_000_000.0 * result['shock_pct'] / 100.0).round(0)
            
            fig = go.Figure()
            if not result.empty:
                colors = ['#ff4d4f' if x < 0 else '#52c41a' for x in result['shock_pct']]
                fig.add_trace(go.Bar(
                    x=[f"{p:+.1f}%" for p in result['shock_pct']],
                    y=result['PnL ($1M Notional)'],
                    marker_color=colors,
                    text=[f"${v:,.0f}" for v in result['PnL ($1M Notional)']],
                    textposition='outside',
                ))
                fig.update_layout(
                    title='Stress Test Scenario Impacts ($1M Standard Notional)',
                    xaxis_title='Price Shock (%)',
                    yaxis_title='PnL Impact ($ on $1M)',
                    template='plotly_dark',
                    height=360,
                    plot_bgcolor='rgba(0,0,0,0)',
                    paper_bgcolor='rgba(0,0,0,0)',
                    margin=dict(l=55, r=25, t=50, b=40)
                )
            return html.Div([
                dbc.Alert('Stress test complete.', color='success', className='py-2 mb-2'),
                _create_data_table(result),
                dcc.Graph(figure=fig)
            ])

        # 5. JPY Intervention Detector
        elif trigger == 'da-jpy-btn':
            vol_z = float(jpy_vol_z if jpy_vol_z is not None else 2.0)
            px_pct = float(jpy_px_pct if jpy_px_pct is not None else -1.5)
            result = engine.run_jpy_intervention_detector(df, vol_z, px_pct)
            
            if result.empty:
                return dbc.Alert('Insufficient data to perform JPY intervention detection.', color='warning')

            interventions = result[result['Is_Intervention'] == True]
            fig = go.Figure()
            fig.add_trace(go.Scatter(x=result.index, y=result['Price'], mode='lines', name='Price', line=dict(color='#1890ff')))
            
            if not interventions.empty:
                fig.add_trace(go.Scatter(
                    x=interventions.index,
                    y=interventions['Price'],
                    mode='markers',
                    name='Intervention Signal',
                    marker=dict(color='red', size=10, symbol='triangle-down')
                ))
            fig.update_layout(
                title=f'JPY Intervention Detection ({len(interventions)} Events Identified)',
                template='plotly_dark',
                height=350,
                plot_bgcolor='rgba(0,0,0,0)',
                paper_bgcolor='rgba(0,0,0,0)',
                margin=dict(l=20, r=20, t=40, b=20)
            )
            return html.Div([
                dbc.Alert(f'JPY Intervention Analysis complete. Identified {len(interventions)} suspected intervention event(s).', color='success', className='py-2 mb-2'),
                _create_data_table(result.tail(30)),
                dcc.Graph(figure=fig)
            ])

        # 6. Bubble Detection
        elif trigger == 'da-bubble-btn':
            result = engine.run_bubble_detection(df)
            if result.empty:
                return dbc.Alert('Insufficient data to run bubble detection.', color='warning')
            
            fig = go.Figure()
            fig.add_trace(go.Scatter(x=result.index, y=result['Bubble Score'], mode='lines', name='Bubble Score', line=dict(color='#faad14')))
            fig.update_layout(
                title='Market Bubble Score Over Time',
                yaxis_title='Bubble Score (0-100)',
                template='plotly_dark',
                height=350,
                plot_bgcolor='rgba(0,0,0,0)',
                paper_bgcolor='rgba(0,0,0,0)',
                margin=dict(l=20, r=20, t=40, b=20)
            )
            return html.Div([
                dbc.Alert('Market bubble detection complete.', color='success', className='py-2 mb-2'),
                _create_data_table(result.tail(30)),
                dcc.Graph(figure=fig)
            ])

    except Exception as e:
        return dbc.Alert(f'Analysis failed: {e}\n{traceback.format_exc()}', color='danger')

    return html.Div()


@callback(
    Output('da-multi-output', 'children'),
    Input('da-multi-btn', 'n_clicks'),
    Input('da-multi-tickers', 'value'),
    prevent_initial_call=False,
)
def run_multi_asset_stats(n_clicks, tickers):
    """Compute cross-asset return correlation matrix, rolling 60D vol, and summary stats via Unified DAO."""
    from datetime import date, timedelta
    from src.data.access import AccessPolicy

    selected = list(tickers or ['USDJPY Curncy', 'EURUSD Curncy', 'USDCNH Curncy', 'SPX Index', 'USGG10YR Index', 'XAU Curncy'])
    if len(selected) < 2:
        return dbc.Alert('Select at least 2 tickers for cross-asset correlation analysis.', color='warning')

    end_d = date.today()
    start_d = end_d - timedelta(days=365)
    cols = {}
    for sym in selected:
        try:
            from src.data.access.live_helpers import load_live_history
            res = load_live_history(
                unified_dao, symbols=(sym,), start=start_d, end=end_d, fields=('close_price',)
            )
            df_s = _safe_data(res)
            if df_s is not None and not df_s.empty:
                if {'trade_date', 'close_price'}.issubset(df_s.columns):
                    s = pd.to_numeric(df_s.drop_duplicates('trade_date').set_index(pd.to_datetime(df_s.drop_duplicates('trade_date')['trade_date']))['close_price'], errors='coerce').dropna()
                else:
                    col = sym if sym in df_s.columns else df_s.columns[0]
                    s = pd.to_numeric(df_s[col], errors='coerce').dropna()
                    s.index = pd.to_datetime(s.index)
                if len(s) >= 20:
                    cols[sym] = s.sort_index()
        except Exception:
            continue

    if len(cols) < 2:
        return dbc.Alert('DataStatus.UNAVAILABLE: Fewer than 2 series available for cross-asset correlation.', color='warning')

    panel = pd.DataFrame(cols).sort_index().ffill()
    rets = pd.DataFrame(index=panel.index)
    for col in panel.columns:
        is_rate = any(k in col for k in ('USGG', 'GDBR', 'GJGB', 'GUKG'))
        rets[col] = panel[col].diff() if is_rate else panel[col].pct_change() * 100.0
    rets = rets.dropna(how='all')

    corr = rets.corr().round(2)
    fig_corr = go.Figure(go.Heatmap(
        z=corr.values,
        x=list(corr.columns),
        y=list(corr.index),
        colorscale='RdBu',
        zmid=0.0,
        zmin=-1.0,
        zmax=1.0,
        xgap=2,
        ygap=2,
        text=[[f'{v:.2f}' for v in row] for row in corr.values],
        texttemplate='%{text}',
        textfont={'size': 11, 'color': '#0f172a'},
    ))
    fig_corr.update_layout(
        title=f'1Y Daily Return Correlation Matrix ({len(rets)} Obs, As-Of {str(panel.index.max())[:10]})',
        template='plotly_dark',
        height=380,
        margin=dict(l=110, r=30, t=50, b=80),
    )

    fig_vol = go.Figure()
    stat_rows = []
    for col in panel.columns:
        s = panel[col].dropna()
        r = rets[col].dropna()
        roll_v = r.rolling(60, min_periods=20).std() * np.sqrt(252.0)
        fig_vol.add_trace(go.Scatter(x=roll_v.index, y=roll_v.values, mode='lines', name=col))
        mean_ann = float(r.mean() * 252.0)
        vol_ann = float(r.std(ddof=1) * np.sqrt(252.0))
        sharpe = mean_ann / vol_ann if vol_ann > 1e-6 else 0.0
        stat_rows.append({
            'Ticker': col,
            'Last': round(float(s.iloc[-1]), 4),
            '1Y Ann. Return / Δ': round(mean_ann, 2),
            '1Y Ann. Vol / σ': round(vol_ann, 2),
            'Info / Sharpe': round(sharpe, 2),
            'As-Of': str(s.index.max())[:10],
        })
    fig_vol.update_layout(
        title='60D Rolling Annualized Volatility',
        template='plotly_dark',
        height=380,
        yaxis_title='Annualized Vol (% or bp*sqrt(252))',
        margin=dict(l=50, r=25, t=50, b=40),
    )

    stats_df = pd.DataFrame(stat_rows)
    return html.Div([
        dbc.Row([
            dbc.Col(dcc.Graph(figure=fig_corr), md=6),
            dbc.Col(dcc.Graph(figure=fig_vol), md=6),
        ], className='mb-3'),
        html.H6('Cross-Asset Summary Statistics', className='text-light mb-2'),
        _create_data_table(stats_df),
    ])

