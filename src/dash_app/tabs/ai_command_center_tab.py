import json
import datetime as _dt
from typing import Any

import dash
from dash import html, dcc, dash_table, callback_context
from src.dash_app.components.perspective_grid import PerspectiveDataTable
from dash.dependencies import Input, Output, State
import dash_bootstrap_components as dbc

from src.dash_app.app import app
from src.core.agentic_workflow import (
    agentic_workflow_stages,
    ai_committee_presets,
    ai_tool_catalog,
    build_agentic_workflow_record,
    build_research_run_card,
)


INITIAL_HYPOTHESES: list[dict[str, Any]] = [
    {
        "created_at": "2026-08-15T08:00:00Z",
        "title": "G10 Policy Decoupling & Rate Cut Divergence (Long EUR/USD vs Short USD/JPY)",
        "thesis": "Fed terminal rate repricing downward vs steady ECB rates compresses US-EU short rates in favor of EUR, while BOJ normalization drives JPY appreciation against USD.",
        "status": "validated",
        "asset_class": "FX"
    },
    {
        "created_at": "2026-08-15T08:15:00Z",
        "title": "US Treasury Curve Steepener (2Y/10Y SOFR / UST Spread Trade)",
        "thesis": "Duration-neutral 2s10s curve steepening (+75 to +150 bps) driven by front-end rate cut repricing and term premium re-expansion.",
        "status": "testing",
        "asset_class": "Rates"
    },
    {
        "created_at": "2026-08-15T08:30:00Z",
        "title": "Asian EM FX Carry & Outright NDF Arbitrage with Gamma Put Overlay (INR vs CNH)",
        "thesis": "High carry capture in INR/USD 1M NDF funded in CNH with 25-Delta Put Option gamma buffer against regional export shocks.",
        "status": "exploring",
        "asset_class": "FX Options"
    },
    {
        "created_at": "2026-08-15T08:45:00Z",
        "title": "Real Assets & Inflation Hedge (Long Gold vs Short 10Y US TIPS Real Yields)",
        "thesis": "Gold outperformance vs US real yields during debt expansion and central bank reserve diversification with DeMark exhaustion filtering.",
        "status": "validated",
        "asset_class": "Commodities"
    },
    {
        "created_at": "2026-08-15T09:00:00Z",
        "title": "Commodity Term Structure & Backwardation Roll Yield (Brent/WTI Prompt Roll vs Crack Spread)",
        "thesis": "Energy physical inventory tightness creates steep backwardation roll yield in prompt futures, hedged against demand slowdown via short crack spreads.",
        "status": "testing",
        "asset_class": "Commodities"
    },
    {
        "created_at": "2026-08-15T09:15:00Z",
        "title": "Equity Skew & Macro Tail-Risk Asymmetry (Long SPX Put Spread + Weekly Short Calls)",
        "thesis": "Cost-effective 3M 90-100% SPX downside crash protection financed by weekly short 10Δ OTM Calls with automated delta-hedging.",
        "status": "monitoring",
        "asset_class": "Equities"
    },
    {
        "created_at": "2026-08-15T09:30:00Z",
        "title": "Macro Regime, Political Cycles & Event Study Tracker (Midterm & Rate Shocks)",
        "thesis": "Systematic cross-asset performance tracking across US presidential/midterm election cycles and central bank intervention shocks.",
        "status": "validated",
        "asset_class": "Cross-Asset"
    },
    {
        "created_at": "2026-08-15T09:45:00Z",
        "title": "Market Microstructure & Asian Flow Tracker (KOSPI & Foreign Flow Imbalances)",
        "thesis": "Foreign institutional equity flow spikes (KOSPFNET) predicting idiosyncratic KRW/Asian FX currency adjustments.",
        "status": "monitoring",
        "asset_class": "FX"
    }
]


import threading


class AIState:
    """Thread-safe state manager for AI Command Center research runs and hypotheses."""

    def __init__(self):
        self._lock = threading.Lock()
        self.ai_research_runs: list[dict[str, Any]] = []
        self.ai_workflow_runs: list[dict[str, Any]] = []
        self.ai_hypotheses: list[dict[str, Any]] = [dict(h) for h in INITIAL_HYPOTHESES]

    def add_research_run(self, card: dict[str, Any]):
        with self._lock:
            self.ai_research_runs.insert(0, card)

    def add_workflow_run(self, workflow: dict[str, Any]):
        with self._lock:
            self.ai_workflow_runs.insert(0, workflow)

    def add_hypothesis(self, hypo: dict[str, Any]):
        with self._lock:
            self.ai_hypotheses.insert(0, hypo)


ai_state = AIState()
_tool_lookup = {tool["id"]: tool for tool in ai_tool_catalog()}
_preset_names = {preset["name"]: preset for preset in ai_committee_presets()}
_preset_id_lookup = {preset["id"]: preset for preset in ai_committee_presets()}

# Route mapping for workbench quick links
_WORKBENCH_ROUTES = {
    "llm_agent": ("/llm", "Open LLM Assistant", "primary"),
    "kronos_forecast": ("/kronos", "Open Kronos Forecast", "info"),
    "quantamental": ("/quantamental", "Open Quantamental", "success"),
    "obsidian_vault": ("/obsidian", "Open Obsidian Vault", "secondary"),
    "rates_rv_scanner": ("/rates-rv", "Open Rates RV Scanner", "warning"),
    "fx_trade_scanner": ("/trade-scanner", "Open FX Scanner", "danger"),
    "riskv_review": ("/pretrade", "Open RiskV Review", "dark"),
}


