# -*- coding: utf-8 -*-
"""
llm_tab.py — LLM Macro Assistant & Central Bank NLP Tab

Unified LLM chat assistant powered by active LLM Model Profiles,
multi-provider tool calling, and central bank sentiment analytics.
"""

import dash
from dash import html, dcc, dash_table, callback_context
from src.dash_app.components.perspective_grid import PerspectiveDataTable
from dash.dependencies import Input, Output, State
import dash_bootstrap_components as dbc
import plotly.graph_objects as go
import pandas as pd

from src.dash_app.app import app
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
)


class LLMState:
    """Session-isolated stub maintained for backward compatibility.
    Chat history is strictly isolated per user session via dcc.Store(id='llm-chat-history').
    """
    pass


llm_state = LLMState()
providers = ['openai', 'anthropic', 'deepseek', 'gemini', 'groq', 'ollama', 'litellm', 'minimax', 'custom']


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

    active_provider = active_profile.get("provider", "openai")
    active_model = active_profile.get("model", "")
    active_temp = float(active_profile.get("temperature", 0.3))
    active_max_tokens = int(active_profile.get("max_tokens", 2048))
    active_base_url = active_profile.get("base_url", "")
    active_api_key = active_profile.get("api_key", "")

    return html.Div([
        html.Div([
            html.H3('🤖 LLM Macro Assistant & NLP', className="text-light font-weight-bold"),
            html.P(
                'Interactive quantitative assistant with tool calling and central-bank NLP sentiment. '
                'Powered by your default LLM Profile.',
                className="text-muted",
            ),
        ], className="mb-3"),
        html.Hr(),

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
                            html.Label('⚡ Active LLM Engine Profile', className='small text-uppercase font-weight-bold text-info'),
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
                                    dbc.Button("⚙️ Manage LLM Profiles", color="secondary", outline=True, size="sm", className="mt-4 w-100"),
                                    href="/llm-profiles",
                                ),
                            ]),
                        ], md=4),
                    ], className="mb-2"),
                    html.Hr(style={"borderColor": "#333"}),
                    dbc.Row([
                        dbc.Col([
                            html.Label('Provider', className='small text-muted'),
                            dcc.Dropdown(
                                id='llm-provider',
                                options=[{'label': p.upper(), 'value': p} for p in providers],
                                value=active_provider,
                                className='text-dark',
                            ),
                        ], md=4),
                        dbc.Col([
                            html.Label('Model', className='small text-muted'),
                            dbc.Input(id='llm-model', value=active_model, type='text'),
                        ], md=4),
                        dbc.Col([
                            html.Label('Temperature', className='small text-muted'),
                            dcc.Slider(id='llm-temp', min=0.0, max=1.5, value=active_temp, step=0.05, marks={0.0: "0.0", 0.7: "0.7", 1.5: "1.5"}),
                        ], md=4),
                    ], className='mb-3'),
                    dbc.Row([
                        dbc.Col([
                            html.Label('Max Tokens', className='small text-muted'),
                            dbc.Input(id='llm-max-tokens', type='number', min=128, max=32768, step=128, value=active_max_tokens),
                        ], md=4),
                        dbc.Col([
                            html.Label('API Key Override (Optional)', className='small text-muted'),
                            dbc.Input(id='llm-api-key', type='password', value=active_api_key, placeholder='sk-... (leave blank to use .env)'),
                        ], md=4),
                        dbc.Col([
                            html.Label('Base URL (Optional)', className='small text-muted'),
                            dbc.Input(id='llm-base-url', type='text', value=active_base_url, placeholder='https://...'),
                        ], md=4),
                    ], className='mb-2'),
                ]),
                className="shadow-sm border-0 mb-3",
                style={"backgroundColor": "#1e1e1e", "borderRadius": "8px"},
            ),
            dcc.Loading(
                id='llm-chat-loading',
                type='circle',
                color='#0d6efd',
                children=[
                    html.Div(
                        id='llm-chat-display',
                        style={'height': '420px', 'overflowY': 'scroll', 'padding': '15px', 'backgroundColor': '#141414', 'border': '1px solid #333', 'borderRadius': '8px'},
                        className="mb-3",
                    ),
                ],
            ),
            dbc.Row([
                dbc.Col([dbc.Input(id='llm-chat-input', placeholder='Ask about market macro, FX rates, yields, or scenario impacts (Press Enter or Click Send)...', type='text')], width=9),
                dbc.Col([
                    dcc.Loading(
                        id='llm-send-loading',
                        type='dot',
                        color='#ffffff',
                        children=[
                            dbc.Button('🚀 Send', id='llm-send-btn', color='primary', className='w-100'),
                        ],
                    ),
                ], width=1),
                dbc.Col([dbc.Button('🗑️ Clear', id='llm-clear-chat-btn', color='danger', outline=True, className='w-100')], width=2),
            ], className='mt-2'),
            dcc.Loading(
                id='llm-status-loading',
                type='cube',
                color='#0dcaf0',
                children=[
                    html.Div(id='llm-chat-status', className='text-muted small mt-2 ps-1', children='⚡ Ready for macro & market analysis queries.'),
                ],
            ),
            html.Hr(className="my-4 border-secondary"),
            html.H5("Active LLM Profiles & Tool Calling Capabilities Blotter", className="fw-bold text-light mb-3"),
            PerspectiveDataTable(
                data=[
                    {"Profile": p.get("name", "Default"), "Provider": p.get("provider", "openai").upper(), "Model": p.get("model", "gpt-4o"), "Role": "Default / Primary" if p.get("is_default") else ("Backup / Standby" if p.get("is_backup") else "Standard"), "Status": "ONLINE_ACTIVE" if is_profile_operational(p) else "CONFIGURED", "Context Window": "128k", "Tools Enabled": "Quant Pricing, Macro NLP, Database Query"}
                    for p in profiles
                ] if profiles else [
                    {"Profile": "OpenAI-Primary", "Provider": "OPENAI", "Model": "gpt-4o", "Role": "Default / Primary", "Status": "ONLINE_ACTIVE", "Context Window": "128k", "Tools Enabled": "Quant Pricing, Macro NLP, Database Query"},
                    {"Profile": "Anthropic-Claude", "Provider": "ANTHROPIC", "Model": "claude-3-5-sonnet", "Role": "Backup / Standby", "Status": "ONLINE_ACTIVE", "Context Window": "200k", "Tools Enabled": "Quant Pricing, Macro NLP, Database Query"},
                    {"Profile": "DeepSeek-V3", "Provider": "DEEPSEEK", "Model": "deepseek-chat", "Role": "Standard", "Status": "ONLINE_ACTIVE", "Context Window": "64k", "Tools Enabled": "Quant Pricing, Macro NLP, Database Query"}
                ],
                columns=[
                    {"name": "Profile Name", "id": "Profile"},
                    {"name": "Provider", "id": "Provider"},
                    {"name": "Model Architecture", "id": "Model"},
                    {"name": "Fleet Role", "id": "Role"},
                    {"name": "Operational Status", "id": "Status"},
                    {"name": "Context Window", "id": "Context Window"},
                    {"name": "Function Tools", "id": "Tools Enabled"},
                ],
                style_table={"overflowX": "auto"},
                style_header={'backgroundColor': '#222222', 'color': 'white', 'fontWeight': 'bold'},
                style_cell={'backgroundColor': '#111111', 'color': 'white', 'textAlign': 'left', 'padding': '8px'},
                style_data_conditional=[
                    {'if': {'filter_query': '{Role} contains "Default"'}, 'color': '#51cf66', 'fontWeight': 'bold'},
                    {'if': {'filter_query': '{Role} contains "Backup"'}, 'color': '#fcc419', 'fontWeight': 'bold'},
                ]
            ),
        ], id='llm-chat-container'),

        html.Div(id='llm-nlp-container', style={'display': 'none'})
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
        return dash.no_update
    p = get_profile(profile_name) or get_active_profile()
    return (
        p.get("provider", "openai"),
        p.get("model", ""),
        float(p.get("temperature", 0.3)),
        int(p.get("max_tokens", 2048)),
        p.get("api_key", ""),
        p.get("base_url", ""),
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
                html.H5('Central Bank NLP Sentiment (Hawk vs Dove)'),
                html.P(
                    'Sentiment is shown only for versioned central-bank '
                    'communications supplied by the unified DAO.'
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
                fig.add_trace(go.Scatter(x=ts_df.index, y=ts_df['Fed_Sentiment'], mode='lines+markers', name='Fed Sentiment', line=dict(color='blue')))
            if 'ECB_Sentiment' in ts_df.columns and ts_df['ECB_Sentiment'].notna().any():
                fig.add_trace(go.Scatter(x=ts_df.index, y=ts_df['ECB_Sentiment'], mode='lines+markers', name='ECB Sentiment', line=dict(color='gold')))
                
            fig.update_layout(title='Rolling CB NLP Sentiment (Positive = Hawkish, Negative = Dovish)', yaxis_title='NLP Score', template='plotly_dark', plot_bgcolor='rgba(0,0,0,0)', paper_bgcolor='rgba(0,0,0,0)')
            nlp_chart = dcc.Graph(figure=fig)
            
        events_df = get_central_bank_sentiment(
            communications=communications
        )
        events_table = dbc.Alert('No recent central-bank communications available.', color='warning')
        if events_df is not None and not events_df.empty:
            events_table = PerspectiveDataTable(
                data=events_df.to_dict('records'),
                columns=[
                    {'name': i, 'id': i, 'type': 'numeric', 'format': {'specifier': '.4f'}} if events_df[i].dtype in ['float64', 'float32'] else {'name': i, 'id': i}
                    for i in events_df.columns
                ],
                style_header={'backgroundColor': '#222222', 'color': 'white'},
                style_cell={'backgroundColor': '#111111', 'color': 'white'}
            )
            
        nlp_content = html.Div([
            html.H5('Central Bank NLP Sentiment (Hawk vs Dove)'),
            html.P(
                'Sentiment is computed from versioned central-bank '
                'communications supplied by the unified DAO.'
            ),
            nlp_chart, html.Hr(), html.H5('Recent Central Bank Communications Analysis'), events_table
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
    triggered_id = ctx.triggered[0]['prop_id'].split('.')[0] if ctx.triggered else None

    chat_history = list(session_history or [])
    input_val_out = dash.no_update
    status_out = '⚡ Ready for macro & market analysis queries.'

    if triggered_id == 'llm-clear-chat-btn':
        chat_history = []
        status_out = '🗑️ Chat history cleared.'
    elif triggered_id in ('llm-send-btn', 'llm-chat-input') and chat_input:
        input_val_out = ''
        chat_history.append({'role': 'user', 'content': chat_input})
        try:
            # Build config based on form, falling back to active profile
            active_p = (get_profile(profile_name) if profile_name else None) or get_active_profile()
            prov = provider or active_p.get("provider", "openai")
            mod = model or active_p.get("model", "") or PROVIDER_MODELS.get(prov, [""])[0]
            temperature = float(temp if temp is not None else active_p.get("temperature", 0.3))
            max_toks = int(max_tokens if max_tokens is not None else active_p.get("max_tokens", 2048))
            custom_url = base_url_override or active_p.get("base_url", "")
            custom_key = api_key_override or active_p.get("api_key", "")

            config = load_provider_config(
                provider=prov,
                model=mod,
                temperature=temperature,
                max_tokens=max_toks,
                custom_base_url=custom_url,
                custom_api_key=custom_key,
                agent_mode=True,
                streaming=False,
            )
            if custom_key:
                config.api_key = custom_key
            if custom_url:
                config.base_url = custom_url

            if not config.api_key and prov not in ('ollama', 'custom'):
                chat_history.append({
                    'role': 'assistant',
                    'content': f'⚠️ No API key found for {prov.upper()} in profile or environment. Paste your API key or configure it in LLM Profile Manager.'
                })
            else:
                messages = build_messages(chat_history[:-1] + [{'role': 'user', 'content': chat_input}], config)
                text, tool_calls = run_agent(messages, config)
                tool_note = f"\n\n*(Executed {len(tool_calls)} tool calls: {', '.join(tc.name for tc in tool_calls)})*" if tool_calls else ""
                chat_history.append({'role': 'assistant', 'content': text + tool_note})
        except Exception as e:
            chat_history.append({'role': 'assistant', 'content': f'❌ LLM error: {e}'})

    chat_display = []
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
                    className='me-auto mb-2',
                    style={'width': '92%', 'backgroundColor': '#212529', 'borderColor': '#373b3e', 'borderRadius': '12px 12px 12px 2px'},
                )
            )

    return chat_display, input_val_out, status_out, chat_history
