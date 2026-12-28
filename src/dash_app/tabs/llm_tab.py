# -*- coding: utf-8 -*-
"""
llm_tab.py — LLM Macro Assistant & Central Bank NLP Tab

Unified LLM chat assistant powered by active LLM Model Profiles,
multi-provider tool calling, and central bank sentiment analytics.
"""

import dash
from dash import ALL, callback_context, dcc, html, no_update
from dash.dependencies import Input, Output, State
import dash_bootstrap_components as dbc
import plotly.graph_objects as go
import pandas as pd

from src.dash_app.app import app
from src.dash_app.components.ag_grid import create_ag_grid
from src.strategies.central_bank_nlp import (
    get_central_bank_sentiment,
    get_rolling_sentiment_timeseries,
    load_central_bank_communications,
)
from src.core.llm_agent import run_agent, build_messages
from src.core.llm_providers import load_provider_config, PROVIDER_MODELS
from src.core.llm_profiles import (
    load_profiles,
    get_active_profile,
    get_backup_profile,
    get_profile,
    profile_to_provider_config,
    is_profile_operational,
    sort_profiles_by_catalog_order,
    SILICONFLOW_BASE_URL,
    SILICONFLOW_DEFAULT_MODELS,
)


class LLMState:
    """Session-isolated stub maintained for backward compatibility.
    Chat history is strictly isolated per user session via dcc.Store(id='llm-chat-history').
    """
    pass


llm_state = LLMState()
providers = ['siliconflow']
_STARTER_PROMPTS = [
    "Search our Research RAG for dealer views on USD/JPY and compare with live spot.",
    "Summarize US Treasury 2s10s curve positioning ahead of payrolls.",
    "Compare Fed vs ECB policy trajectory from recent communications.",
    "Explain key drivers of G10 FX carry and USD/JPY risk reversals.",
]


def _render_profiles_blotter(profiles):
    """Render operational LLM profiles table or informative empty alert (Zero-Mock)."""
    if not profiles:
        return dbc.Alert(
            "No LLM profiles configured yet. Open Manage LLM Profiles to configure one.",
            color="info",
            className="mb-3",
        )
    rows = [
        {
            "Profile": p.get("name", "Default"),
            "Provider": str(p.get("provider", "siliconflow")).upper(),
            "Model": p.get("model", ""),
            "Role": "Default / Primary" if p.get("is_default") else ("Backup / Standby" if p.get("is_backup") else "Standard"),
            "Status": "ONLINE_ACTIVE" if is_profile_operational(p) else "CONFIGURED",
            "Max Tokens": f"{int(p.get('max_tokens', 2048)):,}",
            "Tools Enabled": "Research RAG, Quant Pricing, Macro NLP, Database Query",
        }
        for p in profiles
    ]
    return create_ag_grid(
        rows,
        id="llm-profiles-blotter",
        title="LLM Profiles Fleet Blotter",
        auto_height=len(rows) <= 10,
        height=360,
        page_size=10,
        floating_filter=False,
        quick_filter=len(rows) > 8,
        csv_filename="llm_profiles_blotter.csv",
        column_defs=[
            {"field": "Profile", "headerName": "PROFILE NAME", "pinned": "left", "minWidth": 150},
            {"field": "Provider", "headerName": "PROVIDER", "minWidth": 110},
            {"field": "Model", "headerName": "MODEL ARCHITECTURE", "minWidth": 180, "flex": 1.2, "tooltipField": "Model"},
            {"field": "Role", "headerName": "FLEET ROLE", "minWidth": 115},
            {"field": "Status", "headerName": "STATUS", "cellRenderer": "StitchStatusPill", "minWidth": 135},
            {"field": "Max Tokens", "headerName": "MAX TOKENS", "type": "rightAligned", "cellClass": "stitch-ag-num", "headerClass": "ag-right-aligned-header"},
            {"field": "Tools Enabled", "headerName": "FUNCTION TOOLS", "minWidth": 120},
        ],
    )


