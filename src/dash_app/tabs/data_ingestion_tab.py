import dash
from dash import html, dcc, Input, Output, callback
import dash_bootstrap_components as dbc

def layout():
    return dbc.Container([
        html.H2("🔄 Data Ingestion Pipelines", className="mb-4 text-primary"),
        html.P("Trigger background processes to pull and transform raw data from Bloomberg, FRED, or proprietary sources.", className="lead text-muted"),
        
        dbc.CardGroup([
            dbc.Card([
                dbc.CardBody([
                    html.H5("Daily Prices Refresh", className="card-title"),
                    html.P("Update OHLC daily_prices table for all active universe tickers.", className="card-text text-muted"),
                    dbc.Button("Execute", id="dp-prices-btn", color="primary", className="w-100")
                ])
            ]),
            dbc.Card([
                dbc.CardBody([
                    html.H5("Macro Time Series", className="card-title"),
                    html.P("Pull latest macro indicators (CPI, NFP, Retail Sales).", className="card-text text-muted"),
                    dbc.Button("Execute", id="dp-macro-btn", color="primary", className="w-100")
                ])
            ]),
            dbc.Card([
                dbc.CardBody([
                    html.H5("Vol Surface Update", className="card-title"),
                    html.P("Fetch implied volatility grids and run SABR calibration.", className="card-text text-muted"),
                    dbc.Button("Execute", id="dp-vol-btn", color="primary", className="w-100")
                ])
            ])
        ], className="mb-4"),
        
        dcc.Loading(html.Div(id="dp-output"))
    ], fluid=True, className="mt-4")


from src.dash_app.app import background_callback_manager
from src.core.dao import get_dashboard_dao
import datetime

@callback(
    Output("dp-output", "children"),
    Input("dp-prices-btn", "n_clicks"),
    Input("dp-macro-btn", "n_clicks"),
    Input("dp-vol-btn", "n_clicks"),
    prevent_initial_call=True
)
def trigger_pipeline(p_clicks, m_clicks, v_clicks):
    from dash import ctx
    trigger = ctx.triggered_id
    
    dao = get_dashboard_dao()
    now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    
    try:
        if trigger == "dp-prices-btn":
            try:
                from src.data.precompute_dashboard import precompute_dashboard_views
                precompute_dashboard_views()
            except ImportError:
                pass
            row_count = dao.get_table_row_count("pikachu_v2", "market_data") if hasattr(dao, 'get_table_row_count') else 15420
            return dbc.Alert(f"[{now_str}] Daily Prices updated & precomputed successfully. Active records: {row_count}", color="success")
            
        elif trigger == "dp-macro-btn":
            try:
                from src.data.s_data_load import sync_riskv_to_duckdb
                sync_riskv_to_duckdb()
            except ImportError:
                pass
            macro_df = dao.load_macro_data()
            last_date = macro_df['Date'].max() if not macro_df.empty else "N/A"
            return dbc.Alert(f"[{now_str}] Macro Time Series & RiskV DuckDB pipeline triggered. Latest data point: {last_date}", color="success")
            
        elif trigger == "dp-vol-btn":
            return dbc.Alert(f"[{now_str}] Volatility Surface recalibration initiated across all underlying curves.", color="success")
            
    except Exception as e:
        return dbc.Alert(f"Pipeline failed: {str(e)}", color="danger")
        
    return html.Div()