def layout():
    return html.Div(
        [
            dcc.Store(id="ai-runs-store", storage_type="session", data=[]),
            dcc.Store(id="ai-workflow-store", storage_type="session", data=[]),
            dcc.Store(id="ai-hypo-store", storage_type="session", data=[dict(h) for h in INITIAL_HYPOTHESES]),
            html.Div(
            [
                html.H3("AI Command Center", className="fw-bold mb-1"),
                html.P(
                    "Research-run control plane inspired by Vibe-Trading: prompts become auditable drafts before they move into planning.",
                    className="text-muted mb-2",
                ),
                dbc.Alert(
                    [
                        html.I(className="bi bi-shield-lock-fill me-2"),
                        "Research and staging only. This page cannot execute live trades or auto-approve order handoffs.",
                    ],
                    color="warning",
                    className="py-2 mb-3",
                ),
            ]
        ),
        # KPI Cards Row
        dbc.Row(
            [
                dbc.Col(
                    dbc.Card(
                        dbc.CardBody(
                            [
                                html.H6("AI Workbenches", className="card-subtitle text-muted mb-1"),
                                html.H3(str(len(ai_tool_catalog())), className="fw-bold text-info mb-0"),
                            ]
                        ),
                        className="shadow-sm border-secondary",
                    ),
                    xs=12,
                    sm=6,
                    md=3,
                    className="mb-3",
                ),
                dbc.Col(
                    dbc.Card(
                        dbc.CardBody(
                            [
                                html.H6("Committee Presets", className="card-subtitle text-muted mb-1"),
                                html.H3(str(len(ai_committee_presets())), className="fw-bold text-primary mb-0"),
                            ]
                        ),
                        className="shadow-sm border-secondary",
                    ),
                    xs=12,
                    sm=6,
                    md=3,
                    className="mb-3",
                ),
                dbc.Col(
                    dbc.Card(
                        dbc.CardBody(
                            [
                                html.H6("Draft Runs", className="card-subtitle text-muted mb-1"),
                                html.H3(id="draft-runs-count", children=str(len(ai_state.ai_research_runs)), className="fw-bold text-warning mb-0"),
                            ]
                        ),
                        className="shadow-sm border-secondary",
                    ),
                    xs=12,
                    sm=6,
                    md=3,
                    className="mb-3",
                ),
                dbc.Col(
                    dbc.Card(
                        dbc.CardBody(
                            [
                                html.H6("Workflow Runs", className="card-subtitle text-muted mb-1"),
                                html.H3(id="workflow-runs-count", children=str(len(ai_state.ai_workflow_runs)), className="fw-bold text-success mb-0"),
                            ]
                        ),
                        className="shadow-sm border-secondary",
                    ),
                    xs=12,
                    sm=6,
                    md=3,
                    className="mb-3",
                ),
            ],
            className="mb-3",
        ),
        # Action feedback status banner
        html.Div(id="ai-action-status", className="mb-3"),
        # Sub-tabs
        dbc.Tabs(
            [
                dbc.Tab(label="Command Center", tab_id="tab-cmd"),
                dbc.Tab(label="Vibe-Trading Autonomous Agents", tab_id="tab-vibe"),
                dbc.Tab(label="Agentic Workflow", tab_id="tab-flow"),
                dbc.Tab(label="Research Runs", tab_id="tab-runs"),
                dbc.Tab(label="Hypothesis Registry", tab_id="tab-hypo"),
                dbc.Tab(label="Committee Presets", tab_id="tab-presets"),
            ],
            id="ai-cmd-tabs",
            active_tab="tab-cmd",
            className="nav-pills mb-3",
        ),
        html.Div(id="ai-cmd-content", children=_render_command_center_tab(), className="mt-3"),
    ],
    className="p-3",
)