def layout():
    active_profile = get_active_profile()
    backup_profile = get_backup_profile()
    profiles = sort_profiles_by_catalog_order(load_profiles())
    profile_options = [
        {
            "label": f"⭐ {p['name']} (Active)" if p.get('is_default') else (
                f"🛡️ {p['name']} (Backup)" if p.get('is_backup') else (
                    f"🟢 {p['name']} (Ready)" if is_profile_operational(p) else f"⚪ {p['name']}"
                )
            ),
            "value": p['name']
        }
        for p in profiles
    ]

    active_provider = active_profile.get("provider", "siliconflow")
    active_model = active_profile.get("model", "")
    active_temp = float(active_profile.get("temperature", 0.3))
    active_max_tokens = int(active_profile.get("max_tokens", 2048))
    active_base_url = active_profile.get("base_url", "")
    active_api_key = active_profile.get("api_key", "")

    return html.Div([
        html.Div([
            html.H3('🤖 LLM Macro Assistant & NLP', className="fw-bold mb-1", style={"color": "#f8fafc"}),
            html.P(
                'Interactive quantitative assistant with tool calling and central-bank NLP sentiment. '
                'Powered by your active LLM Engine Profile.',
                className="mb-0",
                style={"color": "#cbd5e1"},
            ),
        ], className="mb-3"),
        html.Hr(style={"borderColor": "#334155"}),

        dbc.Tabs([
            dbc.Tab(label='💬 Chat Assistant', tab_id='tab-chat'),
            dbc.Tab(label='🏛️ Central Bank NLP', tab_id='tab-nlp')
        ], id='llm-tabs', active_tab='tab-chat'),

        html.Div([
            dcc.Store(id='llm-chat-session-store', storage_type='session', data=[]),
            dbc.Card(
                dbc.CardBody([
                    dbc.Row([
                        dbc.Col([
                            html.Label('⚡ Active LLM Engine Profile', className='small text-uppercase fw-bold', style={"color": "#38bdf8"}),
                            dcc.Dropdown(
                                id='llm-profile-selector',
                                options=profile_options,
                                value=active_profile.get('name'),
                                className='text-dark mb-2',
                                clearable=False,
                            ),
                        ], md=8),
                        dbc.Col([
                            html.Div([
                                dcc.Link(
                                    dbc.Button("⚙️ Manage LLM Profiles", color="info", outline=True, size="sm", className="mt-4 w-100"),
                                    href="/llm-profiles",
                                ),
                            ]),
                        ], md=4),
                    ], className="mb-2"),
                    html.Hr(style={"borderColor": "#334155"}),
                    dbc.Row([
                        dbc.Col([
                            html.Label('Provider', className='small fw-semibold', style={"color": "#cbd5e1"}),
                            dcc.Dropdown(
                                id='llm-provider',
                                options=[{'label': 'SILICONFLOW (China)', 'value': 'siliconflow'}],
                                value='siliconflow',
                                clearable=False,
                                className='text-dark',
                            ),
                        ], md=4),
                        dbc.Col([
                            html.Label('Model', className='small fw-semibold', style={"color": "#cbd5e1"}),
                            dcc.Dropdown(
                                id='llm-model',
                                options=[{'label': m, 'value': m} for m in SILICONFLOW_DEFAULT_MODELS],
                                value=SILICONFLOW_DEFAULT_MODELS[0],
                                clearable=False,
                                className='text-dark',
                            ),
                        ], md=4),
                        dbc.Col([
                            html.Label('Temperature', className='small fw-semibold', style={"color": "#cbd5e1"}),
                            dcc.Slider(id='llm-temp', min=0.0, max=1.5, value=active_temp, step=0.05, marks={0.0: "0.0", 0.7: "0.7", 1.5: "1.5"}),
                        ], md=4),
                    ], className='mb-3'),
                    dbc.Row([
                        dbc.Col([
                            html.Label('Max Tokens', className='small fw-semibold', style={"color": "#cbd5e1"}),
                            dbc.Input(id='llm-max-tokens', type='number', min=128, max=32768, step=128, value=active_max_tokens),
                        ], md=4),
                        dbc.Col([
                            html.Label('API Key Override (Optional)', className='small fw-semibold', style={"color": "#cbd5e1"}),
                            dbc.Input(id='llm-api-key', type='password', value=active_api_key, placeholder='sk-... (leave blank to use .env)'),
                        ], md=4),
                        dbc.Col([
                            html.Label('Base URL (Optional)', className='small fw-semibold', style={"color": "#cbd5e1"}),
                            dbc.Input(id='llm-base-url', type='text', value=active_base_url, placeholder='https://...'),
                        ], md=4),
                    ], className='mb-2'),
                ]),
                className="shadow-sm border-0 mb-3",
                style={"backgroundColor": "#0f172a", "border": "1px solid #334155", "borderRadius": "8px"},
            ),
            dcc.Loading(
                id='llm-chat-loading',
                type='circle',
                color='#38bdf8',
                children=[
                    html.Div(
                        id='llm-chat-display',
                        style={'height': '360px', 'overflowY': 'auto', 'padding': '15px', 'backgroundColor': '#0b1120', 'border': '1px solid #334155', 'borderRadius': '8px'},
                        className="mb-3",
                    ),
                ],
            ),
            html.Div([
                html.Span("Starter Prompts: ", className="small fw-semibold me-2", style={"color": "#cbd5e1"}),
                *[
                    dbc.Button(
                        prompt,
                        id={"type": "llm-quick-prompt", "index": idx},
                        color="secondary",
                        outline=True,
                        size="sm",
                        className="me-2 mb-2 rounded-pill text-start",
                        style={"fontSize": "0.82rem", "color": "#e2e8f0", "borderColor": "#475569"},
                    )
                    for idx, prompt in enumerate(_STARTER_PROMPTS)
                ],
            ], className="d-flex flex-wrap align-items-center mb-2"),
            dbc.Row([
                dbc.Col([dbc.Input(id='llm-chat-input', placeholder='Ask about macro rates, FX vol, curves, or scenario impacts...', type='text')], md=8),
                dbc.Col([
                    dbc.Button('Send Query', id='llm-send-btn', color='primary', className='w-100 fw-semibold'),
                ], md=2),
                dbc.Col([dbc.Button('Clear Chat', id='llm-clear-chat-btn', color='danger', outline=True, className='w-100')], md=2),
            ], className='mt-2 g-2'),
            html.Div(
                id='llm-chat-status',
                className='small mt-2 ps-1',
                style={"color": "#cbd5e1"},
                children='Ready for macro & market analysis queries.',
            ),
            html.Hr(className="my-4", style={"borderColor": "#334155"}),
            html.H5("Active LLM Profiles & Tool Calling Capabilities Blotter", className="fw-bold mb-3", style={"color": "#f8fafc"}),
            _render_profiles_blotter(profiles),
        ], id='llm-chat-container', className='pb-5'),

        html.Div(id='llm-nlp-container', style={'display': 'none'}, className='pb-5')
    ])


