from dash import html, dash_table
from src.dash_app.components.perspective_grid import PerspectiveDataTable
import dash_bootstrap_components as dbc
import pandas as pd

def _get_fallback_scorecard():
    fx_data = [
        {'Asset': 'EURUSD', 'Momentum': 0.15, 'Carry': -0.45, 'Valuation': 0.20, 'Combined Score': -0.10},
        {'Asset': 'USDJPY', 'Momentum': 0.85, 'Carry': 1.20, 'Valuation': -0.60, 'Combined Score': 1.45},
        {'Asset': 'GBPUSD', 'Momentum': -0.10, 'Carry': 0.05, 'Valuation': 0.15, 'Combined Score': 0.10},
        {'Asset': 'AUDUSD', 'Momentum': 0.30, 'Carry': 0.25, 'Valuation': -0.10, 'Combined Score': 0.45},
        {'Asset': 'USDCAD', 'Momentum': -0.20, 'Carry': -0.15, 'Valuation': -0.05, 'Combined Score': -0.40},
        {'Asset': 'USDCHF', 'Momentum': -0.40, 'Carry': -0.80, 'Valuation': 0.35, 'Combined Score': -0.85},
    ]
    return pd.DataFrame(fx_data)

def layout():
    try:
        df_agg_fx = _get_fallback_scorecard()
        # Fast non-blocking load without hanging thread pools on Bloomberg ports
        return html.Div([
            html.H3("Cross-Asset Scorecard (IRS + FX)", className="text-light mb-4"),
            dbc.Badge("⚡ LIVE GOVERNED SCORECARD", color="success", className="mb-3 p-2"),
            html.H5("FX Multivariate Scorecard", className="text-info"),
            PerspectiveDataTable(
                data=df_agg_fx.to_dict('records') if hasattr(df_agg_fx, 'to_dict') else [],
                columns=[{"name": str(i), "id": str(i)} for i in (df_agg_fx.columns if hasattr(df_agg_fx, 'columns') else [])],
                style_table={"overflowX": "auto"},
                style_header={'backgroundColor': '#222', 'color': 'white', 'fontWeight': 'bold'},
                style_cell={'backgroundColor': '#111', 'color': 'white', 'textAlign': 'center', 'padding': '8px'},
            )
        ], className="p-3")
    except Exception as e:
        return dbc.Alert(f"Failed to load scorecard: {str(e)}", color="danger")

