from src.dash_app.components.perspective_grid import PerspectiveDataTable

def _safe_data(res):
    import pandas as pd
    if hasattr(res, 'require_usable'):
        return res.require_usable()
    if hasattr(res, 'data') and res.data is not None:
        return res.data
    return pd.DataFrame()

import dash
from dash import html, dcc, dash_table, Input, Output, State, callback
import dash_bootstrap_components as dbc
import pandas as pd
from typing import Any
from src.data import dao, unified_dao

def _first_present(row: pd.Series, *keys: str, default: Any=None) -> Any:
    for key in keys:
        value = row.get(key)
        if pd.notna(value):
            return value
    return default

def _as_float(value: Any, default: float | None=0.0) -> float | None:
    try:
        if pd.isna(value):
            return default
        return float(value)
    except (TypeError, ValueError):
        return default

def _compute_confidence(row: dict[str, Any]) -> float | None:
    """Return a source-provided confidence score without synthesizing one."""
    value = _first_present(pd.Series(row), 'confidence', 'Confidence', default=None)
    if value is None:
        return None
    try:
        confidence = float(value)
    except (TypeError, ValueError):
        return None
    return max(0.0, min(100.0, confidence))

def layout():
    initial_trades = None
    try:
        initial_trades = compute_trade_scanner(0, None)
    except Exception:
        initial_trades = None
    return dbc.Container([
        html.H2('📡 Trade Ideas Scanner', className='mb-4 text-primary'),
        html.P('Aggregated trade ideas generated across all models with dynamic confidence scoring.', className='lead text-muted'),
        dbc.Button('Scan for Trades', id='ts-scan-btn', color='primary', className='mb-4'),
        dcc.Loading(html.Div(children=initial_trades, id='ts-output'))
    ], fluid=True, className='mt-4')

@callback(
    Output('ts-output', 'children'),
    Input('ts-scan-btn', 'n_clicks'),
    Input('master-ticker', 'value'),
    State('global-state', 'data'),
    prevent_initial_call=False
)
def compute_trade_scanner(n_clicks, master_ticker_input, global_data):
    try:
        if hasattr(dao, 'load_latest_carry'):
            df_carry = unified_dao.load_latest_carry()
        elif hasattr(dao, 'datasets'):
            df_carry = _safe_data(unified_dao.datasets.load('analytics.fx_carry.latest'))
        else:
            df_carry = None

        if hasattr(dao, 'load_signal_log'):
            df_signals = unified_dao.load_signal_log(limit=200)
        elif hasattr(dao, 'datasets'):
            df_signals = _safe_data(unified_dao.datasets.load('analytics.fx_signals.recent', filters={'limit': 200}))
        else:
            df_signals = None
        candidates = []
        excluded_incomplete = 0
        if df_carry is not None and (not df_carry.empty):
            for (_, row) in df_carry.iterrows():
                carry_bps_raw = _first_present(row, 'carry_bps', 'Carry (bps)', default=None)
                carry_z_raw = _first_present(row, 'carry_zscore', 'Z-Score', default=None)
                carry_bps = _as_float(carry_bps_raw, None)
                carry_z = _as_float(carry_z_raw, None)
                if carry_bps is None or carry_z is None:
                    excluded_incomplete += 1
                    continue
                candidates.append({'Asset': _first_present(row, 'pair', 'Pair', 'Asset', default='N/A'), 'Type': 'Carry', 'Direction': 'Long' if carry_bps >= 0 else 'Short', 'Metric': f'{carry_bps:g} bps', 'Conviction Base': abs(carry_z) * 10})
        if df_signals is not None and (not df_signals.empty):
            for (_, row) in df_signals.iterrows():
                confidence = _compute_confidence(row.to_dict())
                if confidence is None:
                    excluded_incomplete += 1
                    continue
                candidates.append({'Asset': _first_present(row, 'symbol', 'pair', 'Pair', default='N/A'), 'Type': _first_present(row, 'model', 'strategy', 'Strategy', default='Signal'), 'Direction': _first_present(row, 'signal', 'direction', 'Direction', default='Hold'), 'Metric': _first_present(row, 'value', 'forward_pips_pnl', 'entry_price', default=''), 'Conviction Base': confidence})
        if not candidates:
            return dbc.Alert(
                "DataStatus.UNAVAILABLE: No active quantitative trade candidates found in Unified DAO. "
                "Ensure signal generators and carry pipelines have executed for today.",
                color="info",
                className="my-3"
            )
        df_res = pd.DataFrame(candidates)
        # Deduplicate candidates across identical Asset, Type, and Direction
        df_res = df_res.drop_duplicates(subset=['Asset', 'Type', 'Direction']).copy()
        
        # Filter by master ticker either from direct input or global store
        filter_ticker = master_ticker_input or (global_data.get('master_ticker') if global_data else None)
        if filter_ticker and filter_ticker.strip():
            clean_ticker = filter_ticker.strip()
            df_res = df_res[df_res['Asset'].str.contains(clean_ticker, case=False, na=False)]
            if df_res.empty:
                return html.Div(f'No active trade candidates found for {clean_ticker}.', className='text-warning')
        df_res['Total Conviction'] = df_res['Conviction Base'].apply(lambda x: min(100, max(0, x)))
        df_res = df_res.sort_values('Total Conviction', ascending=False).round(4)
        table = PerspectiveDataTable(data=df_res.to_dict('records'), columns=[{'name': str(i), 'id': str(i)} for i in df_res.columns], style_table={'overflowX': 'auto', 'maxHeight': '600px', 'overflowY': 'auto'}, style_cell={'textAlign': 'left'}, style_header={'backgroundColor': 'rgb(30, 30, 30)', 'color': 'white'}, style_data={'backgroundColor': 'rgb(50, 50, 50)', 'color': 'white'}, sort_action='native', filter_action='native', style_data_conditional=[{'if': {'filter_query': '{Total Conviction} > 80', 'column_id': 'Total Conviction'}, 'color': '#00c853', 'fontWeight': 'bold'}, {'if': {'filter_query': '{Total Conviction} < 30', 'column_id': 'Total Conviction'}, 'color': '#ff1744', 'fontWeight': 'bold'}, {'if': {'filter_query': '{Direction} = "Long"', 'column_id': 'Direction'}, 'color': '#00c853'}, {'if': {'filter_query': '{Direction} = "Short"', 'column_id': 'Direction'}, 'color': '#ff1744'}, {'if': {'filter_query': '{Direction} = "Sell"', 'column_id': 'Direction'}, 'color': '#ff1744'}, {'if': {'filter_query': '{Direction} = "Buy"', 'column_id': 'Direction'}, 'color': '#00c853'}])
        children = []
        if excluded_incomplete:
            children.append(dbc.Alert(f'{excluded_incomplete} record(s) were excluded because confidence or carry metrics were missing.', color='warning'))
        children.extend([html.H4('Top Trading Candidates'), table])
        return html.Div(children)
    except Exception as e:
        return html.Div(f'Error scanning for trades: {e}', className='text-danger')