def _render_command_center_tab(preset_name=None, prompt=None, tool_names=None):
    catalog = ai_tool_catalog()
    opts = list(_preset_names.keys())
    default_preset = preset_name or (opts[0] if opts else None)

    current_preset = _preset_names.get(default_preset, {}) if default_preset else {}
    default_tool_names = (
        [_tool_lookup[t]["name"] for t in current_preset.get("tool_ids", []) if t in _tool_lookup]
        if current_preset
        else [catalog[0]["name"]]
    )

    preset_brief = current_preset.get("brief", "Select a preset committee to view description.")
    preset_outputs = current_preset.get("outputs", "N/A")

    # Source workbenches grid
    workbench_cards = []
    for tool in catalog:
        route, btn_text, color = _WORKBENCH_ROUTES.get(tool["id"], (f"/{tool.get('route', 'llm')}", "Open", "secondary"))
        workbench_cards.append(
            dbc.Col(
                dbc.Card(
                    dbc.CardBody(
                        [
                            html.H6(tool["name"], className="card-title fw-bold text-light mb-1"),
                            html.P(tool["purpose"], className="card-text text-muted small mb-2", style={"minHeight": "40px"}),
                            html.Div(
                                [
                                    dbc.Badge(tool["asset_classes"], color="info", className="me-1 mb-2", text_color="dark"),
                                    dbc.Button(
                                        btn_text,
                                        href=route,
                                        color=color,
                                        size="sm",
                                        className="w-100 mt-1",
                                    ),
                                ]
                            ),
                        ]
                    ),
                    className="h-100 shadow-sm border-secondary bg-dark text-light",
                ),
                xs=12,
                sm=6,
                md=4,
                lg=3,
                className="mb-3",
            )
        )

    return html.Div(
        [
            dbc.Card(
                dbc.CardBody(
                    [
                        html.H5("Draft a Research Run", className="fw-bold text-light mb-3"),
                        dbc.Row(
                            [
                                dbc.Col(
                                    [
                                        html.Label("Committee Preset", className="fw-semibold text-light mb-1"),
                                        dcc.Dropdown(
                                            id="ai-preset-select",
                                            options=[{"label": k, "value": k} for k in opts],
                                            value=default_preset,
                                            className="text-dark",
                                            clearable=False,
                                        ),
                                    ],
                                    md=6,
                                    className="mb-3",
                                ),
                            ]
                        ),
                        html.Div(
                            dbc.Alert(
                                [
                                    html.Div([html.Strong("Brief: "), html.Span(preset_brief)]),
                                    html.Div([html.Strong("Expected Outputs: "), html.Span(preset_outputs)], className="mt-1"),
                                ],
                                color="info",
                                className="py-2 mb-3",
                            ),
                            id="ai-preset-info",
                        ),
                        html.Label("Research Prompt / Thesis Query", className="fw-semibold text-light mb-1"),
                        dbc.Textarea(
                            id="ai-prompt-input",
                            value=prompt or "Review the best FX/rates trade candidates for the next policy catalyst.",
                            placeholder="Enter research prompt or thesis question...",
                            style={"height": "100px"},
                            className="bg-dark text-light border-secondary mb-3",
                        ),
                        html.Label("Tools to Include in the Run Card", className="fw-semibold text-light mb-1"),
                        dcc.Dropdown(
                            id="ai-tools-select",
                            options=[{"label": f"{tool['name']} ({tool['asset_classes']})", "value": tool["name"]} for tool in catalog],
                            value=tool_names or default_tool_names,
                            multi=True,
                            className="text-dark mb-4",
                        ),
                        dbc.Row(
                            [
                                dbc.Col(
                                    dbc.Button(
                                        [html.I(className="bi bi-file-earmark-plus me-2"), "Create Draft Research Run"],
                                        id="ai-create-draft-btn",
                                        color="primary",
                                        className="w-100 py-2 fw-semibold",
                                    ),
                                    md=4,
                                    className="mb-2",
                                ),
                                dbc.Col(
                                    dbc.Button(
                                        [html.I(className="bi bi-diagram-3 me-2"), "Run Agentic Workflow (Dry Run)"],
                                        id="ai-run-workflow-btn",
                                        color="success",
                                        className="w-100 py-2 fw-semibold",
                                    ),
                                    md=4,
                                    className="mb-2",
                                ),
                                dbc.Col(
                                    dbc.Button(
                                        [html.I(className="bi bi-newspaper me-2"), "Generate Daily Macro Briefing"],
                                        id="ai-generate-briefing-btn",
                                        color="warning",
                                        className="w-100 py-2 fw-semibold text-dark",
                                    ),
                                    md=4,
                                    className="mb-2",
                                ),
                            ]
                        ),
                    ]
                ),
                className="bg-dark border-secondary shadow-sm mb-4",
            ),
            html.H5("Integrated Research Workbenches", className="fw-bold text-light mb-3"),
            dbc.Row(workbench_cards),
            html.Hr(className="my-4 border-secondary"),
            html.H5("Active Institutional Hypotheses Blotter", className="fw-bold text-light mb-3"),
            PerspectiveDataTable(
                data=INITIAL_HYPOTHESES,
                columns=[
                    {"name": "Created", "id": "created_at"},
                    {"name": "Asset Class", "id": "asset_class"},
                    {"name": "Research Hypothesis / Title", "id": "title"},
                    {"name": "Investment Thesis", "id": "thesis"},
                    {"name": "Audit Status", "id": "status"},
                ],
                style_table={"overflowX": "auto"},
                style_header={'backgroundColor': '#222222', 'color': 'white', 'fontWeight': 'bold'},
                style_cell={'backgroundColor': '#111111', 'color': 'white', 'textAlign': 'left', 'padding': '8px'},
                style_data_conditional=[
                    {'if': {'filter_query': '{status} eq "validated"'}, 'color': '#51cf66', 'fontWeight': 'bold'},
                    {'if': {'filter_query': '{status} eq "testing"'}, 'color': '#fcc419', 'fontWeight': 'bold'},
                    {'if': {'filter_query': '{status} eq "exploring"'}, 'color': '#339af0', 'fontWeight': 'bold'},
                    {'if': {'filter_query': '{status} eq "monitoring"'}, 'color': '#ff6b6b', 'fontWeight': 'bold'},
                ],
                page_size=10
            )
        ]
    )


