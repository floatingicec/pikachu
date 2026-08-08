import dash
from dash import html, dcc, dash_table, callback_context
from dash.dependencies import Input, Output, State
import dash_bootstrap_components as dbc
import pandas as pd
import datetime as _dt
from typing import Any

from src.dash_app.app import app
from src.dashboard.ai_command_center_tab import (
    ai_tool_catalog, ai_committee_presets, build_research_run_card, build_agentic_workflow_record
)
from src.core.agentic_workflow import agentic_workflow_stages

# Global state to replace st.session_state for this MVP
class AIState:
    ai_research_runs = []
    ai_workflow_runs = []
    ai_hypotheses = []

ai_state = AIState()
_tool_lookup = {tool["id"]: tool for tool in ai_tool_catalog()}
_preset_names = {preset["name"]: preset for preset in ai_committee_presets()}

layout = html.Div([
    html.H3("AI Command Center"),
    html.P("Research-run control plane inspired by Vibe-Trading: prompts become auditable drafts before they move into planning.", className="text-muted"),
    dbc.Alert("Research and staging only. This page cannot execute trades.", color="warning"),
    
    dbc.Row([
        dbc.Col(dbc.Card(dbc.CardBody([html.H6("AI Workbenches", className="card-subtitle"), html.H4(str(len(ai_tool_catalog())))]))),
        dbc.Col(dbc.Card(dbc.CardBody([html.H6("Committee Presets", className="card-subtitle"), html.H4(str(len(ai_committee_presets())))]))),
        dbc.Col(dbc.Card(dbc.CardBody([html.H6("Draft Runs", className="card-subtitle"), html.H4(id="draft-runs-count", children="0")]))),
        dbc.Col(dbc.Card(dbc.CardBody([html.H6("Workflow Runs", className="card-subtitle"), html.H4(id="workflow-runs-count", children="0")])))
    ], className="mb-4"),
    
    dbc.Tabs([
        dbc.Tab(label="Command Center", tab_id="tab-cmd"),
        dbc.Tab(label="?? Vibe-Trading Autonomous Agents", tab_id="tab-vibe"),
        dbc.Tab(label="Agentic Workflow", tab_id="tab-flow"),
        dbc.Tab(label="Research Runs", tab_id="tab-runs"),
        dbc.Tab(label="Hypothesis Registry", tab_id="tab-hypo"),
        dbc.Tab(label="Committee Presets", tab_id="tab-presets"),
    ], id="ai-cmd-tabs", active_tab="tab-cmd"),
    
    html.Div(id="ai-cmd-content", className="mt-4")
])

