import dash
from dash import html, dcc
from src.dash_app.components.perspective_grid import PerspectiveDataTable
from dash.dependencies import Input, Output
import dash_bootstrap_components as dbc
import pandas as pd
import plotly.graph_objects as go
from datetime import date

from src.dash_app.app import app
from src.risk.macro_alert_logic import check_alert_thresholds, get_regime_playbook
from src.risk.macro_surprise_monitor import MacroSurpriseMonitor


def _get_macro_state():
    monitor = MacroSurpriseMonitor()
    composite_df = monitor.get_composite()

    if composite_df is None or composite_df.empty or "component" not in composite_df.columns:
        return None

    comp_row = composite_df[composite_df["component"] == "Composite Surprise Score"]
    if comp_row.empty:
        return None

    current_z = float(comp_row["avg_z_score"].iloc[0])
    chg_1m_z = float(comp_row["avg_z_change_1m"].iloc[0]) if "avg_z_change_1m" in comp_row.columns else 0.0
    chg_3m_z = float(comp_row["avg_z_change_3m"].iloc[0]) if "avg_z_change_3m" in comp_row.columns else chg_1m_z
    as_of_date = str(comp_row["as_of_date"].iloc[0])[:10] if "as_of_date" in comp_row.columns else str(date.today())

    prev_z = round(current_z - chg_1m_z, 2)
    prev_3m_z = round(current_z - chg_3m_z, 2)

    if current_z > 0.5:
        regime = "Expansionary / Risk-On"
    elif current_z < -0.5:
        regime = "Contractionary / Risk-Off"
    else:
        regime = "Neutral / Transitioning"

    pillar_rows = composite_df[composite_df["component"] != "Composite Surprise Score"].copy()
    if "avg_z_change_1m" not in pillar_rows.columns:
        pillar_rows["avg_z_change_1m"] = 0.0
    if "avg_z_change_3m" not in pillar_rows.columns:
        pillar_rows["avg_z_change_3m"] = 0.0
    if "as_of_date" not in pillar_rows.columns:
        pillar_rows["as_of_date"] = as_of_date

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
        "prev_3m_composite_z": prev_3m_z,
        "chg_1m_z": chg_1m_z,
        "chg_3m_z": chg_3m_z,
        "as_of_date": as_of_date,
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
    except Exception as exc:
        return dbc.Alert(f"Error computing 7-pillar macro alert state: {exc}", color="danger")

    if state is None:
        return dbc.Alert(
            "DataStatus.UNAVAILABLE: Canonical macro & market series required for the 7-pillar composite are unavailable.",
            color="warning",
        )

    alert = check_alert_thresholds(
        state["current_composite_z"],
        state["prev_composite_z"],
        prev_3m_z=state["prev_3m_composite_z"],
        pillar_scores=state["pillar_scores"],
        as_of_date=state["as_of_date"],
    )
    alert_box = (
        dbc.Alert(f"🚨 ALERT ({alert['evaluated_at']}): {alert['message']}", color="danger")
        if alert["is_alert"]
        else dbc.Alert(f"✅ NORMAL ({alert['evaluated_at']}): {alert['message']}", color="success")
    )

    rules_df = pd.DataFrame(alert.get("rules", []))
    rules_table = PerspectiveDataTable(
        id="macro-alert-rules-table",
        data=rules_df.to_dict("records"),
        columns=[{"name": c, "id": c} for c in rules_df.columns],
        style_table={"overflowX": "auto"},
        style_cell={"backgroundColor": "#111111", "color": "white", "textAlign": "left", "padding": "6px", "fontSize": "12px"},
        style_header={"backgroundColor": "#222222", "color": "white", "fontWeight": "bold"},
        style_data_conditional=[
            {"if": {"filter_query": '{Status} = "BREACH"', "column_id": "Status"}, "backgroundColor": "#991b1b", "color": "white", "fontWeight": "bold"},
            {"if": {"filter_query": '{Status} = "WATCH"', "column_id": "Status"}, "backgroundColor": "#92400e", "color": "white", "fontWeight": "bold"},
            {"if": {"filter_query": '{Status} = "NORMAL"', "column_id": "Status"}, "color": "#22c55e", "fontWeight": "bold"},
        ],
    ) if not rules_df.empty else html.Div()

    categories = list(state["pillar_scores"].keys())
    values = list(state["pillar_scores"].values())
    if categories:
        categories.append(categories[0])
        values.append(values[0])

    fig = go.Figure(data=go.Scatterpolar(
        r=values, theta=categories, fill="toself",
        line=dict(color="#64b5f6", width=2), fillcolor="rgba(100, 181, 246, 0.25)",
    ))
    fig.update_layout(
        polar=dict(
            radialaxis=dict(visible=True, range=[-3, 3], gridcolor="#2d3748", tickfont=dict(color="#a0aec0", size=10)),
            angularaxis=dict(gridcolor="#2d3748", tickfont=dict(color="#e2e8f0", size=11)),
            bgcolor="#1b1c23",
        ),
        showlegend=False,
        template="plotly_dark",
        margin=dict(l=115, r=115, t=45, b=45),
        height=390,
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
    )

    movers_list = []
    for _, row in state["pillar_rows"].iterrows():
        z_cur = float(row["avg_z_score"])
        z_1m = float(row["avg_z_change_1m"])
        z_3m = float(row["avg_z_change_3m"])
        movers_list.append({
            "Pillar": str(row["component"]),
            "Current Z": round(z_cur, 2),
            "1M Chg (Z)": round(z_1m, 2),
            "3M Chg (Z)": round(z_3m, 2),
            "Signal": str(row.get("signal", "Neutral")),
            "As Of": str(row.get("as_of_date", state["as_of_date"]))[:10],
            "abs_chg": abs(z_1m),
        })
    movers_df = pd.DataFrame(movers_list).sort_values(by="abs_chg", ascending=False).drop(columns=["abs_chg"])

    movers_table = PerspectiveDataTable(
        id="macro-alert-movers-table",
        data=movers_df.to_dict("records"),
        columns=[
            {"name": i, "id": i, "type": "numeric", "format": {"specifier": "+.2f"}}
            if movers_df[i].dtype in ["float64", "float32"] else {"name": i, "id": i}
            for i in movers_df.columns
        ],
        style_table={"overflowX": "auto"},
        style_header={"backgroundColor": "#222222", "color": "white", "fontWeight": "bold"},
        style_cell={"backgroundColor": "#111111", "color": "white", "textAlign": "left", "padding": "7px"},
        style_data_conditional=[
            {"if": {"filter_query": "{Current Z} > 0.5", "column_id": "Current Z"}, "color": "#22c55e", "fontWeight": "bold"},
            {"if": {"filter_query": "{Current Z} < -0.5", "column_id": "Current Z"}, "color": "#f87171", "fontWeight": "bold"},
        ],
    )

    playbook_md = get_regime_playbook(
        state["current_regime"],
        state["dominant_pillar"],
        pillar_scores=state["pillar_scores"],
    )

    kpis = dbc.Row([
        dbc.Col(dbc.Card(dbc.CardBody([html.Small("CURRENT REGIME"), html.H5(state["current_regime"], className="text-info mb-0")])), md=3, xs=6),
        dbc.Col(dbc.Card(dbc.CardBody([html.Small("COMPOSITE Z-SCORE"), html.H5(f"{state['current_composite_z']:+.2f}σ", className="mb-0")])), md=3, xs=6),
        dbc.Col(dbc.Card(dbc.CardBody([html.Small("1M / 3M Z VELOCITY"), html.H5(f"{state['chg_1m_z']:+.2f}σ / {state['chg_3m_z']:+.2f}σ", className="mb-0")])), md=3, xs=6),
        dbc.Col(dbc.Card(dbc.CardBody([html.Small(f"PILLARS ({state['as_of_date']})"), html.H5(f"{len(state['pillar_scores'])} / 7 Active", className="mb-0")])), md=3, xs=6),
    ], className="g-2 mb-3")

    return html.Div([
        kpis,
        alert_box,
        html.H6("Alert Rules & Threshold Guardrails", className="mt-3 mb-2"),
        rules_table,
        dbc.Row([
            dbc.Col([html.H5("7-Pillar Macro Radar"), dcc.Graph(id="macro-alert-radar-chart", figure=fig)], lg=6, xs=12),
            dbc.Col([html.H5("Significant Movers (1M / 3M Z-Delta)"), movers_table], lg=6, xs=12),
        ], className="mt-4 g-3"),
        html.Hr(),
        html.H4("💡 Actionable Trade Formulation"),
        dcc.Markdown(playbook_md, className="p-3 bg-dark rounded border border-secondary text-light"),
    ])
