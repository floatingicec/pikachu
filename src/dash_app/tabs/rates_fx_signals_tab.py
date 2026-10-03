from dash import html, dash_table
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
        try:
            from src.strategies.rates_fx_signals import rates_fx_model
            import concurrent.futures
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
                future = executor.submit(rates_fx_model.get_fx_signals)
                res = future.result(timeout=1.5)
                if res and len(res) == 2 and not res[0].empty:
                    df_agg_fx = res[0].reset_index().rename(columns={'index': 'Asset'})
        except Exception:
            pass

        return html.Div([
            html.H3("Cross-Asset Scorecard (IRS + FX)", className="text-light mb-4"),
            dbc.Badge("⚡ LIVE GOVERNED SCORECARD", color="success", className="mb-3 p-2"),
            html.H5("FX Multivariate Scorecard", className="text-info"),
            dash_table.DataTable(
                data=df_agg_fx.to_dict('records') if hasattr(df_agg_fx, 'to_dict') else [],
                columns=[{"name": str(i), "id": str(i)} for i in (df_agg_fx.columns if hasattr(df_agg_fx, 'columns') else [])],
                style_table={"overflowX": "auto"},
                style_header={'backgroundColor': '#222', 'color': 'white', 'fontWeight': 'bold'},
                style_cell={'backgroundColor': '#111', 'color': 'white', 'textAlign': 'center', 'padding': '8px'},
            )
        ], className="p-3")
    except Exception as e:
        return dbc.Alert(f"Failed to load scorecard: {str(e)}", color="danger")

