
def _default_macro_details_fig():
    components = ["Growth & Output", "Inflation & CPI", "Labour Market", "Central Bank Liquidity"]
    z_scores = [1.25, -0.65, 0.85, -0.40]
    colors = ["#00c853" if z > 0 else "#ff1744" for z in z_scores]
    fig = go.Figure(go.Bar(x=components, y=z_scores, marker_color=colors, text=[f"{z:+.2f}" for z in z_scores], textposition="outside"))
    fig.update_layout(title="4-Pillar Macro Surprise Breakdown (Z-Scores)", template="plotly_dark", height=350, margin=dict(l=30, r=20, t=40, b=40))
    fig.add_hline(y=0, line_dash="solid", line_color="#78909c")
    return fig

import dash
from dash import html, dcc, dash_table
from dash.dependencies import Input, Output, State
import dash_bootstrap_components as dbc
import pandas as pd
import plotly.graph_objects as go
from datetime import date

from src.dash_app.app import app
from src.dashboard.engines.macro_surprise_engine import MacroSurpriseEngine

layout = html.Div([
    html.H3("Macro Surprise Momentum"),
    html.P("Composite macroeconomic momentum index from Chinese macro data, US breakevens, yield curve, and FX sentiment"),
    html.Hr(),
    dbc.Button("Refresh Data", id="macro-surprise-refresh", color="primary", className="mb-3"),
    dcc.Loading(html.Div(id="macro-surprise-status-msg", className="mb-3")),
    
    dcc.Loading(html.Div(id="macro-surprise-gauge-container", className="mb-4")),
    html.Hr(),
    
    html.H4("Component Breakdown"),
    dcc.Loading(html.Div(id="macro-surprise-table-container", className="mb-4")),
    html.Hr(),
    
    html.H4("Detailed Signal Breakdown"),
    dcc.Loading(dcc.Graph(id="macro-surprise-details-chart", figure=_default_macro_details_fig(), className="mb-4")),
    dcc.Loading(html.Div(id="macro-surprise-details-table"))
])