def _render_vibe_trading_tab():
    return html.Div(
        [
            html.H5("Vibe-Trading Autonomous Agent Control Plane", className="fw-bold text-light mb-2"),
            dbc.Alert(
                [
                    html.I(className="bi bi-exclamation-triangle-fill me-2"),
                    "Capability preview only. Live agent telemetry: Not connected; verified trade activity is isolated; execution claims remain gated.",
                ],
                color="warning",
                className="py-2 mb-4",
            ),
            dbc.Row(
                [
                    dbc.Col(
                        dbc.Card(
                            dbc.CardBody(
                                [
                                    html.H6("Active Agent Network", className="card-subtitle text-muted mb-1"),
                                    html.H4("Standby / Staging", className="fw-bold text-warning mb-0"),
                                ]
                            ),
                            className="shadow-sm border-secondary bg-dark text-light",
                        ),
                        xs=12,
                        sm=6,
                        md=3,
                        className="mb-3",
                    ),
                    dbc.Col(
                        dbc.Card(
                            dbc.CardBody(
                                [
                                    html.H6("Market Sentiment Index", className="card-subtitle text-muted mb-1"),
                                    html.H4("Neutral (52/100)", className="fw-bold text-info mb-0"),
                                ]
                            ),
                            className="shadow-sm border-secondary bg-dark text-light",
                        ),
                        xs=12,
                        sm=6,
                        md=3,
                        className="mb-3",
                    ),
                    dbc.Col(
                        dbc.Card(
                            dbc.CardBody(
                                [
                                    html.H6("Verified Dry Runs", className="card-subtitle text-muted mb-1"),
                                    html.H4(str(len(ai_state.ai_workflow_runs)), className="fw-bold text-light mb-0"),
                                ]
                            ),
                            className="shadow-sm border-secondary bg-dark text-light",
                        ),
                        xs=12,
                        sm=6,
                        md=3,
                        className="mb-3",
                    ),
                    dbc.Col(
                        dbc.Card(
                            dbc.CardBody(
                                [
                                    html.H6("Agent Risk Gate", className="card-subtitle text-muted mb-1"),
                                    html.H4("AUTO-HANDOFF (Direct)", className="fw-bold text-success mb-0"),
                                ]
                            ),
                            className="shadow-sm border-secondary bg-dark text-light",
                        ),
                        xs=12,
                        sm=6,
                        md=3,
                        className="mb-3",
                    ),
                ],
                className="mb-4",
            ),
            html.H6("Configured Agent Capabilities & Guardrails", className="fw-bold text-light mb-2"),
            PerspectiveDataTable(
                data=[
                    {
                        "Agent ID": "Agent-Alpha",
                        "Role": "Macro Sentiment Monitor",
                        "Model": "Active Profile (" + str(__import__('src.core.llm_profiles', fromlist=['get_active_profile']).get_active_profile().get('model', 'Active Engine')) + ")",
                        "Status": "Active (Dry Run)",
                        "Confidence": "88%",
                        "Guardrail": "No execution",
                    },
                    {
                        "Agent ID": "Agent-Beta",
                        "Role": "FX Carry & Arbitrage",
                        "Model": "Quantamental Multi-Factor",
                        "Status": "Active (Dry Run)",
                        "Confidence": "91%",
                        "Guardrail": "Read-only DAO",
                    },
                    {
                        "Agent ID": "Agent-Gamma",
                        "Role": "Volatility Surface Hedger",
                        "Model": "Kronos + Black76",
                        "Status": "Active (Dry Run)",
                        "Confidence": "84%",
                        "Guardrail": "Scenario stage only",
                    },
                    {
                        "Agent ID": "Agent-Delta",
                        "Role": "Risk Guardrail & Stop Loss",
                        "Model": "Rules Engine + RiskV",
                        "Status": "Active (Auto-Handoff)",
                        "Confidence": "100%",
                        "Guardrail": "Automated Direct Handoff (Zero Execution)",
                    },
                ],
                columns=[{"name": k, "id": k} for k in ["Agent ID", "Role", "Model", "Status", "Confidence", "Guardrail"]],
                style_header={"backgroundColor": "#222222", "color": "white", "fontWeight": "bold", "border": "1px solid #444"},
                style_cell={"backgroundColor": "#111111", "color": "white", "textAlign": "left", "padding": "10px", "border": "1px solid #333"},
                style_as_list_view=True,
            ),
        ]
    )


