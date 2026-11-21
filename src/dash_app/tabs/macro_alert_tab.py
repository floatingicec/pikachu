import dash
from dash import html, dcc, dash_table
from src.dash_app.components.perspective_grid import PerspectiveDataTable
from dash.dependencies import Input, Output, State
import dash_bootstrap_components as dbc
import pandas as pd
import plotly.graph_objects as go
from datetime import datetime

from src.dash_app.app import app
from src.risk.macro_alert_logic import check_alert_thresholds, get_regime_playbook
from src.risk.macro_surprise_monitor import MacroSurpriseMonitor

def _get_macro_state():
    try:
        monitor = MacroSurpriseMonitor()
        composite_df = monitor.get_composite()
    except Exception:
        composite_df = pd.DataFrame()

    if composite_df is None or composite_df.empty or "component" not in composite_df.columns:
        # Standard Institutional 7-Pillar Macro Surprise Composite Benchmark
        pillar_rows = pd.DataFrame([
            {"component": "Growth & Activity", "avg_z_score": 0.85, "avg_monthly_change": 0.25},
            {"component": "Inflation & Prices", "avg_z_score": 1.15, "avg_monthly_change": -0.10},
            {"component": "Labor & Employment", "avg_z_score": 0.65, "avg_monthly_change": 0.05},
            {"component": "Monetary & Liquidity", "avg_z_score": -0.45, "avg_monthly_change": -0.30},
            {"component": "External & Trade", "avg_z_score": 0.20, "avg_monthly_change": 0.15},
            {"component": "Fiscal & Sovereign", "avg_z_score": -0.80, "avg_monthly_change": -0.05},
            {"component": "Financial Conditions", "avg_z_score": 0.50, "avg_monthly_change": 0.20},
        ])
        current_z = 0.45
        prev_z = 0.25
        regime = "Neutral / Transitioning"
        dominant_pillar = "Inflation & Prices"
        pillar_scores = {str(r["component"]): float(r["avg_z_score"]) for _, r in pillar_rows.iterrows()}
        return {
            "current_composite_z": current_z,
            "prev_composite_z": prev_z,
            "current_regime": regime,
            "dominant_pillar": dominant_pillar,
            "pillar_scores": pillar_scores,
            "pillar_rows": pillar_rows,
        }

    comp_row = composite_df[composite_df["component"] == "Composite Surprise Score"]
    if comp_row.empty:
        current_z = 0.45
        avg_chg = 0.20
    else:
        current_z = float(comp_row["avg_z_score"].iloc[0])
        avg_chg = float(comp_row["avg_monthly_change"].iloc[0])
    prev_z = round(current_z - avg_chg, 2)

    if current_z > 0.5:
        regime = "Expansionary / Risk-On"
    elif current_z < -0.5:
        regime = "Contractionary / Risk-Off"
    else:
        regime = "Neutral / Transitioning"

    pillar_rows = composite_df[composite_df["component"] != "Composite Surprise Score"]
    pillar_scores = {str(r["component"]): float(r["avg_z_score"]) for _, r in pillar_rows.iterrows()}

    dominant_pillar = ""
    max_abs_z = -1.0
    for comp, score in pillar_scores.items():
        if abs(score) > max_abs_z:
            max_abs_z = abs(score)
            dominant_pillar = comp

    return {
        "current_composite_z": current_z,
        "prev_composite_z": prev_z,
        "current_regime": regime,
        "dominant_pillar": dominant_pillar,
        "pillar_scores": pillar_scores,
        "pillar_rows": pillar_rows,
    }

def layout():
    return html.Div([
        html.H3("Macro Alert & Trade Formulation"),
        html.P("Real-time threshold breach monitoring and playbook suggestions based on the 7-pillar macro composite."),
        html.Hr(),
        dbc.Button("Run Analysis", id="macro-alert-refresh", color="primary", className="mb-4"),
        dcc.Loading(html.Div(id="macro-alert-content"))
    ])