@app.callback(
    [Output("ai-cmd-content", "children"), Output("draft-runs-count", "children"), Output("workflow-runs-count", "children")],
    [
        Input("ai-cmd-tabs", "active_tab"),
        Input("ai-create-draft-btn", "n_clicks", allow_optional=True),
        Input("ai-run-workflow-btn", "n_clicks", allow_optional=True),
        Input("ai-add-hypo-btn", "n_clicks", allow_optional=True),
    ],
    [
        State("ai-preset-select", "value", allow_optional=True),
        State("ai-prompt-input", "value", allow_optional=True),
        State("ai-tools-select", "value", allow_optional=True),
        State("hypo-title", "value", allow_optional=True),
        State("hypo-thesis", "value", allow_optional=True),
        State("hypo-status", "value", allow_optional=True),
        State("hypo-asset", "value", allow_optional=True),
    ],
)
def update_ai_cmd(active_tab, draft_clicks, flow_clicks, hypo_clicks, preset_name, prompt, tool_names, h_title, h_thesis, h_status, h_asset):
    ctx = callback_context
    triggered_id = ctx.triggered[0]['prop_id'].split('.')[0] if ctx.triggered else None
    
    catalog = ai_tool_catalog()
    name_to_id = {tool["name"]: tool["id"] for tool in catalog}
    
    # Handle button clicks
    if triggered_id == "ai-create-draft-btn" and preset_name and prompt and tool_names:
        preset = _preset_names[preset_name]
        card = build_research_run_card(prompt=prompt, preset_id=str(preset["id"]), selected_tools=[name_to_id[name] for name in tool_names if name in name_to_id])
        ai_state.ai_research_runs.insert(0, card)
        
    if triggered_id == "ai-run-workflow-btn" and preset_name and prompt and tool_names:
        preset = _preset_names[preset_name]
        card = build_research_run_card(prompt=prompt, preset_id=str(preset["id"]), selected_tools=[name_to_id[name] for name in tool_names if name in name_to_id])
        workflow = build_agentic_workflow_record(card)
        ai_state.ai_research_runs.insert(0, card)
        ai_state.ai_workflow_runs.insert(0, workflow)
        
    if triggered_id == "ai-add-hypo-btn" and h_title and h_thesis:
        ai_state.ai_hypotheses.insert(0, {
            "created_at": _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
            "title": h_title.strip(), "thesis": h_thesis.strip(), "status": h_status, "asset_class": h_asset
        })

    # Render Content
    content = html.Div()
    if active_tab == "tab-cmd":
        opts = list(_preset_names.keys())
        default_preset = opts[0] if opts else None
        
        content = html.Div([
            dbc.Row([
                dbc.Col([
                    html.Label("Committee preset"),
                    dcc.Dropdown(id="ai-preset-select", options=[{"label": k, "value": k} for k in opts], value=preset_name or default_preset, className="text-dark")
                ], md=4)
            ]),
            html.Div(id="ai-preset-info", className="mt-3"),
            html.Label("Research prompt", className="mt-3"),
            dbc.Textarea(id="ai-prompt-input", value=prompt or "Review the best FX/rates trade candidates for the next policy catalyst.", style={"height": "110px"}),
            html.Label("Tools to include in the run card", className="mt-3"),
            dcc.Dropdown(id="ai-tools-select", options=[{"label": tool["name"], "value": tool["name"]} for tool in catalog], value=tool_names or [catalog[0]["name"]], multi=True, className="text-dark mb-4"),
            dbc.Row([
                dbc.Col([dbc.Button("Create Draft Research Run", id="ai-create-draft-btn", color="primary", className="w-100")]),
                dbc.Col([dbc.Button("Run Agentic Workflow (Dry Run)", id="ai-run-workflow-btn", color="secondary", className="w-100")])
            ])
        ])
    elif active_tab == "tab-vibe":
        content = html.Div([
            html.H5("?? HKUDS Vibe-Trading Autonomous Agent Control Plane"),
            dbc.Alert(
                "Capability preview only. Live agent telemetry and verified trade "
                "activity are not connected; no execution claims are shown.",
                color="warning",
            ),
            dbc.Row([
                dbc.Col(dbc.Card(dbc.CardBody([html.H6("Active Agent Network"), html.H3("Not connected", className="text-warning")])), md=3),
                dbc.Col(dbc.Card(dbc.CardBody([html.H6("Market Sentiment Index"), html.H4("Unavailable", className="text-warning")])), md=3),
                dbc.Col(dbc.Card(dbc.CardBody([html.H6("Verified Trades"), html.H4("0", className="text-muted")])), md=3),
                dbc.Col(dbc.Card(dbc.CardBody([html.H6("Agent Risk Gate"), html.H4("BLOCKED", className="text-danger")])), md=3),
            ], className="mb-4"),
            html.H6("Configured Agent Capabilities (not live)"),
            dash_table.DataTable(
                data=[
                    {"Agent ID": "Agent-Alpha", "Role": "Macro Sentiment Monitor", "Model": "Unconfigured", "Status": "Not connected", "Confidence": "Unavailable"},
                    {"Agent ID": "Agent-Beta", "Role": "FX Carry & Arbitrage", "Model": "Unconfigured", "Status": "Not connected", "Confidence": "Unavailable"},
                    {"Agent ID": "Agent-Gamma", "Role": "Volatility Surface Hedger", "Model": "Unconfigured", "Status": "Not connected", "Confidence": "Unavailable"},
                    {"Agent ID": "Agent-Delta", "Role": "Risk Guardrail & Stop Loss", "Model": "Rules Engine", "Status": "Blocked", "Confidence": "Unavailable"}
                ],
                columns=[{"name": k, "id": k} for k in ["Agent ID", "Role", "Model", "Status", "Confidence"]],
                style_header={'backgroundColor': '#222222', 'color': 'white', 'fontWeight': 'bold'},
                style_cell={'backgroundColor': '#111111', 'color': 'white', 'textAlign': 'left'},
            )
        ])

    elif active_tab == "tab-flow":
        stage_rows = [{"Stage": stage["name"], "ID": stage["id"], "Purpose": stage["purpose"], "Human Approval": "Yes" if stage["requires_human_approval"] else "No"} for stage in agentic_workflow_stages()]
        stage_table = dash_table.DataTable(data=stage_rows, columns=[{"name": i, "id": i} for i in stage_rows[0].keys()], style_header={'backgroundColor': '#222222', 'color': 'white'}, style_cell={'backgroundColor': '#111111', 'color': 'white'})
        
        latest_flow = html.Div("No workflow runs yet.")
        if ai_state.ai_workflow_runs:
            latest = ai_state.ai_workflow_runs[0]
            metrics = dbc.Row([
                dbc.Col(dbc.Card(dbc.CardBody([html.H6("Status", className="card-subtitle"), html.H4(latest["status"])]))),
                dbc.Col(dbc.Card(dbc.CardBody([html.H6("Queued Tools", className="card-subtitle"), html.H4(str(len(latest.get("tool_run_queue", []))))]))),
                dbc.Col(dbc.Card(dbc.CardBody([html.H6("Audit Steps", className="card-subtitle"), html.H4(str(len(latest.get("audit_log", []))))]))),
                dbc.Col(dbc.Card(dbc.CardBody([html.H6("Trade Execution", className="card-subtitle"), html.H4("Blocked")])))
            ], className="mb-4")
            
            audit_log = latest.get("audit_log", [])
            audit_table = html.Div("No audit steps.")
            if audit_log:
                audit_table = dash_table.DataTable(data=audit_log, columns=[{"name": i, "id": i} for i in audit_log[0].keys()], style_header={'backgroundColor': '#222222', 'color': 'white'}, style_cell={'backgroundColor': '#111111', 'color': 'white'})
                
            latest_flow = html.Div([metrics, html.H5("Latest Workflow Audit"), audit_table])
            
        content = html.Div([html.H5("Workflow Stages"), stage_table, html.Hr(), latest_flow])
        
    elif active_tab == "tab-runs":
        if not ai_state.ai_research_runs:
            content = dbc.Alert("No draft runs yet.", color="info")
        else:
            display_rows = [{"created_at": r["created_at"], "status": r["status"], "preset_id": r["preset_id"], "tools": ", ".join(r["selected_tools"]), "prompt": r["prompt"]} for r in ai_state.ai_research_runs]
            content = dash_table.DataTable(data=display_rows, columns=[{"name": i, "id": i} for i in display_rows[0].keys()], style_header={'backgroundColor': '#222222', 'color': 'white'}, style_cell={'backgroundColor': '#111111', 'color': 'white'})
            
    elif active_tab == "tab-hypo":
        form = dbc.Row([
            dbc.Col([html.Label("Title"), dbc.Input(id="hypo-title", type="text")]),
            dbc.Col([html.Label("Status"), dcc.Dropdown(id="hypo-status", options=[{"label": x, "value": x} for x in ["exploring", "testing", "validated", "rejected", "monitoring"]], value="exploring", className="text-dark")]),
            dbc.Col([html.Label("Primary Asset"), dcc.Dropdown(id="hypo-asset", options=[{"label": x, "value": x} for x in ["FX", "Rates", "FX Options", "Equities", "Commodities", "Cross-Asset"]], value="FX", className="text-dark")])
        ])
        
        table = dbc.Alert("No hypotheses yet.", color="info")
        if ai_state.ai_hypotheses:
            table = dash_table.DataTable(data=ai_state.ai_hypotheses, columns=[{"name": i, "id": i} for i in ai_state.ai_hypotheses[0].keys()], style_header={'backgroundColor': '#222222', 'color': 'white'}, style_cell={'backgroundColor': '#111111', 'color': 'white'})
            
        content = html.Div([
            form,
            html.Label("Thesis", className="mt-2"),
            dbc.Textarea(id="hypo-thesis", style={"height": "80px"}),
            dbc.Button("Add Hypothesis", id="ai-add-hypo-btn", color="primary", className="mt-3"),
            html.Hr(),
            table
        ])
        
    elif active_tab == "tab-presets":
        rows = [{"Committee": p["name"], "Brief": p["brief"], "Tools": ", ".join(_tool_lookup[t]["name"] for t in p["tool_ids"] if t in _tool_lookup), "Outputs": p["outputs"]} for p in ai_committee_presets()]
        content = dash_table.DataTable(data=rows, columns=[{"name": i, "id": i} for i in rows[0].keys()], style_header={'backgroundColor': '#222222', 'color': 'white'}, style_cell={'backgroundColor': '#111111', 'color': 'white', 'textAlign': 'left', 'whiteSpace': 'normal', 'height': 'auto'})

    return content, str(len(ai_state.ai_research_runs)), str(len(ai_state.ai_workflow_runs))

@app.callback(
    [Output("ai-preset-info", "children"), Output("ai-tools-select", "value")],
    Input("ai-preset-select", "value"),
    State("ai-tools-select", "value"),
    prevent_initial_call=False
)
def update_preset_info(preset_name, current_tools):
    if not preset_name: return html.Div(), current_tools
    preset = _preset_names[preset_name]
    default_tools = [_tool_lookup[tool_id]["name"] for tool_id in preset["tool_ids"] if tool_id in _tool_lookup]
    info = dbc.Alert(f"{preset['brief']}\n\nExpected output: {preset['outputs']}", color="info")
    return info, default_tools