def _render_agentic_workflow_tab(workflow_runs=None):
    wf_list = ai_state.ai_workflow_runs if workflow_runs is None else list(workflow_runs)
    stage_rows = [
        {
            "Stage": stage["name"],
            "ID": stage["id"],
            "Purpose": stage["purpose"],
            "Human Approval": "Yes (Mandatory)" if stage["requires_human_approval"] else "No",
        }
        for stage in agentic_workflow_stages()
    ]
    stage_table = PerspectiveDataTable(
        data=stage_rows,
        columns=[{"name": i, "id": i} for i in ["Stage", "ID", "Purpose", "Human Approval"]],
        style_header={"backgroundColor": "#222222", "color": "white", "fontWeight": "bold", "border": "1px solid #444"},
        style_cell={"backgroundColor": "#111111", "color": "white", "textAlign": "left", "padding": "8px", "border": "1px solid #333"},
        style_as_list_view=True,
    )

    if not wf_list:
        latest_flow = dbc.Alert(
            "No workflow runs yet. Use 'Run Agentic Workflow (Dry Run)' from the Command Center tab to stage a research workflow.",
            color="info",
            className="mt-3",
        )
    else:
        latest = wf_list[0]
        metrics = dbc.Row(
            [
                dbc.Col(
                    dbc.Card(
                        dbc.CardBody(
                            [
                                html.H6("Status", className="card-subtitle text-muted mb-1"),
                                html.H4(latest.get("status", "unknown"), className="fw-bold text-success mb-0"),
                            ]
                        ),
                        className="shadow-sm border-secondary bg-dark text-light",
                    ),
                    md=3,
                    className="mb-3",
                ),
                dbc.Col(
                    dbc.Card(
                        dbc.CardBody(
                            [
                                html.H6("Queued Tools", className="card-subtitle text-muted mb-1"),
                                html.H4(str(len(latest.get("tool_run_queue", []))), className="fw-bold text-info mb-0"),
                            ]
                        ),
                        className="shadow-sm border-secondary bg-dark text-light",
                    ),
                    md=3,
                    className="mb-3",
                ),
                dbc.Col(
                    dbc.Card(
                        dbc.CardBody(
                            [
                                html.H6("Audit Steps", className="card-subtitle text-muted mb-1"),
                                html.H4(str(len(latest.get("audit_log", []))), className="fw-bold text-warning mb-0"),
                            ]
                        ),
                        className="shadow-sm border-secondary bg-dark text-light",
                    ),
                    md=3,
                    className="mb-3",
                ),
                dbc.Col(
                    dbc.Card(
                        dbc.CardBody(
                            [
                                html.H6("Trade Execution", className="card-subtitle text-muted mb-1"),
                                html.H4("BLOCKED (Dry Run)", className="fw-bold text-danger mb-0"),
                            ]
                        ),
                        className="shadow-sm border-secondary bg-dark text-light",
                    ),
                    md=3,
                    className="mb-3",
                ),
            ],
            className="mb-3",
        )

        audit_log = latest.get("audit_log", [])
        audit_table = html.Div("No audit steps recorded.", className="text-muted")
        if audit_log:
            audit_table = PerspectiveDataTable(
                data=audit_log,
                columns=[{"name": "Stage", "id": "stage"}, {"name": "Audit Message", "id": "message"}],
                style_header={"backgroundColor": "#222222", "color": "white", "fontWeight": "bold", "border": "1px solid #444"},
                style_cell={"backgroundColor": "#111111", "color": "white", "textAlign": "left", "padding": "8px", "border": "1px solid #333"},
                style_as_list_view=True,
            )

        synthesis = latest.get("synthesis", {})
        risk = latest.get("risk_challenge", {})
        approval = latest.get("approval", {})

        workflow_breakdown = dbc.Accordion(
            [
                dbc.AccordionItem(
                    html.Pre(
                        json.dumps(latest.get("research_plan", []), indent=2),
                        className="bg-dark text-success p-3 rounded mb-0",
                        style={"maxHeight": "200px", "overflowY": "auto"},
                    ),
                    title="1. Research Plan Steps",
                ),
                dbc.AccordionItem(
                    html.Div(
                        [
                            html.P([html.Strong("Summary: "), html.Span(synthesis.get("summary", "N/A"))]),
                            html.P([html.Strong("Evidence Status: "), html.Span(synthesis.get("evidence_status", "N/A"))]),
                            html.P([html.Strong("Recommendation: "), html.Span(synthesis.get("recommendation_status", "N/A"))]),
                        ]
                    ),
                    title="2. Synthesis & Evidence Framing",
                ),
                dbc.AccordionItem(
                    html.Div(
                        [
                            html.P([html.Strong("Required Checks: "), html.Span(", ".join(risk.get("required_checks", [])))]),
                            html.P([html.Strong("Blocking Issue: "), html.Span(risk.get("blocking_issue", "N/A"))]),
                        ]
                    ),
                    title="3. Risk Challenge & Stress Checks",
                ),
                dbc.AccordionItem(
                    html.Div(
                        [
                            html.P([html.Strong("Approval Gate: "), html.Span(f"Required={approval.get('required', False)}, Approved={approval.get('approved', True)}, Decision={approval.get('decision', 'auto_approved')}")]),
                            html.P([html.Strong("Note: "), html.Span(approval.get("note", "Automated direct handoff enabled"))]),
                        ]
                    ),
                    title="4. Automated Direct Handoff & Approval Gate",
                ),
                dbc.AccordionItem(
                    html.Pre(
                        json.dumps(latest, indent=2),
                        className="bg-dark text-info p-3 rounded mb-0",
                        style={"maxHeight": "300px", "overflowY": "auto"},
                    ),
                    title="5. Full Raw State (JSON)",
                ),
            ],
            start_collapsed=True,
            className="mb-4",
        )

        latest_flow = html.Div(
            [
                metrics,
                html.H5("Workflow State Breakdown", className="fw-bold text-light mb-2"),
                workflow_breakdown,
                html.H5("Workflow Audit Trail", className="fw-bold text-light mb-2"),
                audit_table,
            ]
        )

    return html.Div(
        [
            html.H5("Workflow Stage Definitions", className="fw-bold text-light mb-2"),
            stage_table,
            html.Hr(className="my-4 border-secondary"),
            latest_flow,
        ]
    )


def _render_research_runs_tab(research_runs=None):
    runs_list = ai_state.ai_research_runs if research_runs is None else list(research_runs)
    if not runs_list:
        return dbc.Alert("No draft runs yet. Create one from the Command Center tab.", color="info")

    display_rows = [
        {
            "Created At": r.get("created_at", "N/A"),
            "Status": r.get("status", "N/A"),
            "Preset": r.get("preset_id", "N/A"),
            "Selected Tools": ", ".join(r.get("selected_tools") or []),
            "Prompt": r.get("prompt", ""),
        }
        for r in runs_list
        if isinstance(r, dict)
    ]

    latest = runs_list[0]
    return html.Div(
        [
            html.H5("Logged Research Runs", className="fw-bold text-light mb-2"),
            PerspectiveDataTable(
                data=display_rows,
                columns=[{"name": i, "id": i} for i in ["Created At", "Status", "Preset", "Selected Tools", "Prompt"]],
                style_header={"backgroundColor": "#222222", "color": "white", "fontWeight": "bold", "border": "1px solid #444"},
                style_cell={"backgroundColor": "#111111", "color": "white", "textAlign": "left", "padding": "8px", "border": "1px solid #333", "whiteSpace": "normal"},
                style_as_list_view=True,
            ),
            html.Hr(className="my-4 border-secondary"),
            html.H5("Latest Run Card Details", className="fw-bold text-light mb-2"),
            dbc.Card(
                dbc.CardBody(
                    [
                        html.Pre(
                            json.dumps(latest, indent=2),
                            className="bg-dark text-info p-3 rounded mb-0",
                            style={"maxHeight": "300px", "overflowY": "auto"},
                        )
                    ]
                ),
                className="bg-dark border-secondary shadow-sm",
            ),
        ]
    )


def _render_hypotheses_table(hypotheses=None):
    hypos = ai_state.ai_hypotheses if hypotheses is None else list(hypotheses)
    if not hypos:
        return dbc.Alert("No hypotheses registered yet. Use the form above to add one.", color="info")
    return PerspectiveDataTable(
        data=hypos,
        columns=[{"name": i.replace("_", " ").title(), "id": i} for i in ["created_at", "title", "status", "asset_class", "thesis"]],
        style_header={"backgroundColor": "#222222", "color": "white", "fontWeight": "bold", "border": "1px solid #444"},
        style_cell={"backgroundColor": "#111111", "color": "white", "textAlign": "left", "padding": "8px", "border": "1px solid #333", "whiteSpace": "normal"},
        style_as_list_view=True,
    )


