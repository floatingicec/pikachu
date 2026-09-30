from dash import html, dash_table
import dash_bootstrap_components as dbc
from src.strategies.rates_fx_signals import rates_fx_model

def layout():
    try:
        ir_agg, ir1w, ir1m = rates_fx_model.get_irs_signals()
        df_agg_fx, fx1w = rates_fx_model.get_fx_signals()
        
        return html.Div([
            html.H3("Cross-Asset Scorecard (IRS + FX)", className="text-light mb-4"),
            
            html.H5("FX 1w Signal Change", className="text-info"),
            dash_table.DataTable(
                data=fx1w.reset_index().rename(columns={'index': 'Asset'}).to_dict('records'),
                columns=[{"name": i, "id": i} for i in fx1w.reset_index().columns],
                style_table={"overflowX": "auto"},
                style_header={'backgroundColor': '#222', 'color': 'white'},
                style_cell={'backgroundColor': '#111', 'color': 'white', 'textAlign': 'center'},
            ),
            
            html.Br(),
            html.H5("FX Multivariate Scorecard (df_agg_fx)", className="text-info"),
            dash_table.DataTable(
                data=df_agg_fx.reset_index().rename(columns={'index': 'Asset'}).to_dict('records'),
                columns=[{"name": i, "id": i} for i in df_agg_fx.reset_index().columns],
                style_table={"overflowX": "auto"},
                style_header={'backgroundColor': '#222', 'color': 'white'},
                style_cell={'backgroundColor': '#111', 'color': 'white', 'textAlign': 'center'},
            )
        ])
    except Exception as e:
        return dbc.Alert(f"Failed to load scorecard: {str(e)}", color="danger")
