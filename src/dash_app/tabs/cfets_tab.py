import dash
from dash import html, dcc, dash_table, Input, Output, State, callback, no_update
import dash_bootstrap_components as dbc
import pandas as pd
import plotly.graph_objects as go
import plotly.express as px

@callback(
    Output("cfets-output-container", "children"),
    Input("cfets-refresh-btn", "n_clicks"),
    prevent_initial_call=False
)
def compute_cfets(n_clicks):
    try:
        from src.dashboard.engines.cfets_engine import CFETSEngine
        from src.pricing.bfix_engine import BASKET_WEIGHTS
        
        df_raw = CFETSEngine.fetch_raw_prices()
        if df_raw.empty:
            return html.Div("No price data available.", className="text-warning")
            
        df_cny, df_raw_wide = CFETSEngine.pivot_and_convert(df_raw)
        cfets_idx = CFETSEngine.compute_cfets_index(df_cny)
        
        if cfets_idx.empty:
            return html.Div("Insufficient currency pair data to compute index.", className="text-warning")
    except Exception as e:
        return html.Div(f"Error computing CFETS: {e}", className="text-danger")

    curr_val = cfets_idx.iloc[-1]
    prev_val = cfets_idx.iloc[-2] if len(cfets_idx) > 1 else curr_val
    chg = curr_val - prev_val
    pct_chg = chg / prev_val * 100
    
    val_1y_ago = cfets_idx.iloc[-252] if len(cfets_idx) > 252 else cfets_idx.iloc[0]
    pct_chg_1y = (curr_val - val_1y_ago) / val_1y_ago * 100

    metrics = dbc.Row([
        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small("CFETS RMB INDEX", className="text-muted"),
            html.H3(f"{curr_val:.2f}"),
            html.Small(f"{chg:+.2f} ({pct_chg:+.2f}%)", style={"color": "#00c853" if chg > 0 else "#ff1744"})
        ])), width=4),
        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small("1-YEAR CHANGE", className="text-muted"),
            html.H3(f"{pct_chg_1y:+.2f}%", style={"color": "#00c853" if pct_chg_1y > 0 else "#ff1744"})
        ])), width=4),
        dbc.Col(dbc.Card(dbc.CardBody([
            html.Small("CURRENCY PAIRS", className="text-muted"),
            html.H3(len(BASKET_WEIGHTS))
        ])), width=4),
    ], className="mb-4")
    
    # Weight Pie Chart
    pie_fig = go.Figure(data=[go.Pie(
        labels=list(BASKET_WEIGHTS.keys()),
        values=list(BASKET_WEIGHTS.values()),
        hole=.3,
        textinfo='label+percent'
    )])
    pie_fig.update_layout(title="2024 CFETS Weights", height=350, template="plotly_dark", margin=dict(l=20, r=20, t=40, b=20))
    
    # Index Chart
    idx_fig = go.Figure()
    idx_fig.add_trace(go.Scatter(x=cfets_idx.index, y=cfets_idx.values, mode="lines", name="CFETS RMB", line=dict(color="#e53935", width=2)))
    idx_fig.update_layout(title="CFETS RMB Index (Historical)", height=400, template="plotly_dark", yaxis_title="Index (Base=100)")
    
    # Contribution Table
    contrib_data = []
    for pair, weight in BASKET_WEIGHTS.items():
        if pair in df_cny.columns:
            series = df_cny[pair].dropna()
            if len(series) > 21:
                cur_rt = series.iloc[-1]
                m1_rt = series.iloc[-21]
                ret = (cur_rt - m1_rt) / m1_rt
                w_contrib = ret * weight * 100
                contrib_data.append({
                    "Currency": pair.replace("CNY", ""),
                    "Weight": f"{weight:.2%}",
                    "1M Return": f"{ret:.2%}",
                    "Index Contrib (bps)": round(w_contrib * 100, 1)
                })
                
    contrib_df = pd.DataFrame(contrib_data).sort_values("Index Contrib (bps)", ascending=False)
    
    table = dash_table.DataTable(
        data=contrib_df.to_dict('records'),
        columns=[
            {"name": i, "id": i, "type": "numeric", "format": {"specifier": ".4f"}} if contrib_df[i].dtype in ['float64', 'float32'] else {"name": i, "id": i}
            for i in contrib_df.columns
        ],
        style_table={'overflowX': 'auto', 'maxHeight': '350px', 'overflowY': 'auto'},
        style_cell={'textAlign': 'left'},
        style_header={'backgroundColor': 'rgb(30, 30, 30)', 'color': 'white'},
        style_data={'backgroundColor': 'rgb(50, 50, 50)', 'color': 'white'},
        style_data_conditional=[
            {'if': {'filter_query': '{Index Contrib (bps)} > 0', 'column_id': 'Index Contrib (bps)'}, 'color': '#00c853'},
            {'if': {'filter_query': '{Index Contrib (bps)} < 0', 'column_id': 'Index Contrib (bps)'}, 'color': '#ff1744'},
        ]
    )

    return html.Div([
        metrics,
        dbc.Row([
            dbc.Col(dcc.Graph(figure=idx_fig), width=8),
            dbc.Col(dcc.Graph(figure=pie_fig), width=4),
        ], className="mb-4"),
        html.H5("1M Return Contribution"),
        table
    ])


def layout():
    return dbc.Container([
        html.H2("🇨🇳 CFETS RMB Index Monitor", className="mb-4 text-primary"),
        html.P("Real-time replication of the CFETS RMB exchange rate index using official 2024 weights.", className="lead text-muted"),
        
        dbc.Button("🔄 Calculate Index", id="cfets-refresh-btn", color="primary", className="mb-4"),
        
        dcc.Loading([
            html.Div(id="cfets-output-container", children=compute_cfets(1))
        ])
    ], fluid=True, className="mt-4")