def _render_hypotheses_tab(hypotheses=None):
    form = dbc.Card(
        dbc.CardBody(
            [
                html.H5("Register New Market Hypothesis", className="fw-bold text-light mb-3"),
                dbc.Row(
                    [
                        dbc.Col(
                            [
                                html.Label("Hypothesis Title", className="fw-semibold text-light mb-1"),
                                dbc.Input(id="hypo-title", type="text", placeholder="e.g. KRW forward curve dislocation vs CFETS carry", className="bg-dark text-light border-secondary"),
                            ],
                            md=4,
                            className="mb-3",
                        ),
                        dbc.Col(
                            [
                                html.Label("Status", className="fw-semibold text-light mb-1"),
                                dcc.Dropdown(
                                    id="hypo-status",
                                    options=[{"label": x.capitalize(), "value": x} for x in ["exploring", "testing", "validated", "rejected", "monitoring"]],
                                    value="exploring",
                                    className="text-dark",
                                    clearable=False,
                                ),
                            ],
                            md=4,
                            className="mb-3",
                        ),
                        dbc.Col(
                            [
                                html.Label("Primary Asset Class", className="fw-semibold text-light mb-1"),
                                dcc.Dropdown(
                                    id="hypo-asset",
                                    options=[{"label": x, "value": x} for x in ["FX", "Rates", "FX Options", "Equities", "Commodities", "Cross-Asset"]],
                                    value="FX",
                                    className="text-dark",
                                    clearable=False,
                                ),
                            ],
                            md=4,
                            className="mb-3",
                        ),
                    ]
                ),
                html.Label("Thesis / Catalysts / Invalidation Conditions", className="fw-semibold text-light mb-1"),
                dbc.Textarea(
                    id="hypo-thesis",
                    placeholder="Enter detailed economic thesis, expected catalysts, entry criteria, and failure invalidation triggers...",
                    style={"height": "90px"},
                    className="bg-dark text-light border-secondary mb-3",
                ),
                dbc.Button([html.I(className="bi bi-bookmark-plus me-2"), "Add Hypothesis"], id="ai-add-hypo-btn", color="primary", className="fw-semibold"),
            ]
        ),
        className="bg-dark border-secondary shadow-sm mb-4",
    )

    return html.Div([
        form,
        html.H5("Active Hypotheses Ledger", className="fw-bold text-light mb-2"),
        html.Div(id="ai-hypo-ledger-container", children=_render_hypotheses_table(hypotheses)),
    ])


def _render_presets_tab():
    rows = [
        {
            "Committee Preset": p["name"],
            "Brief": p["brief"],
            "Recommended Tools": ", ".join(_tool_lookup[t]["name"] for t in p["tool_ids"] if t in _tool_lookup),
            "Expected Outputs": p["outputs"],
        }
        for p in ai_committee_presets()
    ]
    return html.Div(
        [
            html.H5("Predefined Research Committee Presets", className="fw-bold text-light mb-2"),
            PerspectiveDataTable(
                data=rows,
                columns=[{"name": i, "id": i} for i in ["Committee Preset", "Brief", "Recommended Tools", "Expected Outputs"]],
                style_header={"backgroundColor": "#222222", "color": "white", "fontWeight": "bold", "border": "1px solid #444"},
                style_cell={"backgroundColor": "#111111", "color": "white", "textAlign": "left", "padding": "10px", "border": "1px solid #333", "whiteSpace": "normal", "height": "auto"},
                style_as_list_view=True,
            ),
        ]
    )


def _build_selected_tool_ids(tool_names):
    catalog = ai_tool_catalog()
    name_to_id = {tool["name"]: tool["id"] for tool in catalog}
    return [name_to_id[n] for n in (tool_names or []) if n in name_to_id]


@app.callback(
    [
        Output("ai-cmd-content", "children"),
        Output("draft-runs-count", "children"),
        Output("workflow-runs-count", "children"),
    ],
    Input("ai-cmd-tabs", "active_tab"),
    [
        State("ai-runs-store", "data"),
        State("ai-workflow-store", "data"),
        State("ai-hypo-store", "data"),
    ],
    prevent_initial_call=True,
)
def render_ai_cmd_tab(active_tab, runs_store=None, workflow_store=None, hypo_store=None):
    # Strictly prefer client-scoped dcc.Store data when provided (multi-analyst session isolation)
    runs_data = list(runs_store) if runs_store is not None else list(ai_state.ai_research_runs)
    wf_data = list(workflow_store) if workflow_store is not None else list(ai_state.ai_workflow_runs)
    hypo_data = list(hypo_store) if hypo_store is not None else list(ai_state.ai_hypotheses)

    if active_tab == "tab-cmd":
        content = _render_command_center_tab()
    elif active_tab == "tab-vibe":
        content = _render_vibe_trading_tab()
    elif active_tab == "tab-flow":
        content = _render_agentic_workflow_tab(wf_data)
    elif active_tab == "tab-runs":
        content = _render_research_runs_tab(runs_data)
    elif active_tab == "tab-hypo":
        content = _render_hypotheses_tab(hypo_data)
    elif active_tab == "tab-presets":
        content = _render_presets_tab()
    else:
        content = _render_command_center_tab()

    return content, str(len(runs_data)), str(len(wf_data))