@app.callback(
    [
        Output('llm-provider', 'value'),
        Output('llm-model', 'value'),
        Output('llm-temp', 'value'),
        Output('llm-max-tokens', 'value'),
        Output('llm-api-key', 'value'),
        Output('llm-base-url', 'value'),
    ],
    [Input('llm-profile-selector', 'value')],
    prevent_initial_call=True,
)
def switch_profile_in_chat(profile_name):
    if not profile_name:
        return (no_update,) * 6
    p = get_profile(profile_name) or get_active_profile()
    return (
        p.get("provider", "siliconflow"),
        p.get("model", ""),
        float(p.get("temperature", 0.3)),
        int(p.get("max_tokens", 4096)),
        p.get("api_key", ""),
        p.get("base_url", SILICONFLOW_BASE_URL),
    )


@app.callback(
    [Output('llm-chat-container', 'style'), Output('llm-nlp-container', 'style'), Output('llm-nlp-container', 'children')],
    [Input('llm-tabs', 'active_tab')]
)
def switch_llm_tab(active_tab):
    if active_tab == 'tab-nlp':
        try:
            communications = load_central_bank_communications()
        except Exception as exc:
            warning = dbc.Alert(
                "Central-bank NLP is blocked because the unified DAO could "
                f"not provide governed communications: {exc}",
                color="warning",
            )
            nlp_content = html.Div([
                html.H5('Central Bank NLP Sentiment (Hawk vs Dove)', style={"color": "#f8fafc"}),
                html.P(
                    'Sentiment is shown only for versioned central-bank '
                    'communications supplied by the unified DAO.',
                    style={"color": "#cbd5e1"},
                ),
                warning,
            ])
            return {'display': 'none'}, {'display': 'block'}, nlp_content

        ts_df = get_rolling_sentiment_timeseries(
            communications=communications
        )
        fig = go.Figure()
        nlp_chart = dbc.Alert('No central bank sentiment data available right now.', color='warning')
        
        if ts_df is not None and not ts_df.empty:
            if 'Fed_Sentiment' in ts_df.columns and ts_df['Fed_Sentiment'].notna().any():
                fig.add_trace(go.Scatter(x=ts_df.index, y=ts_df['Fed_Sentiment'], mode='lines+markers', name='Fed Sentiment', line=dict(color='#38bdf8')))
            if 'ECB_Sentiment' in ts_df.columns and ts_df['ECB_Sentiment'].notna().any():
                fig.add_trace(go.Scatter(x=ts_df.index, y=ts_df['ECB_Sentiment'], mode='lines+markers', name='ECB Sentiment', line=dict(color='#facc15')))
                
            fig.update_layout(title='Rolling CB NLP Sentiment (Positive = Hawkish, Negative = Dovish)', yaxis_title='NLP Score', template='plotly_dark', plot_bgcolor='rgba(0,0,0,0)', paper_bgcolor='rgba(0,0,0,0)')
            nlp_chart = dcc.Graph(figure=fig)
            
        events_df = get_central_bank_sentiment(
            communications=communications
        )
        events_table = dbc.Alert('No recent central-bank communications available.', color='warning')
        if events_df is not None and not events_df.empty:
            events_table = create_ag_grid(
                events_df,
                title='Recent Central Bank Communications',
                auto_height=len(events_df) <= 12,
                height=380,
                page_size=15,
                floating_filter=True,
                quick_filter=True,
                pnl_cols=tuple(c for c in events_df.columns if any(k in str(c).lower() for k in ('score', 'sentiment', 'hawk', 'delta'))),
                status_cols=tuple(c for c in events_df.columns if any(k in str(c).lower() for k in ('stance', 'bias', 'tone', 'signal'))),
                csv_filename='cb_nlp_communications.csv',
            )
            
        nlp_content = html.Div([
            html.H5('Central Bank NLP Sentiment (Hawk vs Dove)', style={"color": "#f8fafc"}),
            html.P(
                'Sentiment is computed from versioned central-bank '
                'communications supplied by the unified DAO.',
                style={"color": "#cbd5e1"},
            ),
            nlp_chart,
            html.Hr(style={"borderColor": "#334155"}),
            html.H5('Recent Central Bank Communications Analysis', style={"color": "#f8fafc"}),
            events_table,
        ])
        return {'display': 'none'}, {'display': 'block'}, nlp_content
    else:
        return {'display': 'block'}, {'display': 'none'}, dash.no_update