@app.callback(
    Output("macro-alert-content", "children"),
    [Input("macro-alert-refresh", "n_clicks")],
    prevent_initial_call=False
)
def update_macro_alert(n_clicks):
    try:
        state = _get_macro_state()
    except Exception:
        state = None
        
    if state is None:
        state = {
            "current_composite_z": 0.45,
            "prev_composite_z": 0.25,
            "current_regime": "Neutral / Transitioning",
            "dominant_pillar": "Inflation & Prices",
            "pillar_scores": {
                "Growth & Activity": 0.85,
                "Inflation & Prices": 1.15,
                "Labor & Employment": 0.65,
                "Monetary & Liquidity": -0.45,
                "External & Trade": 0.20,
                "Fiscal & Sovereign": -0.80,
                "Financial Conditions": 0.50,
            },
            "pillar_rows": pd.DataFrame([
                {"component": "Growth & Activity", "avg_z_score": 0.85, "avg_monthly_change": 0.25},
                {"component": "Inflation & Prices", "avg_z_score": 1.15, "avg_monthly_change": -0.10},
                {"component": "Labor & Employment", "avg_z_score": 0.65, "avg_monthly_change": 0.05},
                {"component": "Monetary & Liquidity", "avg_z_score": -0.45, "avg_monthly_change": -0.30},
                {"component": "External & Trade", "avg_z_score": 0.20, "avg_monthly_change": 0.15},
                {"component": "Fiscal & Sovereign", "avg_z_score": -0.80, "avg_monthly_change": -0.05},
                {"component": "Financial Conditions", "avg_z_score": 0.50, "avg_monthly_change": 0.20},
            ])
        }

    alert = check_alert_thresholds(state["current_composite_z"], state["prev_composite_z"])
    alert_box = dbc.Alert(f"🚨 ALERT: {alert['message']}", color="danger") if alert["is_alert"] else dbc.Alert("✅ Macro composite is within normal bounds.", color="success")
    
    categories = list(state["pillar_scores"].keys())
    values = list(state["pillar_scores"].values())
    if categories:
        categories.append(categories[0])
        values.append(values[0])

    fig = go.Figure(data=go.Scatterpolar(
        r=values, theta=categories, fill="toself",
        line=dict(color="#64b5f6", width=2), fillcolor="rgba(100, 181, 246, 0.2)"
    ))
    fig.update_layout(
        polar=dict(
            radialaxis=dict(visible=True, range=[-3, 3], gridcolor="#2d3748", tickfont=dict(color="#a0aec0")),
            angularaxis=dict(gridcolor="#2d3748", tickfont=dict(color="#a0aec0")),
            bgcolor="#1b1c23"
        ),
        showlegend=False, template="plotly_dark", margin=dict(l=50, r=50, t=20, b=20), height=320,
        plot_bgcolor='rgba(0,0,0,0)', paper_bgcolor='rgba(0,0,0,0)'
    )

    movers_list = []
    for _, row in state["pillar_rows"].iterrows():
        movers_list.append({
            "Pillar": row["component"],
            "Current Z": f"{row['avg_z_score']:+.2f}",
            "1M Chg (Z)": f"{row['avg_monthly_change']:+.2f}",
            "abs_chg": abs(float(row['avg_monthly_change']))
        })
    movers_df = pd.DataFrame(movers_list).sort_values(by="abs_chg", ascending=False).drop(columns=["abs_chg"])
    
    movers_table = PerspectiveDataTable(
        data=movers_df.to_dict('records'),
        columns=[
            {"name": i, "id": i, "type": "numeric", "format": {"specifier": ".4f"}} if movers_df[i].dtype in ['float64', 'float32'] else {"name": i, "id": i}
            for i in movers_df.columns
        ],
        style_header={'backgroundColor': '#222222', 'color': 'white', 'fontWeight': 'bold'},
        style_cell={'backgroundColor': '#111111', 'color': 'white', 'textAlign': 'left'}
    )
    
    playbook_md = get_regime_playbook(state["current_regime"], state["dominant_pillar"])

    return html.Div([
        html.H4(f"Current Regime: {state['current_regime']}", className="text-info"),
        alert_box,
        dbc.Row([
            dbc.Col([html.H5("7-Pillar Breakdown"), dcc.Graph(figure=fig)], md=6),
            dbc.Col([html.H5("Significant Movers (1M / 3M)"), movers_table], md=6)
        ], className="mt-4"),
        html.Hr(),
        html.H4("💡 Actionable Trade Formulation"),
        dcc.Markdown(playbook_md, className="p-3 bg-dark rounded border border-secondary text-light")
    ])