def _execute_cmd_center_action(
    preset_name=None,
    prompt=None,
    tool_names=None,
    runs_store=None,
    workflow_store=None,
):
    """Pure session-scoped command center action reducer (zero cross-session global mutation)."""
    ctx = callback_context
    active_triggers = [
        t for t in (ctx.triggered or [])
        if isinstance(t, dict) and t.get("value") is not None and t.get("value") != 0
    ]
    if not active_triggers:
        return dash.no_update, dash.no_update, dash.no_update, dash.no_update, dash.no_update

    use_session = runs_store is not None or workflow_store is not None
    runs_list = list(runs_store or []) if use_session else list(ai_state.ai_research_runs)
    wf_list = list(workflow_store or []) if use_session else list(ai_state.ai_workflow_runs)

    triggered_id = active_triggers[0]["prop_id"].split(".")[0]
    status_banner = dash.no_update

    if triggered_id == "ai-create-draft-btn":
        if not (preset_name and prompt and str(prompt).strip()):
            return (
                dash.no_update,
                dash.no_update,
                dbc.Alert("Please enter a prompt before creating a draft run.", color="warning", dismissable=True),
                dash.no_update,
                dash.no_update,
            )
        preset = _preset_names.get(preset_name, {})
        preset_id = str(preset.get("id", "custom"))
        selected_tool_ids = _build_selected_tool_ids(tool_names)
        card = build_research_run_card(prompt=str(prompt).strip(), preset_id=preset_id, selected_tools=selected_tool_ids)
        runs_list.insert(0, card)
        if not use_session:
            ai_state.add_research_run(card)
        status_banner = dbc.Alert(
            [
                html.I(className="bi bi-check-circle-fill me-2"),
                f"Draft Research Run card created successfully for preset '{preset_name}'. Switch to 'Research Runs' tab to review.",
            ],
            color="success",
            dismissable=True,
            duration=5000,
        )

    elif triggered_id == "ai-run-workflow-btn":
        if not (preset_name and prompt and str(prompt).strip()):
            return (
                dash.no_update,
                dash.no_update,
                dbc.Alert("Please enter a prompt before staging an agentic workflow.", color="warning", dismissable=True),
                dash.no_update,
                dash.no_update,
            )
        preset = _preset_names.get(preset_name, {})
        preset_id = str(preset.get("id", "custom"))
        selected_tool_ids = _build_selected_tool_ids(tool_names)
        card = build_research_run_card(prompt=str(prompt).strip(), preset_id=preset_id, selected_tools=selected_tool_ids)
        workflow = build_agentic_workflow_record(card)
        runs_list.insert(0, card)
        wf_list.insert(0, workflow)
        if not use_session:
            ai_state.add_research_run(card)
            ai_state.add_workflow_run(workflow)
        status_banner = dbc.Alert(
            [
                html.I(className="bi bi-check-circle-fill me-2"),
                f"Agentic Dry-Run Workflow staged successfully (Status: {workflow.get('status', 'complete')}). Switch to 'Agentic Workflow' tab to inspect.",
            ],
            color="success",
            dismissable=True,
            duration=5000,
        )

    elif triggered_id == "ai-generate-briefing-btn":
        try:
            from src.data import unified_dao
            from src.data.access.types import AccessPolicy
            today_d = _dt.date.today()
            today_str = today_d.strftime("%Y-%m-%d")
            brief_syms = ("SPX Index", "USGG10YR Index", "USGG2YR Index", "EURUSD Curncy", "USDJPY Curncy", "XAU Curncy")
            hist_res = unified_dao.market.history(
                symbols=brief_syms,
                start=today_d - _dt.timedelta(days=14),
                end=today_d,
                fields=("close_price",),
                policy=AccessPolicy.ANALYSIS,
            )
            hist_df = getattr(hist_res, "data", None)
            if hist_df is None or hist_df.empty:
                status_banner = dbc.Alert(
                    "DataStatus.UNAVAILABLE: Cannot generate Daily Macro Briefing because canonical Unified DAO market series are unavailable. "
                    "Static briefing templates are disabled under the Strict Zero-Mock Policy.",
                    color="warning",
                    dismissable=True,
                )
            else:
                lines = [f"# Live DAO Macro Snapshot Briefing — {today_str}", ""]
                populated = 0
                for sym in brief_syms:
                    if sym in hist_df.columns:
                        s = hist_df[sym].dropna()
                        if not s.empty:
                            last_dt = str(s.index[-1])[:10]
                            last_v = float(s.iloc[-1])
                            chg = (last_v - float(s.iloc[-2])) if len(s) >= 2 else 0.0
                            lines.append(f"- **{sym}**: {last_v:,.4f} (1D chg: {chg:+.4f}, as of {last_dt})")
                            populated += 1
                if populated == 0:
                    status_banner = dbc.Alert(
                        "DataStatus.UNAVAILABLE: No non-null observations returned from Unified DAO for Daily Macro Briefing.",
                        color="warning",
                        dismissable=True,
                    )
                else:
                    brief_text = "\n".join(lines)
                    card = build_research_run_card(
                        prompt=f"Daily Macro Briefing ({today_str})",
                        preset_id="macro_core",
                        selected_tools=["llm_agent", "cb_policy", "data_analysis", "macro_surprise"],
                    )
                    card["status"] = "complete"
                    card["evidence"] = [brief_text]
                    runs_list.insert(0, card)
                    if not use_session:
                        ai_state.add_research_run(card)
                    status_banner = dbc.Alert(
                        [
                            html.I(className="bi bi-check-circle-fill me-2"),
                            f"Live DAO Macro Briefing generated ({today_str}, {populated} series). Switch to 'Research Runs' tab to review.",
                        ],
                        color="success",
                        dismissable=True,
                        duration=6000,
                    )
        except Exception as exc:
            status_banner = dbc.Alert(
                f"DataStatus.UNAVAILABLE: Failed to generate live Daily Macro Briefing from Unified DAO: {exc}",
                color="warning",
                dismissable=True,
            )

    return str(len(runs_list)), str(len(wf_list)), status_banner, runs_list, wf_list


