# -*- coding: utf-8 -*-
"""
llm_profiles_tab.py — Interactive LLM Model Profiles Manager Tab

Full visual CRUD manager, latency tester, endpoint model discovery, and direct
configuration dashboard for all LLM providers and custom model profiles.
"""

import json
import logging
from typing import Any, Dict, List, Optional

import dash
from dash import html, dcc, callback_context, ALL
from dash.dependencies import Input, Output, State
import dash_bootstrap_components as dbc

from src.dash_app.app import app
from src.dash_app.components.ag_grid import create_ag_grid
from src.core.llm_profiles import (
    load_profiles,
    save_profiles,
    get_profile,
    get_active_profile,
    set_active_profile,
    get_backup_profile,
    set_backup_profile,
    get_env_keys_status,
    ping_profile_connectivity,
    discover_models_for_profile,
    is_profile_operational,
    sort_profiles_by_catalog_order,
    DEFAULT_PRESET_PROFILES,
    SILICONFLOW_BASE_URL,
    SILICONFLOW_DEFAULT_MODELS,
)
from src.core.llm_providers import PROVIDER_MODELS

logger = logging.getLogger(__name__)

_REDACTED_API_KEY = "[REDACTED]"


def _redact_profile_for_ui(profile: Dict[str, Any]) -> Dict[str, Any]:
    """Return a shallow copy of profile with any non-empty api_key masked for browser DOM safety."""
    sanitized = dict(profile)
    if sanitized.get("api_key"):
        sanitized["api_key"] = _REDACTED_API_KEY
    return sanitized