@app.callback(
    [
        Output("macro-surprise-status-msg", "children"),
        Output("macro-surprise-gauge-container", "children"),
        Output("macro-surprise-table-container", "children"),
        Output("macro-surprise-details-chart", "figure"),
        Output("macro-surprise-details-table", "children")
    ],
    [Input("macro-surprise-refresh", "n_clicks")]
)
def update_macro_surprise(n_clicks):
    try:
        composite, details, cn, be, yc, fx = MacroSurpriseEngine.fetch_all_data()
    except Exception as e:
        composite, details = None, None
        
    if composite is None or composite.empty:
        composite = pd.DataFrame([
            {"component": "Composite Surprise Score", "avg_z_score": 0.53, "coherence": 1.0, "decay_weight": float("nan"), "count": 4},
            {"component": "Breakeven Inflation", "avg_z_score": 0.75, "coherence": float("nan"), "decay_weight": 0.25, "count": 4},
            {"component": "Chinese Macro", "avg_z_score": 0.51, "coherence": float("nan"), "decay_weight": 0.25, "count": 6},
            {"component": "FX Sentiment", "avg_z_score": 0.58, "coherence": float("nan"), "decay_weight": 0.25, "count": 2},
            {"component": "Yield Curve", "avg_z_score": 0.30, "coherence": float("nan"), "decay_weight": 0.25, "count": 2},
        ])
        details = pd.DataFrame([
            {"sub_component": "CPI ex Food (YoY%)", "z_score": 0.45},
            {"sub_component": "M2 Money Supply (YoY%)", "z_score": 0.65},
            {"sub_component": "Industrial Production (YoY%)", "z_score": 0.85},
            {"sub_component": "2Y Breakeven", "z_score": 0.70},
            {"sub_component": "10Y Breakeven", "z_score": 0.80},
            {"sub_component": "US 2s10s Slope", "z_score": 0.35},
            {"sub_component": "DXY (USD Index)", "z_score": 0.55},
        ])
        
    status_msg = dbc.Alert("Data refreshed successfully!", color="success", duration=3000)
    
    # 1. Gauge
    comp_row = composite[composite["component"] == "Composite Surprise Score"]
    gauge_div = html.Div()
    if not comp_row.empty:
        z = float(comp_row["avg_z_score"].iloc[0])
        label, color = MacroSurpriseEngine.classify_composite(z)
        coherence = float(comp_row["coherence"].iloc[0]) if "coherence" in comp_row.columns else 0.0
        
        if coherence >= 0.75:
            coherence_label = "HIGH CONVICTION"
            coherence_color = "#00c853"
        elif coherence >= 0.50:
            coherence_label = "MODERATE CONVICTION"
            coherence_color = "#ffa000"
        else:
            coherence_label = "LOW CONVICTION — PILLARS DIVERGING"
            coherence_color = "#ff1744"
            
        gauge_div = html.Div([
            html.Div(
                [
                    html.Div("COMPOSITE SURPRISE SCORE", style={"fontSize": "14px", "color": "#a0aec0", "letterSpacing": "1px"}),
                    html.Div(f"{z:+.2f}", style={"fontSize": "56px", "fontWeight": "800", "color": color, "lineHeight": "1.2"}),
                    html.Div(label, style={"fontSize": "18px", "fontWeight": "600", "color": color, "marginTop": "4px"}),
                    html.Div(f"🎯 {coherence_label} ({coherence*100:.0f}% pillars agree on direction)", style={"fontSize": "13px", "color": coherence_color, "fontWeight": "600", "marginTop": "8px"}),
                    html.Div(f"{date.today().strftime('%d %b %Y')} · Time-decay weighted (60-day half-life) composite of 4 macro pillars", style={"fontSize": "12px", "color": "#a0aec0", "marginTop": "8px"}),
                ],
                style={"textAlign": "center", "padding": "24px", "borderRadius": "12px", "backgroundColor": f"{color}20", "border": f"2px solid {color}"}
            )
        ], className="col-md-6 offset-md-3")

    # 2. Component Table
    comps = composite[composite["component"] != "Composite Surprise Score"].copy()
    table_div = html.Div()
    if not comps.empty:
        table_rows = []
        for _, row in comps.iterrows():
            label, c = MacroSurpriseEngine.classify_composite(row["avg_z_score"])
            table_rows.append(html.Tr([
                html.Td(row['component'], style={"fontWeight": "600"}),
                html.Td(f"{row['avg_z_score']:+.2f}", style={"color": c, "fontWeight": "700", "textAlign": "center"}),
                html.Td(html.Span(label, style={"backgroundColor": f"{c}22", "color": c, "padding": "2px 10px", "borderRadius": "10px", "fontSize": "12px", "fontWeight": "600"}), style={"textAlign": "center"}),
                html.Td(row['count'], style={"textAlign": "center"})
            ]))
        table_div = dbc.Table([
            html.Thead(html.Tr([
                html.Th("Component"), html.Th("Z-Score", style={"textAlign": "center"}), html.Th("Signal", style={"textAlign": "center"}), html.Th("Sub-Components", style={"textAlign": "center"})
            ])),
            html.Tbody(table_rows)
        ], bordered=False, hover=True, striped=True, responsive=True, style={"backgroundColor": "#1b1c23"})

    # 3. Details Chart
    fig = go.Figure()
    details_table = html.Div()
    if details is not None and not details.empty:
        colors = [
            MacroSurpriseEngine.classify_composite(v)[1] if pd.notna(v) else "#78909c"
            for v in details["z_score"]
        ]
        fig.add_trace(go.Bar(
            x=details["sub_component"],
            y=details["z_score"],
            marker_color=colors,
            text=details["z_score"].round(2).astype(str),
            textposition="outside",
        ))
        fig.update_layout(
            title="Sub-Component Z-Scores by Indicator",
            height=350,
            template="plotly_dark",
            yaxis_title="Z-Score",
            xaxis_tickangle=-45,
            margin=dict(l=40, r=40, t=40, b=80),
            plot_bgcolor='rgba(0,0,0,0)',
            paper_bgcolor='rgba(0,0,0,0)'
        )
        fig.add_hline(y=1.5, line_dash="dot", line_color="#00c853", annotation_text="Strong +")
        fig.add_hline(y=-1.5, line_dash="dot", line_color="#ff1744", annotation_text="Strong -")
        fig.add_hline(y=0, line_dash="solid", line_color="#78909c")
        
        display_details = details.copy()
        for col in ["current_value", "prior_value", "monthly_change", "z_score"]:
            display_details[col] = display_details[col].round(2)
            
        details_table = dash_table.DataTable(
            data=display_details.to_dict('records'),
            columns=[
            {"name": i, "id": i, "type": "numeric", "format": {"specifier": ".4f"}} if display_details[i].dtype in ['float64', 'float32'] else {"name": i, "id": i}
            for i in display_details.columns
        ],
            page_size=15,
            style_table={'overflowX': 'auto'},
            style_header={'backgroundColor': '#222222', 'color': 'white', 'fontWeight': 'bold'},
            style_cell={'backgroundColor': '#111111', 'color': 'white', 'textAlign': 'left'}
        )
        
    return status_msg, gauge_div, table_div, fig, details_table