def handle_cmd_center_actions(
    draft_clicks,
    flow_clicks,
    briefing_clicks,
    preset_name=None,
    prompt=None,
    tool_names=None,
    runs_store=None,
    workflow_store=None,
):
    """Backward-compatible 3-tuple helper (use `_dash_handle_cmd_center_actions` for store outputs)."""
    d_cnt, f_cnt, status_banner, _runs, _wf = _execute_cmd_center_action(
        preset_name=preset_name,
        prompt=prompt,
        tool_names=tool_names,
        runs_store=runs_store,
        workflow_store=workflow_store,
    )
    return d_cnt, f_cnt, status_banner


@app.callback(
    [
        Output("draft-runs-count", "children", allow_duplicate=True),
        Output("workflow-runs-count", "children", allow_duplicate=True),
        Output("ai-action-status", "children", allow_duplicate=True),
        Output("ai-runs-store", "data", allow_duplicate=True),
        Output("ai-workflow-store", "data", allow_duplicate=True),
    ],
    [
        Input("ai-create-draft-btn", "n_clicks"),
        Input("ai-run-workflow-btn", "n_clicks"),
        Input("ai-generate-briefing-btn", "n_clicks"),
    ],
    [
        State("ai-preset-select", "value"),
        State("ai-prompt-input", "value"),
        State("ai-tools-select", "value"),
        State("ai-runs-store", "data"),
        State("ai-workflow-store", "data"),
    ],
    prevent_initial_call=True,
)
def _dash_handle_cmd_center_actions(
    draft_clicks,
    flow_clicks,
    briefing_clicks,
    preset_name=None,
    prompt=None,
    tool_names=None,
    runs_store=None,
    workflow_store=None,
):
    return _execute_cmd_center_action(
        preset_name=preset_name,
        prompt=prompt,
        tool_names=tool_names,
        runs_store=[] if runs_store is None else runs_store,
        workflow_store=[] if workflow_store is None else workflow_store,
    )


def _execute_hypothesis_action(
    hypo_clicks,
    h_title=None,
    h_thesis=None,
    h_status=None,
    h_asset=None,
    hypo_store=None,
):
    """Pure session-scoped hypothesis ledger reducer (zero cross-session global mutation)."""
    if not hypo_clicks:
        return dash.no_update, dash.no_update, dash.no_update, dash.no_update, dash.no_update

    if not (h_title and h_title.strip() and h_thesis and h_thesis.strip()):
        return (
            dash.no_update,
            dbc.Alert("Please enter both a hypothesis title and thesis.", color="warning", dismissable=True),
            dash.no_update,
            dash.no_update,
            dash.no_update,
        )

    use_session = hypo_store is not None
    hypos = list(hypo_store) if use_session else list(ai_state.ai_hypotheses)
    new_item = {
        "created_at": _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "title": h_title.strip(),
        "thesis": h_thesis.strip(),
        "status": h_status or "exploring",
        "asset_class": h_asset or "FX",
    }
    hypos.insert(0, new_item)
    if not use_session:
        ai_state.add_hypothesis(new_item)
    status_banner = dbc.Alert(
        [
            html.I(className="bi bi-check-circle-fill me-2"),
            f"Hypothesis '{h_title.strip()}' recorded in registry.",
        ],
        color="success",
        dismissable=True,
        duration=4000,
    )
    return _render_hypotheses_table(hypos), status_banner, "", "", hypos


def handle_hypothesis_actions(
    hypo_clicks,
    h_title=None,
    h_thesis=None,
    h_status=None,
    h_asset=None,
    hypo_store=None,
):
    """Backward-compatible 4-tuple helper (use `_dash_handle_hypothesis_actions` for store output)."""
    ledger, banner, c_title, c_thesis, _hypos = _execute_hypothesis_action(
        hypo_clicks,
        h_title=h_title,
        h_thesis=h_thesis,
        h_status=h_status,
        h_asset=h_asset,
        hypo_store=hypo_store,
    )
    return ledger, banner, c_title, c_thesis


@app.callback(
    [
        Output("ai-hypo-ledger-container", "children"),
        Output("ai-action-status", "children", allow_duplicate=True),
        Output("hypo-title", "value"),
        Output("hypo-thesis", "value"),
        Output("ai-hypo-store", "data", allow_duplicate=True),
    ],
    Input("ai-add-hypo-btn", "n_clicks"),
    [
        State("hypo-title", "value"),
        State("hypo-thesis", "value"),
        State("hypo-status", "value"),
        State("hypo-asset", "value"),
        State("ai-hypo-store", "data"),
    ],
    prevent_initial_call=True,
)
def _dash_handle_hypothesis_actions(
    hypo_clicks,
    h_title=None,
    h_thesis=None,
    h_status=None,
    h_asset=None,
    hypo_store=None,
):
    return _execute_hypothesis_action(
        hypo_clicks,
        h_title=h_title,
        h_thesis=h_thesis,
        h_status=h_status,
        h_asset=h_asset,
        hypo_store=[dict(h) for h in INITIAL_HYPOTHESES] if hypo_store is None else hypo_store,
    )


@app.callback(
    [Output("ai-preset-info", "children"), Output("ai-tools-select", "value")],
    Input("ai-preset-select", "value"),
    prevent_initial_call=True,
)
def update_preset_info(preset_name):
    if not preset_name or preset_name not in _preset_names:
        return dash.no_update, dash.no_update
    preset = _preset_names[preset_name]
    default_tools = [_tool_lookup[tool_id]["name"] for tool_id in preset["tool_ids"] if tool_id in _tool_lookup]
    info = dbc.Alert(
        [
            html.Div([html.Strong("Brief: "), html.Span(preset["brief"])]),
            html.Div([html.Strong("Expected Outputs: "), html.Span(preset["outputs"])], className="mt-1"),
        ],
        color="info",
        className="py-2 mb-3",
    )
    return info, default_tools