def _redact_profiles_for_ui(profiles: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [_redact_profile_for_ui(p) for p in profiles if isinstance(p, dict)]


def _restore_redacted_api_key(
    profile_name: str, submitted_key: Optional[str], existing_profiles: List[Dict[str, Any]]
) -> str:
    """If the UI submitted '[REDACTED]', restore the stored secret for that profile name server-side."""
    key_str = (submitted_key or "").strip()
    if key_str == _REDACTED_API_KEY:
        existing = next((p for p in existing_profiles if p.get("name") == profile_name), None)
        return str(existing.get("api_key", "") or "") if existing else ""
    return key_str


def _extract_triggered_dict(ctx) -> dict:
    """Safely extract dict from pattern-matching callback triggered property."""
    if not ctx or not ctx.triggered:
        return {}
    triggered_id = getattr(ctx, "triggered_id", None)
    if isinstance(triggered_id, dict) and not hasattr(triggered_id, "_mock_return_value"):
        return triggered_id
    
    # Priority: find active trigger with non-None/truthy value
    active_triggers = []
    for t in ctx.triggered:
        if isinstance(t, dict):
            val = t.get("value")
            if "value" not in t or (val is not None and val != 0 and not hasattr(val, "_mock_return_value")):
                active_triggers.append(t)
    
    if not active_triggers:
        return {}
    target_trigger = active_triggers[0]
    prop_id = target_trigger.get("prop_id", "")
    
    if ".n_clicks" in prop_id:
        raw_json = prop_id.rsplit(".n_clicks", 1)[0]
    elif "." in prop_id:
        raw_json = prop_id.rsplit(".", 1)[0]
    else:
        raw_json = prop_id
    try:
        return json.loads(raw_json)
    except Exception:
        return {}


def _create_kpi_card(title: str, value: str, subtitle: str, color: str = "primary") -> dbc.Card:
    return dbc.Card(
        dbc.CardBody([
            html.Div(title, className="small text-muted text-uppercase font-weight-bold"),
            html.H3(value, className=f"text-{color} font-weight-bold mb-1"),
            html.Div(subtitle, className="small text-muted"),
        ]),
        style={"backgroundColor": "#1e1e1e", "borderRadius": "8px"},
        className="shadow-sm border-0",
    )


def _render_profile_card(p: Dict[str, Any]) -> dbc.Card:
    name = p.get("name", "Unnamed Profile")
    provider = p.get("provider", "siliconflow")
    model = p.get("model", "N/A")
    desc = p.get("description", "")
    temp = p.get("temperature", 0.3)
    max_tokens = p.get("max_tokens", 2048)
    base_url = p.get("base_url", "")
    has_custom_key = bool(p.get("api_key"))
    is_default = bool(p.get("is_default", False))
    is_backup = bool(p.get("is_backup", False))
    is_operational = is_profile_operational(p)
    fallbacks = p.get("fallbacks", [])
    tags = p.get("tags", [])

    provider_colors = {
        "siliconflow": "#6366f1",
    }
    badge_color = provider_colors.get(provider.lower(), "#6366f1")

    tag_badges = [
        dbc.Badge(tag, color="dark", className="me-1 text-info border border-secondary", style={"fontSize": "0.75rem"})
        for tag in tags
    ]

    fallback_badges = [
        dbc.Badge(fb, color="dark", className="me-1 text-warning border border-secondary", style={"fontSize": "0.75rem"})
        for fb in fallbacks
    ]

    return dbc.Card(
        dbc.CardBody([
            dbc.Row([
                dbc.Col([
                    html.Div([
                        html.H5(name, className="fw-bold d-inline me-2", style={"color": "#f8fafc"}),
                        dbc.Badge(provider.upper(), style={"backgroundColor": badge_color, "color": "white"}, className="me-2"),
                        dbc.Badge("⭐ ACTIVE", color="success", className="me-2") if is_default else (
                            dbc.Badge("🛡️ BACKUP", color="info", className="me-2") if is_backup else (
                                dbc.Badge("🟢 READY", color="primary", className="me-2") if is_operational else
                                dbc.Badge("⚪ UNCONFIGURED", color="secondary", className="me-2")
                            )
                        ),
                    ], className="mb-2"),
                    html.P(desc, className="text-muted small mb-3") if desc else html.Span(),
                ], md=7),
                dbc.Col([
                    html.Div([
                        dbc.Button(
                            "✏️ Edit",
                            id={"type": "btn-edit-profile", "index": name},
                            color="primary",
                            size="sm",
                            className="me-1",
                        ),
                        dbc.Button(
                            "⭐ Set Active",
                            id={"type": "btn-activate-profile", "index": name},
                            color="success",
                            outline=True,
                            size="sm",
                            className="me-1",
                            disabled=is_default,
                        ),
                        dbc.Button(
                            "🛡️ Set Backup",
                            id={"type": "btn-set-backup-profile", "index": name},
                            color="info",
                            outline=True,
                            size="sm",
                            className="me-1",
                            disabled=is_backup or is_default,
                        ),
                        dbc.Button(
                            "🧪 Ping",
                            id={"type": "btn-ping-profile", "index": name},
                            color="secondary",
                            outline=True,
                            size="sm",
                            className="me-1",
                        ),
                        dbc.Button(
                            "🗑️ Delete",
                            id={"type": "btn-delete-profile", "index": name},
                            color="danger",
                            outline=True,
                            size="sm",
                            disabled=is_default or is_backup,
                        ),
                    ], className="d-flex justify-content-md-end flex-wrap gap-1 mb-2"),
                ], md=5),
            ]),
            dbc.Row([
                dbc.Col([
                    html.Div([
                        html.Span("Model: ", className="text-muted small fw-bold me-1"),
                        html.Code(model, className="text-info fw-bold me-3", style={"fontSize": "0.9rem"}),
                        html.Span("Temp: ", className="text-muted small fw-bold me-1"),
                        dbc.Badge(f"{temp}", color="dark", className="me-3 text-light border border-secondary"),
                        html.Span("Max Tokens: ", className="text-muted small fw-bold me-1"),
                        dbc.Badge(f"{max_tokens}", color="dark", className="text-light border border-secondary"),
                    ], className="d-flex align-items-center flex-wrap mb-2"),
                ], md=7),
                dbc.Col([
                    html.Div([
                        html.Span("API Key: ", className="text-muted small fw-bold me-1"),
                        dbc.Badge("Custom Key", color="success", className="small me-2") if has_custom_key else dbc.Badge("Reads .env", color="secondary", className="small me-2"),
                        html.Span("Endpoint: ", className="text-muted small fw-bold me-1"),
                        html.Code(base_url if base_url else "(Standard Gateway)", className="text-muted small"),
                    ], className="d-flex align-items-center justify-content-md-end flex-wrap mb-2"),
                ], md=5),
            ]),
            dbc.Row([
                dbc.Col([
                    html.Div([
                        html.Span("Fallbacks: ", className="text-muted small fw-bold me-2"),
                        html.Div(fallback_badges, className="d-inline-flex flex-wrap") if fallback_badges else html.Span("None configured", className="text-muted small"),
                    ], className="d-flex align-items-center flex-wrap mb-1"),
                ], md=6),
                dbc.Col([
                    html.Div([
                        html.Span("Tags: ", className="text-muted small fw-bold me-2"),
                        html.Div(tag_badges, className="d-inline-flex flex-wrap") if tag_badges else html.Span("No tags", className="text-muted small"),
                    ], className="d-flex align-items-center justify-content-md-end flex-wrap mb-1"),
                ], md=6),
            ]),
        ]),
        className="shadow-sm border-0 mb-3",
        style={
            "backgroundColor": "#1e1e1e",
            "borderLeft": f"4px solid {badge_color}",
            "borderRadius": "8px",
        },
    )


def layout():
    profiles = load_profiles()
    active_profile = get_active_profile()
    backup_profile = get_backup_profile()
    env_keys = get_env_keys_status()
    configured_keys_count = sum(1 for k in env_keys if k["status"] == "Configured")

    backup_name = backup_profile.get("name", "None Assigned") if backup_profile else "None Assigned"
    backup_sub = f"Model: {backup_profile.get('model', 'None')}" if backup_profile else "Click 'Set Backup' on any card"

    kpi_cards = html.Div(
        id="llm-kpi-container",
        children=dbc.Row([
            dbc.Col(_create_kpi_card("Active Engine", active_profile.get("name", "None"), f"Model: {active_profile.get('model', 'N/A')}", "success"), md=4),
            dbc.Col(_create_kpi_card("Backup Failover", backup_name, backup_sub, "info"), md=4),
            dbc.Col(_create_kpi_card("Total Profiles", str(len(profiles)), "Registered in system", "primary"), md=2),
            dbc.Col(_create_kpi_card("API Key Status", f"{configured_keys_count} / {len(env_keys)}", "Active in Environment", "warning"), md=2),
        ], className="mb-4"),
    )

    providers_list = ["siliconflow"]
    provider_options = [{"label": "SILICONFLOW (China)", "value": "siliconflow"}]
    preset_template_options = [{"label": p["name"], "value": p["name"]} for p in DEFAULT_PRESET_PROFILES]

    # Tab 1: Catalog
    catalog_content = html.Div([
        html.Div(id="llm-catalog-feedback", className="mb-3"),
        dbc.Row([
            dbc.Col([
                dbc.Input(
                    id="llm-profile-search",
                    placeholder="🔍 Search profiles by name, model, provider, or tag...",
                    type="text",
                    className="mb-3",
                ),
            ], md=6),
            dbc.Col([
                dbc.Select(
                    id="llm-profile-filter-provider",
                    options=[{"label": "All Providers", "value": "all"}] + provider_options,
                    value="all",
                    className="mb-3",
                    style={"minWidth": "160px"},
                ),
            ], md=3),
            dbc.Col([
                dbc.Button("➕ Create New Profile", id="btn-goto-create-profile", color="primary", className="w-100 mb-3"),
            ], md=3),
        ]),
        html.Div(id="llm-profiles-catalog-container", children=html.Div([_render_profile_card(p) for p in sort_profiles_by_catalog_order(profiles)], className="mt-3")),
    ])

    # Tab 2: Create / Edit Form
    editor_content = html.Div([
        dbc.Card(
            dbc.CardBody([
                html.H5("Configure LLM Profile", className="fw-bold mb-3", style={"color": "#f8fafc"}),
                dbc.Row([
                    dbc.Col([
                        html.Label("⚡ Quick Fill from Preset Template", className="small text-muted"),
                        dcc.Dropdown(
                            id="llm-preset-select",
                            options=preset_template_options,
                            placeholder="Select a preset template to auto-populate...",
                            className="text-dark mb-3",
                        ),
                    ], md=12),
                ]),
                html.Hr(style={"borderColor": "#333"}),
                dbc.Row([
                    dbc.Col([
                        html.Label("Profile Name *", className="small text-muted font-weight-bold"),
                        dbc.Input(id="form-profile-name", placeholder="e.g. SiliconFlow China (DeepSeek-V4.1-Flash)", type="text", className="mb-3"),
                    ], md=6),
                    dbc.Col([
                        html.Label("Provider *", className="small text-muted font-weight-bold"),
                        dbc.Select(
                            id="form-profile-provider",
                            options=provider_options,
                            value="siliconflow",
                            className="mb-3",
                        ),
                    ], md=3),
                    dbc.Col([
                        html.Label("Model Identifier", className="small text-muted font-weight-bold"),
                        dbc.Select(
                            id="form-profile-model",
                            options=[{"label": m, "value": m} for m in SILICONFLOW_DEFAULT_MODELS],
                            value=SILICONFLOW_DEFAULT_MODELS[0],
                            className="mb-3",
                        ),
                    ], md=3),
                ]),
                dbc.Row([
                    dbc.Col([
                        html.Label("Base URL (China SiliconFlow Endpoint)", className="small text-muted"),
                        dbc.Input(id="form-profile-base-url", placeholder=SILICONFLOW_BASE_URL, type="text", className="mb-3"),
                    ], md=6),
                    dbc.Col([
                        html.Label("API Key Override (Optional - overrides .env)", className="small text-muted"),
                        dbc.Input(id="form-profile-api-key", placeholder="sk-... (leave blank to use environment variable)", type="password", className="mb-3"),
                    ], md=6),
                ]),
                dbc.Row([
                    dbc.Col([
                        html.Label("Temperature (0.0 to 1.5)", className="small text-muted"),
                        dcc.Slider(id="form-profile-temp", min=0.0, max=1.5, step=0.05, value=0.3, marks={0.0: "0.0", 0.7: "0.7", 1.5: "1.5"}),
                    ], md=4),
                    dbc.Col([
                        html.Label("Max Tokens", className="small text-muted"),
                        dbc.Input(id="form-profile-max-tokens", type="number", min=128, max=32768, step=128, value=2048, className="mb-3"),
                    ], md=4),
                    dbc.Col([
                        html.Label("Fallback Models (Locked)", className="small text-muted"),
                        dbc.Input(
                            id="form-profile-fallbacks",
                            placeholder="Locked: DeepSeek-V4.1-Flash only (no fallback models)",
                            value="",
                            disabled=True,
                            type="text",
                            className="mb-3",
                        ),
                    ], md=4),
                ], className="mb-3"),
                dbc.Row([
                    dbc.Col([
                        html.Label("Description & Purpose", className="small text-muted"),
                        dbc.Input(id="form-profile-desc", placeholder="e.g. High-accuracy model for quant research and scenario analysis.", type="text", className="mb-3"),
                    ], md=8),
                    dbc.Col([
                        html.Label("Tags (Comma separated)", className="small text-muted"),
                        dbc.Input(id="form-profile-tags", placeholder="e.g. Production, Tool-Calling, Fast", type="text", className="mb-3"),
                    ], md=4),
                ]),
                dbc.Row([
                    dbc.Col([
                        dbc.Checkbox(
                            id="form-profile-is-default",
                            label="Set as Global Default / Active Engine",
                            value=False,
                            className="text-light mb-3",
                        ),
                    ], md=12),
                ]),
                html.Hr(style={"borderColor": "#333"}),
                dbc.Row([
                    dbc.Col([
                        dbc.Button("💾 Save Profile", id="btn-save-profile", color="primary", className="me-2 px-4"),
                        dbc.Button("🧪 Test Connection (Ping)", id="btn-form-ping", color="info", outline=True, className="me-2"),
                        dbc.Button("🔍 Discover Models from Endpoint", id="btn-form-discover", color="secondary", outline=True, className="me-2"),
                        dbc.Button("➕ Clear Form", id="btn-clear-form", color="dark", outline=True),
                    ], md=12),
                ]),
                dcc.Loading(html.Div(id="llm-form-feedback", className="mt-3")),
            ]),
            style={"backgroundColor": "#1e1e1e", "borderRadius": "8px"},
            className="shadow-sm border-0 mb-4",
        ),
    ])

    # Tab 3: Diagnostics Arena
    env_table_data = [
        {"Provider": k["provider_name"], "Env Variable": k["env_variable"], "Status": k["status"], "Key Preview": k["preview"], "Documentation": k["doc_link"]}
        for k in env_keys
    ]

    diagnostics_content = html.Div([
        dbc.Card(
            dbc.CardBody([
                html.H5("Environment API Key Status", className="fw-bold mb-2", style={"color": "#f8fafc"}),
                html.P("These environment variables are read automatically when a profile does not provide a custom API key.", className="small mb-3", style={"color": "#cbd5e1"}),
                create_ag_grid(
                    env_table_data,
                    id="llm-env-keys-table",
                    title="Environment API Key Status",
                    auto_height=True,
                    pagination=False,
                    floating_filter=False,
                    status_cols=("Status",),
                    csv_filename="llm_env_keys.csv",
                    column_defs=[
                        {"field": "Provider", "headerName": "PROVIDER", "pinned": "left", "minWidth": 130},
                        {"field": "Env Variable", "headerName": "ENV VARIABLE", "minWidth": 180},
                        {"field": "Status", "headerName": "STATUS", "cellRenderer": "StitchStatusPill", "minWidth": 130},
                        {"field": "Key Preview", "headerName": "KEY PREVIEW", "minWidth": 140},
                        {"field": "Documentation", "headerName": "DOCUMENTATION", "minWidth": 190, "flex": 1.3, "tooltipField": "Documentation"},
                    ],
                ),
            ]),
            style={"backgroundColor": "#1e1e1e", "borderRadius": "8px"},
            className="shadow-sm border-0 mb-4",
        ),
        dbc.Card(
            dbc.CardBody([
                html.Div([
                    html.H5("Batch Health & Latency Probe", className="fw-bold mb-1", style={"color": "#f8fafc"}),
                    html.P("Send a test ping across all configured profiles to evaluate connectivity, tool calling, and latency.", className="small mb-3", style={"color": "#cbd5e1"}),
                    dbc.Button("🚀 Run Full Profile Health Check", id="btn-run-all-probes", color="primary", className="mb-3"),
                ]),
                dcc.Loading(html.Div(id="llm-batch-probe-results")),
            ]),
            style={"backgroundColor": "#1e1e1e", "borderRadius": "8px"},
            className="shadow-sm border-0 mb-4",
        ),
    ])

    # Tab 4: Raw JSON Config
    raw_json_content = html.Div([
        dbc.Card(
            dbc.CardBody([
                html.H5("Direct JSON Profile Configuration", className="fw-bold mb-2", style={"color": "#f8fafc"}),
                html.P("View or update the underlying config/llm_profiles.json directly.", className="small mb-3", style={"color": "#cbd5e1"}),
                dbc.Textarea(
                    id="llm-raw-json-area",
                    value=json.dumps(_redact_profiles_for_ui(profiles), indent=2, ensure_ascii=False),
                    style={"height": "400px", "fontFamily": "monospace", "backgroundColor": "#111", "color": "#00d2ff"},
                    className="mb-3",
                ),
                html.Div([
                    dbc.Button("💾 Apply Raw JSON Changes", id="btn-save-raw-json", color="primary", className="me-2"),
                    dbc.Button("🔄 Reload from Disk", id="btn-reload-raw-json", color="secondary", outline=True, className="me-2"),
                    dbc.Button("⚠️ Reset to Factory Presets", id="btn-reset-factory-profiles", color="danger", outline=True),
                ]),
                html.Div(id="llm-raw-json-feedback", className="mt-3"),
            ]),
            style={"backgroundColor": "#1e1e1e", "borderRadius": "8px"},
            className="shadow-sm border-0 mb-4",
        ),
    ])

    return html.Div([
        html.Div([
            html.H3("⚙️ LLM Profile Manager & Model Gateways", className="fw-bold mb-1", style={"color": "#f8fafc"}),
            html.P("Configure, test, and manage the China SiliconFlow DeepSeek-V4.1-Flash engine profile.", style={"color": "#cbd5e1"}),
        ], className="mb-4"),
        kpi_cards,
        dbc.Tabs([
            dbc.Tab(label="📋 Profile Catalog", tab_id="tab-catalog"),
            dbc.Tab(label="✏️ Create / Edit Profile", tab_id="tab-editor"),
            dbc.Tab(label="🔬 Diagnostics & Health", tab_id="tab-diag"),
            dbc.Tab(label="📄 Raw JSON Config", tab_id="tab-json"),
        ], id="llm-profile-tabs", active_tab="tab-catalog", className="mb-3"),
        html.Div(catalog_content, id="llm-tab-catalog-pane", style={"display": "block"}),
        html.Div(editor_content, id="llm-tab-editor-pane", style={"display": "none"}),
        html.Div(diagnostics_content, id="llm-tab-diag-pane", style={"display": "none"}),
        html.Div(raw_json_content, id="llm-tab-json-pane", style={"display": "none"}),
        dcc.Store(id="llm-profile-store-refresh-trigger", data=0),
    ], className="pb-5")


@app.callback(
    [
        Output("llm-tab-catalog-pane", "style"),
        Output("llm-tab-editor-pane", "style"),
        Output("llm-tab-diag-pane", "style"),
        Output("llm-tab-json-pane", "style"),
    ],
    [Input("llm-profile-tabs", "active_tab")],
)
def switch_llm_profile_tab(active_tab):
    active_tab = active_tab or "tab-catalog"
    return (
        {"display": "block" if active_tab == "tab-catalog" else "none"},
        {"display": "block" if active_tab == "tab-editor" else "none"},
        {"display": "block" if active_tab == "tab-diag" else "none"},
        {"display": "block" if active_tab == "tab-json" else "none"},
    )


# ---------------------------------------------------------------------------
# Callbacks
# ---------------------------------------------------------------------------

@app.callback(
    [
        Output("llm-profiles-catalog-container", "children"),
        Output("llm-kpi-container", "children"),
    ],
    [
        Input("llm-profile-search", "value"),
        Input("llm-profile-filter-provider", "value"),
        Input("llm-profile-store-refresh-trigger", "data"),
    ],
)
def update_catalog_and_kpis(search_text, provider_filter, _trigger):
    profiles = load_profiles()
    active_profile = get_active_profile()
    env_keys = get_env_keys_status()
    configured_keys_count = sum(1 for k in env_keys if k["status"] == "Configured")

    filtered = []
    for p in profiles:
        if provider_filter and provider_filter != "all" and p.get("provider") != provider_filter:
            continue
        if search_text:
            st = search_text.lower()
            name_match = st in p.get("name", "").lower()
            model_match = st in p.get("model", "").lower()
            provider_match = st in p.get("provider", "").lower()
            tag_match = any(st in str(t).lower() for t in p.get("tags", []))
            if not (name_match or model_match or provider_match or tag_match):
                continue
        filtered.append(p)

    filtered = sort_profiles_by_catalog_order(filtered)

    if not filtered:
        catalog_view = dbc.Alert("No profiles match your search criteria.", color="info", className="mt-3")
    else:
        catalog_view = html.Div([_render_profile_card(p) for p in filtered], className="mt-3")

    backup_profile = get_backup_profile()
    backup_name = backup_profile.get("name", "None Assigned") if backup_profile else "None Assigned"
    backup_sub = f"Model: {backup_profile.get('model', 'None')}" if backup_profile else "Click 'Set Backup' on any card"

    kpi_view = dbc.Row([
        dbc.Col(_create_kpi_card("Active Engine", active_profile.get("name", "None"), f"Model: {active_profile.get('model', 'N/A')}", "success"), md=4),
        dbc.Col(_create_kpi_card("Backup Failover", backup_name, backup_sub, "info"), md=4),
        dbc.Col(_create_kpi_card("Total Profiles", str(len(profiles)), "Registered in system", "primary"), md=2),
        dbc.Col(_create_kpi_card("API Key Status", f"{configured_keys_count} / {len(env_keys)}", "Active in Environment", "warning"), md=2),
    ], className="mb-4")

    return catalog_view, kpi_view


@app.callback(
    [
        Output("form-profile-name", "value"),
        Output("form-profile-provider", "value"),
        Output("form-profile-model", "value"),
        Output("form-profile-base-url", "value"),
        Output("form-profile-api-key", "value"),
        Output("form-profile-temp", "value"),
        Output("form-profile-max-tokens", "value"),
        Output("form-profile-fallbacks", "value"),
        Output("form-profile-desc", "value"),
        Output("form-profile-tags", "value"),
        Output("form-profile-is-default", "value"),
        Output("llm-preset-select", "value"),
        Output("llm-profile-tabs", "active_tab"),
    ],
    [
        Input("llm-preset-select", "value"),
        Input("btn-clear-form", "n_clicks"),
        Input("btn-goto-create-profile", "n_clicks"),
        Input({"type": "btn-edit-profile", "index": ALL}, "n_clicks"),
    ],
    prevent_initial_call=True,
)
def populate_form(preset_name, clear_clicks, goto_create_clicks, edit_clicks):
    ctx = callback_context
    if not ctx or not ctx.triggered:
        return (dash.no_update,) * 13

    active_triggers = []
    for t in ctx.triggered:
        if isinstance(t, dict):
            val = t.get("value")
            if "value" not in t or (val is not None and val != 0 and not hasattr(val, "_mock_return_value")):
                active_triggers.append(t)

    if not active_triggers:
        return (dash.no_update,) * 13

    target_trigger = active_triggers[0]
    prop_id = target_trigger.get("prop_id", "")
    trigger_data = _extract_triggered_dict(ctx)

    def _format_list(val):
        if isinstance(val, list):
            return ", ".join(str(x) for x in val)
        return str(val or "")

    # 1. Edit Profile button on card clicked
    if trigger_data.get("type") == "btn-edit-profile":
        profile_name = trigger_data.get("index")
        p = get_profile(profile_name)
        if p:
            return (
                p.get("name", ""),
                str(p.get("provider", "siliconflow")).lower().strip(),
                p.get("model", ""),
                p.get("base_url", ""),
                _REDACTED_API_KEY if p.get("api_key") else "",
                float(p.get("temperature", 0.3)),
                int(p.get("max_tokens", 2048)),
                _format_list(p.get("fallbacks", [])),
                p.get("description", ""),
                _format_list(p.get("tags", [])),
                bool(p.get("is_default", False)),
                None,
                "tab-editor",
            )

    # 2. Clear Form / Create New
    if "btn-clear-form" in prop_id or "btn-goto-create-profile" in prop_id:
        return "", "siliconflow", SILICONFLOW_DEFAULT_MODELS[0], SILICONFLOW_BASE_URL, "", 0.3, 4096, "", "", "", False, None, "tab-editor"

    # 3. Preset dropdown selected
    if "llm-preset-select" in prop_id and preset_name:
        for p in DEFAULT_PRESET_PROFILES:
            if p["name"] == preset_name:
                return (
                    p.get("name", ""),
                    str(p.get("provider", "siliconflow")).lower().strip(),
                    p.get("model", ""),
                    p.get("base_url", ""),
                    _REDACTED_API_KEY if p.get("api_key") else "",
                    float(p.get("temperature", 0.3)),
                    int(p.get("max_tokens", 2048)),
                    _format_list(p.get("fallbacks", [])),
                    p.get("description", ""),
                    _format_list(p.get("tags", [])),
                    bool(p.get("is_default", False)),
                    preset_name,
                    "tab-editor",
                )

    return (dash.no_update,) * 13


@app.callback(
    [
        Output("llm-form-feedback", "children"),
        Output("llm-catalog-feedback", "children"),
        Output("llm-profile-store-refresh-trigger", "data"),
    ],
    [
        Input("btn-save-profile", "n_clicks"),
        Input("btn-form-ping", "n_clicks"),
        Input("btn-form-discover", "n_clicks"),
        Input({"type": "btn-activate-profile", "index": ALL}, "n_clicks"),
        Input({"type": "btn-set-backup-profile", "index": ALL}, "n_clicks"),
        Input({"type": "btn-delete-profile", "index": ALL}, "n_clicks"),
        Input({"type": "btn-ping-profile", "index": ALL}, "n_clicks"),
    ],
    [
        State("form-profile-name", "value"),
        State("form-profile-provider", "value"),
        State("form-profile-model", "value"),
        State("form-profile-base-url", "value"),
        State("form-profile-api-key", "value"),
        State("form-profile-temp", "value"),
        State("form-profile-max-tokens", "value"),
        State("form-profile-fallbacks", "value"),
        State("form-profile-desc", "value"),
        State("form-profile-tags", "value"),
        State("form-profile-is-default", "value"),
        State("llm-profile-store-refresh-trigger", "data"),
    ],
    prevent_initial_call=True,
)
def handle_profile_actions(
    save_clicks,
    ping_clicks,
    discover_clicks,
    activate_clicks,
    backup_clicks,
    delete_clicks,
    card_ping_clicks,
    name,
    provider,
    model,
    base_url,
    api_key,
    temp,
    max_tokens,
    fallbacks,
    desc,
    tags,
    is_default,
    trigger_counter,
):
    ctx = callback_context
    if not ctx.triggered:
        return dash.no_update, dash.no_update, dash.no_update

    active_triggers = [
        t for t in ctx.triggered
        if t.get("value") is not None and t.get("value") != 0
    ]
    if not active_triggers:
        return dash.no_update, dash.no_update, dash.no_update

    target_trigger = active_triggers[0]
    prop_id = target_trigger.get("prop_id", "")
    trigger_data = _extract_triggered_dict(ctx)

    # 1. Save Profile
    if "btn-save-profile" in prop_id:
        if not name or not name.strip():
            return dbc.Alert("⚠️ Profile Name is required.", color="warning"), dash.no_update, trigger_counter

        profiles = load_profiles()
        tags_list = [t.strip() for t in (tags or "").split(",") if t.strip()]

        new_profile = {
            "name": name.strip(),
            "provider": "siliconflow",
            "model": SILICONFLOW_DEFAULT_MODELS[0],
            "base_url": (base_url or "").strip() or SILICONFLOW_BASE_URL,
            "api_key": _restore_redacted_api_key(name.strip(), api_key, profiles),
            "temperature": float(temp or 0.3),
            "max_tokens": int(max_tokens or 4096),
            "agent_mode": True,
            "streaming": True,
            "fallbacks": [],
            "description": (desc or "").strip(),
            "tags": tags_list,
            "is_default": bool(is_default),
            "is_backup": False,
        }

        # If set as default, unset others
        if new_profile["is_default"]:
            for p in profiles:
                p["is_default"] = False

        # Update or append
        existing_idx = next((i for i, p in enumerate(profiles) if p.get("name") == new_profile["name"]), None)
        if existing_idx is not None:
            profiles[existing_idx] = new_profile
            action_msg = f"Profile '{new_profile['name']}' updated successfully."
        else:
            profiles.append(new_profile)
            action_msg = f"New profile '{new_profile['name']}' created successfully."

        save_profiles(profiles)
        return dbc.Alert(f"✅ {action_msg}", color="success"), dash.no_update, trigger_counter + 1

    # 2. Form Ping Test
    if "btn-form-ping" in prop_id:
        existing_profiles = load_profiles()
        probe_profile = {
            "name": name or "Probe",
            "provider": "siliconflow",
            "model": SILICONFLOW_DEFAULT_MODELS[0],
            "base_url": (base_url or "").strip() or SILICONFLOW_BASE_URL,
            "api_key": _restore_redacted_api_key((name or "").strip(), api_key, existing_profiles),
            "temperature": float(temp or 0.3),
            "max_tokens": int(max_tokens or 4096),
        }
        res = ping_profile_connectivity(probe_profile)
        if res.get("success"):
            alert = dbc.Alert([
                html.Strong(f"✅ Ping Successful ({res.get('latency_ms')} ms): "),
                html.Span(f"Model [{res.get('model_used')}] responded: \"{res.get('response')}\""),
                html.Br(),
                html.Small(f"Tool calling support: {'Yes' if res.get('supports_tools') else 'No'}"),
            ], color="success")
        else:
            alert = dbc.Alert([
                html.Strong(f"❌ Connection Failed ({res.get('latency_ms')} ms): "),
                html.Span(res.get("error", "Unknown error")),
            ], color="danger")
        return alert, dash.no_update, trigger_counter

    # 3. Form Discover Models
    if "btn-form-discover" in prop_id:
        existing_profiles = load_profiles()
        probe_profile = {
            "name": name or "Probe",
            "provider": "siliconflow",
            "model": model or "",
            "base_url": (base_url or "").strip() or SILICONFLOW_BASE_URL,
            "api_key": _restore_redacted_api_key((name or "").strip(), api_key, existing_profiles),
        }
        res = discover_models_for_profile(probe_profile)
        if res.get("success"):
            models_list = res.get("models", [])
            preview = ", ".join(models_list[:15]) + ("..." if len(models_list) > 15 else "")
            alert = dbc.Alert([
                html.Strong(f"🔍 Discovered {res.get('count')} models ({res.get('latency_ms')} ms): "),
                html.Br(),
                html.Code(preview, className="text-light"),
            ], color="info")
        else:
            fallback_models = res.get("models", [])
            alert = dbc.Alert([
                html.Strong("⚠️ Live endpoint discovery failed: "),
                html.Span(res.get("error", "")),
                html.Br(),
                html.Small(f"Showing standard default models for {provider}: {', '.join(fallback_models[:8])}"),
            ], color="warning")
        return alert, dash.no_update, trigger_counter

    # 4. Activate Profile from Card
    if trigger_data.get("type") == "btn-activate-profile":
        target_name = trigger_data.get("index")
        if target_name:
            set_active_profile(target_name)
            alert = dbc.Alert(f"⭐ Active engine switched to: '{target_name}'", color="success", dismissable=True)
            return dash.no_update, alert, trigger_counter + 1

    # 4b. Set Backup Profile from Card
    if trigger_data.get("type") == "btn-set-backup-profile":
        target_name = trigger_data.get("index")
        if target_name:
            set_backup_profile(target_name)
            alert = dbc.Alert(f"🛡️ Backup failover engine assigned to: '{target_name}'", color="info", dismissable=True)
            return dash.no_update, alert, trigger_counter + 1

    # 5. Delete Profile from Card
    if trigger_data.get("type") == "btn-delete-profile":
        target_name = trigger_data.get("index")
        if target_name:
            profiles = load_profiles()
            profiles = [p for p in profiles if p.get("name") != target_name]
            save_profiles(profiles)
            alert = dbc.Alert(f"🗑️ Profile '{target_name}' deleted.", color="warning", dismissable=True)
            return dash.no_update, alert, trigger_counter + 1

    # 6. Ping Profile from Card
    if trigger_data.get("type") == "btn-ping-profile":
        target_name = trigger_data.get("index")
        p = get_profile(target_name)
        if p:
            res = ping_profile_connectivity(p)
            if res.get("success"):
                alert = dbc.Alert(f"✅ '{target_name}' ({res.get('latency_ms')} ms): {res.get('response')}", color="success", dismissable=True)
            else:
                alert = dbc.Alert(f"❌ '{target_name}' Failed: {res.get('error')}", color="danger", dismissable=True)
            return dash.no_update, alert, trigger_counter

    return dash.no_update, dash.no_update, dash.no_update


@app.callback(
    Output("llm-batch-probe-results", "children"),
    Input("btn-run-all-probes", "n_clicks"),
    prevent_initial_call=True,
)
def run_batch_probes(n_clicks):
    if not n_clicks:
        return dash.no_update

    profiles = sort_profiles_by_catalog_order(load_profiles())
    results = []

    for p in profiles:
        res = ping_profile_connectivity(p)
        status_str = "Operational" if res.get("success") else "Failed"
        results.append({
            "Profile": p.get("name", "N/A"),
            "Provider": p.get("provider", "N/A").upper(),
            "Model": p.get("model", "N/A"),
            "Status": status_str,
            "Latency (ms)": res.get("latency_ms", 0),
            "Diagnostics / Output": res.get("response") if res.get("success") else res.get("error", "Failed"),
        })

    return create_ag_grid(
        results,
        id="llm-batch-probe-table",
        title="Batch Profile Health & Latency Probe",
        auto_height=len(results) <= 12,
        height=380,
        pagination=False,
        floating_filter=False,
        csv_filename="llm_batch_probe.csv",
        column_defs=[
            {"field": "Profile", "headerName": "PROFILE", "pinned": "left", "minWidth": 150},
            {"field": "Provider", "headerName": "PROVIDER", "minWidth": 110},
            {"field": "Model", "headerName": "MODEL", "minWidth": 160},
            {"field": "Status", "headerName": "STATUS", "cellRenderer": "StitchStatusPill", "minWidth": 135},
            {"field": "Latency (ms)", "headerName": "LATENCY (MS)", "type": "rightAligned", "cellClass": "stitch-ag-num", "headerClass": "ag-right-aligned-header", "filter": "agNumberColumnFilter"},
            {"field": "Diagnostics / Output", "headerName": "DIAGNOSTICS / OUTPUT", "minWidth": 220, "flex": 1.4, "wrapText": True, "autoHeight": True, "tooltipField": "Diagnostics / Output"},
        ],
    )


@app.callback(
    [
        Output("llm-raw-json-area", "value"),
        Output("llm-raw-json-feedback", "children"),
    ],
    [
        Input("btn-save-raw-json", "n_clicks"),
        Input("btn-reload-raw-json", "n_clicks"),
        Input("btn-reset-factory-profiles", "n_clicks"),
    ],
    [State("llm-raw-json-area", "value")],
    prevent_initial_call=True,
)
def handle_raw_json_actions(save_clicks, reload_clicks, reset_clicks, raw_text):
    ctx = callback_context
    if not ctx.triggered:
        return dash.no_update, dash.no_update

    prop_id = ctx.triggered[0]["prop_id"]

    if "btn-save-raw-json" in prop_id:
        try:
            parsed = json.loads(raw_text)
            if not isinstance(parsed, list):
                return dash.no_update, dbc.Alert("JSON must be an array of profile objects.", color="danger")
            existing_profiles = load_profiles()
            for item in parsed:
                if isinstance(item, dict):
                    item["api_key"] = _restore_redacted_api_key(
                        str(item.get("name", "")),
                        item.get("api_key"),
                        existing_profiles,
                    )
            save_profiles(parsed)
            return json.dumps(_redact_profiles_for_ui(parsed), indent=2, ensure_ascii=False), dbc.Alert("✅ Raw JSON profiles saved to disk.", color="success")
        except Exception as exc:
            return dash.no_update, dbc.Alert(f"Invalid JSON: {exc}", color="danger")

    if "btn-reload-raw-json" in prop_id:
        profiles = load_profiles()
        return json.dumps(_redact_profiles_for_ui(profiles), indent=2, ensure_ascii=False), dbc.Alert("🔄 Reloaded profiles from disk.", color="info")

    if "btn-reset-factory-profiles" in prop_id:
        save_profiles(DEFAULT_PRESET_PROFILES)
        return json.dumps(_redact_profiles_for_ui(DEFAULT_PRESET_PROFILES), indent=2, ensure_ascii=False), dbc.Alert("⚠️ Reset all profiles to factory defaults.", color="warning")

    return dash.no_update, dash.no_update