@app.callback(
    [
        Output('llm-chat-display', 'children'),
        Output('llm-chat-input', 'value'),
        Output('llm-chat-status', 'children'),
        Output('llm-chat-session-store', 'data'),
    ],
    [
        Input('llm-send-btn', 'n_clicks'),
        Input('llm-clear-chat-btn', 'n_clicks'),
        Input('llm-chat-input', 'n_submit'),
    ],
    [
        State('llm-provider', 'value'),
        State('llm-model', 'value'),
        State('llm-temp', 'value'),
        State('llm-chat-input', 'value'),
        State('llm-max-tokens', 'value'),
        State('llm-api-key', 'value'),
        State('llm-base-url', 'value'),
        State('llm-profile-selector', 'value'),
        State('llm-chat-session-store', 'data'),
    ],
    prevent_initial_call=False
)
def handle_llm_chat(send_clicks, clear_clicks, n_submit, provider, model, temp, chat_input, max_tokens, api_key_override, base_url_override, profile_name, session_history):
    ctx = callback_context
    try:
        triggered_id = ctx.triggered[0]['prop_id'].split('.')[0] if ctx.triggered else None
    except Exception:
        triggered_id = None

    chat_history = list(session_history or [])
    input_val_out = no_update
    status_out = '⚡ Ready for macro & market analysis queries.'

    if triggered_id == 'llm-clear-chat-btn':
        chat_history = []
        status_out = '🗑️ Chat history cleared.'
    elif triggered_id in ('llm-send-btn', 'llm-chat-input') and not (chat_input or '').strip():
        status_out = '⚠️ Please enter a macro or market query before sending.'
    elif triggered_id in ('llm-send-btn', 'llm-chat-input') and chat_input.strip():
        clean_input = chat_input.strip()
        input_val_out = ''
        chat_history.append({'role': 'user', 'content': clean_input})
        try:
            # Build config based on form, falling back to active profile
            active_p = (get_profile(profile_name) if profile_name else None) or get_active_profile()
            prov = "siliconflow"
            mod = SILICONFLOW_DEFAULT_MODELS[0]
            temperature = float(temp if temp is not None else active_p.get("temperature", 0.3))
            max_toks = int(max_tokens if max_tokens is not None else active_p.get("max_tokens", 4096))
            custom_url = base_url_override or active_p.get("base_url", SILICONFLOW_BASE_URL)
            custom_key = api_key_override or active_p.get("api_key", "")

            config = profile_to_provider_config({
                "provider": prov,
                "model": mod,
                "temperature": temperature,
                "max_tokens": max_toks,
                "base_url": custom_url,
                "api_key": custom_key,
                "agent_mode": True,
                "streaming": False,
            })

            if not config.api_key and prov not in ('ollama', 'custom'):
                chat_history.append({
                    'role': 'assistant',
                    'content': f'⚠️ No API key found for {prov.upper()} in profile or environment. Paste your API key or configure it in LLM Profile Manager.'
                })
            else:
                messages = build_messages(chat_history[:-1] + [{'role': 'user', 'content': clean_input}], config)
                text, tool_calls = run_agent(messages, config)
                tool_note = f"\n\n*(Executed {len(tool_calls)} tool calls: {', '.join(tc.name for tc in tool_calls)})*" if tool_calls else ""
                chat_history.append({'role': 'assistant', 'content': text + tool_note})
        except Exception as e:
            chat_history.append({'role': 'assistant', 'content': f'❌ LLM error: {e}'})

    chat_display = []
    if not chat_history:
        chat_display.append(
            html.Div([
                html.Div("Ready for institutional macro analysis", className="fw-semibold mb-1", style={"color": "#f8fafc"}),
                html.Div(
                    "Select a starter prompt below or type a query about macro regimes, FX curves, or policy shifts.",
                    className="small",
                    style={"color": "#94a3b8"},
                ),
            ], className="text-center py-5")
        )
    for msg in chat_history:
        if msg['role'] == 'user':
            chat_display.append(
                dbc.Alert(
                    msg['content'],
                    color='primary',
                    className='ms-auto mb-2 text-white',
                    style={'width': '80%', 'backgroundColor': '#0d6efd', 'borderRadius': '12px 12px 2px 12px'},
                )
            )
        else:
            chat_display.append(
                dbc.Alert(
                    dcc.Markdown(msg['content']),
                    color='secondary',
                    className='me-auto mb-2 text-light',
                    style={'width': '92%', 'backgroundColor': '#1e293b', 'borderColor': '#334155', 'borderRadius': '12px 12px 12px 2px', 'color': '#f8fafc'},
                )
            )

    return chat_display, input_val_out, status_out, chat_history


@app.callback(
    Output('llm-chat-input', 'value', allow_duplicate=True),
    Input({'type': 'llm-quick-prompt', 'index': ALL}, 'n_clicks'),
    prevent_initial_call=True,
)
def populate_llm_quick_prompt(n_clicks_list):
    """Populate chat input box when a starter prompt chip is clicked."""
    import json
    ctx = callback_context
    if not ctx.triggered or not any(n_clicks_list or []):
        return no_update
    try:
        idx = json.loads(ctx.triggered[0]['prop_id'].split('.')[0]).get('index', -1)
        if 0 <= idx < len(_STARTER_PROMPTS):
            return _STARTER_PROMPTS[idx]
    except Exception:
        pass
    return no_update
