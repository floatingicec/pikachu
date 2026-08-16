import dash
from dash import html, dcc, dash_table, callback_context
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
from src.core.llm_providers import build_models_endpoint_url, list_provider_models, load_provider_config

class LLMState:
    chat_history = []
    
llm_state = LLMState()

def _build_agent_config(provider, model, temperature, max_tokens, custom_base_url='', custom_api_key='', agent_mode=True, streaming=False):
    return load_provider_config(
        provider=provider, model=model, temperature=temperature, max_tokens=max_tokens,
        custom_base_url=custom_base_url, custom_api_key=custom_api_key, agent_mode=agent_mode, streaming=streaming
    )

providers = ['litellm', 'openai', 'deepseek', 'anthropic', 'minimax', 'groq', 'ollama', 'custom']

def layout():
    return html.Div([
        html.H3('🤖 LLM Assistant & NLP'),
        html.Hr(),
        
        dbc.Tabs([
            dbc.Tab(label='Chat Assistant', tab_id='tab-chat'),
            dbc.Tab(label='Central Bank NLP', tab_id='tab-nlp')
        ], id='llm-tabs', active_tab='tab-chat'),

        html.Div([
            html.H5('Chat Settings'),
            dbc.Row([
                dbc.Col([html.Label('Provider'), dcc.Dropdown(id='llm-provider', options=[{'label': p, 'value': p} for p in providers], value='openai', className='text-dark')], md=4),
                dbc.Col([html.Label('Model (optional)'), dbc.Input(id='llm-model', value='', type='text')], md=4),
                dbc.Col([html.Label('Temperature'), dcc.Slider(id='llm-temp', min=0.0, max=1.5, value=0.3, step=0.05)], md=4)
            ], className='mb-3'),
            dbc.Row([
                dbc.Col([html.Label('Max Tokens'), dbc.Input(id='llm-max-tokens', type='number', min=128, max=8192, step=128, value=2048)], md=4)
            ], className='mb-4'),
            html.Div(id='llm-chat-display', style={'height': '400px', 'overflowY': 'scroll', 'padding': '10px', 'border': '1px solid #444', 'borderRadius': '5px'}),
            dbc.Row([
                dbc.Col([dbc.Input(id='llm-chat-input', placeholder='Enter your message...', type='text')], width=9),
                dbc.Col([dbc.Button('Send', id='llm-send-btn', color='primary', className='w-100')], width=1),
                dbc.Col([dbc.Button('Clear Chat', id='llm-clear-chat-btn', color='danger', className='w-100')], width=2)
            ], className='mt-3')
        ], id='llm-chat-container'),

        html.Div(id='llm-nlp-container', style={'display': 'none'})
    ])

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
            events_table = dash_table.DataTable(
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
    Output('llm-chat-display', 'children'),
    [Input('llm-send-btn', 'n_clicks'), Input('llm-clear-chat-btn', 'n_clicks')],
    [State('llm-provider', 'value'), State('llm-model', 'value'), State('llm-temp', 'value'),
     State('llm-chat-input', 'value'), State('llm-max-tokens', 'value')],
    prevent_initial_call=False
)
def handle_llm_chat(send_clicks, clear_clicks, provider, model, temp, chat_input, max_tokens):
    ctx = callback_context
    triggered_id = ctx.triggered[0]['prop_id'].split('.')[0] if ctx.triggered else None

    if triggered_id == 'llm-clear-chat-btn':
        llm_state.chat_history = []
    elif triggered_id == 'llm-send-btn' and chat_input:
        llm_state.chat_history.append({'role': 'user', 'content': chat_input})
        try:
            config = _build_agent_config(
                provider=provider or 'openai', model=model or '', temperature=float(temp or 0.3), max_tokens=int(max_tokens or 2048), streaming=False
            )
            if not config.api_key and (provider or 'openai') not in ('ollama', 'custom'):
                llm_state.chat_history.append({'role': 'assistant', 'content': f'⚠️ No API key found in environment for {provider}. Set API key to enable live LLM responses.'})
            else:
                messages = build_messages(llm_state.chat_history[:-1] + [{'role': 'user', 'content': chat_input}], config)
                text, _ = run_agent(messages, config)
                llm_state.chat_history.append({'role': 'assistant', 'content': text})
        except Exception as e:
            llm_state.chat_history.append({'role': 'assistant', 'content': f'LLM error: {e}'})

    chat_display = []
    for msg in llm_state.chat_history:
        if msg['role'] == 'user':
            chat_display.append(dbc.Alert(msg['content'], color='primary', className='ms-auto', style={'width': '75%', 'textAlign': 'right'}))
        else:
            chat_display.append(dbc.Alert(dcc.Markdown(msg['content']), color='secondary', className='me-auto', style={'width': '90%', 'textAlign': 'left'}))

    return chat_display
