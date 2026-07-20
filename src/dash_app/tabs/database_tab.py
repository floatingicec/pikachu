import dash
from dash import html, dcc, dash_table, Input, Output, callback
import dash_bootstrap_components as dbc
import pandas as pd

def layout():
    return dbc.Container([
        html.H2("🗄️ Database Health Monitor", className="mb-4 text-primary"),
        html.P("System status monitor for the SQLite/PostgreSQL pikachu_v2 database.", className="lead text-muted"),
        
        dbc.Button("Ping Database", id="db-ping-btn", color="primary", className="mb-4"),
        dcc.Store(id="db-load-trigger", data=True),
        dcc.Loading(html.Div(id="db-ping-output"))
    ], fluid=True, className="mt-4")


@callback(
    Output("db-ping-output", "children"),
    Input("db-ping-btn", "n_clicks"),
    Input("db-load-trigger", "data")
)
def ping_database(n_clicks, load_trigger):
    from dash import ctx
    trigger = ctx.triggered_id
        
    try:
        from src.core.dao import get_dashboard_dao
        from sqlalchemy import text
        
        dao = get_dashboard_dao()
        engine = dao._engine()
        
        with engine.connect() as conn:
            # Check daily_prices
            res_prices = conn.execute(text("SELECT COUNT(*) FROM daily_prices")).fetchone()
            count_prices = res_prices[0] if res_prices else 0
            
            # Check llm_runs (if exists, without suppressing real errors)
            try:
                res_llm = conn.execute(text("SELECT COUNT(*) FROM llm_runs")).fetchone()
                count_llm = res_llm[0] if res_llm else 0
            except Exception as e:
                # If table actually doesn't exist, fine, but log it explicitly
                if "no such table" in str(e).lower() or "doesn't exist" in str(e).lower():
                    count_llm = "Table missing"
                else:
                    raise e
                
            # Sample data
            df_sample = pd.DataFrame(conn.execute(text("SELECT * FROM daily_prices ORDER BY trade_date DESC LIMIT 5")).fetchall())
            
        metrics = dbc.Row([
            dbc.Col(dbc.Card(dbc.CardBody([html.Small("DAILY PRICES ROWS", className="text-muted"), html.H4(f"{count_prices:,}")])), width=4),
            dbc.Col(dbc.Card(dbc.CardBody([html.Small("LLM RUNS ROWS", className="text-muted"), html.H4(count_llm)])), width=4),
            dbc.Col(dbc.Card(dbc.CardBody([html.Small("DATABASE ENGINE", className="text-muted"), html.H4("Online", className="text-success")])), width=4),
        ], className="mb-4")
        
        table = dash_table.DataTable(
            data=df_sample.to_dict('records'),
            columns=[{"name": str(i), "id": str(i)} for i in df_sample.columns],
            style_table={'overflowX': 'auto'},
            style_cell={'textAlign': 'left'},
            style_header={'backgroundColor': 'rgb(30, 30, 30)', 'color': 'white'},
            style_data={'backgroundColor': 'rgb(50, 50, 50)', 'color': 'white'},
        )
        
        return html.Div([
            metrics,
            html.H5("Recent daily_prices Sample"),
            table
        ])
    except Exception as e:
        return html.Div([
            dbc.Alert("Database Connection Failed", color="danger"),
            html.Pre(str(e))
        ])
