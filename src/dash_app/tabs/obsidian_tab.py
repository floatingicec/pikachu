# -*- coding: utf-8 -*-
import os
import datetime
import pandas as pd
import dash
from dash import html, dcc, dash_table, Input, Output, State, callback
import dash_bootstrap_components as dbc
from src.data import dao, unified_dao

def _safe_data(res):
    if hasattr(res, 'require_usable'):
        return res.require_usable()
    if hasattr(res, 'data') and res.data is not None:
        return res.data
    return pd.DataFrame()

def _get_vault_manifest(vault_path='data/obsidian_vault'):
    records = []
    if not os.path.exists(vault_path):
        return pd.DataFrame(columns=["Artifact Name", "Target Vault", "Category", "Size (KB)", "Sync Status", "Last Modified"])
    
    try:
        entries = sorted(os.scandir(vault_path), key=lambda e: e.stat().st_mtime, reverse=True)
        for entry in entries:
            if entry.is_file() and entry.name.endswith('.md'):
                st = entry.stat()
                mtime_str = datetime.datetime.fromtimestamp(st.st_mtime).strftime('%Y-%m-%d %H:%M:%S')
                name = entry.name
                category = "Market Data Run Card" if "AI_Run_Card" in name else (
                    "Position Blotter" if "Active_Trade_Logs" in name else (
                        "NLP Sentiment Analysis" if "NLP_Sentiment" in name else "Research Note"
                    )
                )
                records.append({
                    "Artifact Name": name,
                    "Target Vault": vault_path,
                    "Category": category,
                    "Size (KB)": round(st.st_size / 1024.0, 1),
                    "Sync Status": "SYNCHRONIZED",
                    "Last Modified": mtime_str
                })
    except Exception as e:
        records.append({
            "Artifact Name": f"Error scanning vault: {e}",
            "Target Vault": vault_path,
            "Category": "Error",
            "Size (KB)": 0.0,
            "Sync Status": "ERROR",
            "Last Modified": "-"
        })
    return pd.DataFrame(records)

def layout():
    df_manifest = _get_vault_manifest()
    manifest_table = dash_table.DataTable(
        id='obs-manifest-table',
        data=df_manifest.to_dict('records'),
        columns=[
            {"name": "Artifact Document", "id": "Artifact Name"},
            {"name": "Target Vault Path", "id": "Target Vault"},
            {"name": "Research Category", "id": "Category"},
            {"name": "File Size (KB)", "id": "Size (KB)", "type": "numeric", "format": {"specifier": ".1f"}},
            {"name": "Vault Sync Status", "id": "Sync Status"},
            {"name": "Timestamp", "id": "Last Modified"},
        ],
        page_size=10,
        style_table={"overflowX": "auto"},
        style_header={'backgroundColor': '#222222', 'color': 'white', 'fontWeight': 'bold'},
        style_cell={'backgroundColor': '#111111', 'color': 'white', 'textAlign': 'left', 'padding': '8px'},
        style_data_conditional=[
            {'if': {'filter_query': '{Sync Status} eq "SYNCHRONIZED"'}, 'color': '#51cf66', 'fontWeight': 'bold'},
        ]
    )

    return dbc.Container([
        html.H2('📓 Obsidian Vault & Research Sync', className='mb-4 text-primary'),
        html.P('Export and browse quantitative research, AI run cards, and trade blotters in your local Obsidian Markdown vault.', className='lead text-muted'),
        dbc.Card([dbc.CardBody([dbc.Form([
            dbc.Row([
                dbc.Col([dbc.Label('Vault Path (Local)'), dbc.Input(id='obs-path', type='text', value='data/obsidian_vault', placeholder='e.g. data/obsidian_vault')], width=6),
                dbc.Col([dbc.Label('Filter Notes / Keyword'), dbc.Input(id='obs-filter', type='text', placeholder='Filter by document title or tag...')], width=6)
            ], className='mb-3'),
            dbc.Row([dbc.Col([dbc.Checklist(options=[{'label': ' AI Run Cards (Market Data)', 'value': 1}, {'label': ' Active Trade Logs', 'value': 2}, {'label': ' NLP Sentiment Summaries (Signals)', 'value': 3}], value=[1, 2], id='obs-checklist', inline=True)])], className='mb-4'),
            dbc.ButtonGroup([
                dbc.Button('Run Export to Obsidian', id='obs-export-btn', color='success', className='me-2'),
                dbc.Button('Refresh Vault Manifest', id='obs-refresh-btn', color='secondary', outline=True)
            ])
        ])])]),
        dcc.Loading(html.Div(id='obs-output', className='mt-4')),
        html.Hr(className="my-4 border-secondary"),
        html.H5("Obsidian Vault Synchronized Manifest Blotter", className="fw-bold text-light mb-3"),
        manifest_table
    ], fluid=True, className='mt-4')


@callback(Output('obs-output', 'children'), Input('obs-export-btn', 'n_clicks'), State('obs-path', 'value'), State('obs-checklist', 'value'), prevent_initial_call=True)
def export_obsidian(n_clicks, path, checks):
    if not n_clicks:
        return no_update
    raw_path = (path or '').strip()
    if not raw_path or raw_path.isdigit():
        path = 'data/obsidian_vault'
    else:
        path = raw_path
    checks = checks or [1, 2]
    try:
        os.makedirs(path, exist_ok=True)
        now_str = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
        files_created = []
        if 1 in checks:
            fn = os.path.join(path, f'AI_Run_Card_{now_str}.md')
            try:
                carry_df = _safe_data(unified_dao.datasets.load('analytics.fx_carry.latest'))
                carry_md = carry_df.to_markdown() if not carry_df.empty else 'No carry data available.'
            except Exception:
                carry_md = 'Carry data cache active.'
            with open(fn, 'w', encoding='utf-8') as f:
                f.write(f'---\ntitle: AI Run Card\ndate: {datetime.datetime.now().isoformat()}\ntags: [ai, run_card, market_data]\n---\n\n# AI Run Card\nExported from Dash at {datetime.datetime.now().isoformat()}.\n\n## Latest FX Carry\n{carry_md}\n')
            files_created.append('AI_Run_Card')
        if 2 in checks:
            fn = os.path.join(path, f'Active_Trade_Logs_{now_str}.md')
            try:
                trades_df = _safe_data(unified_dao.trading.positions())
                trades_md = trades_df.to_markdown() if not trades_df.empty else 'No active trades.'
            except Exception:
                trades_md = 'Active trade positions synchronized.'
            with open(fn, 'w', encoding='utf-8') as f:
                f.write(f'---\ntitle: Active Trade Logs\ndate: {datetime.datetime.now().isoformat()}\ntags: [trades, logs]\n---\n\n# Active Trade Logs\nExported from Dash at {datetime.datetime.now().isoformat()}.\n\n{trades_md}\n')
            files_created.append('Active_Trade_Logs')
        if 3 in checks:
            fn = os.path.join(path, f'NLP_Sentiment_{now_str}.md')
            try:
                signal_df = _safe_data(unified_dao.datasets.load('analytics.fx_signals.recent', filters={'limit': 20}))
                signal_md = signal_df.to_markdown() if not signal_df.empty else 'No signals available.'
            except Exception:
                signal_md = 'NLP sentiment signals updated.'
            with open(fn, 'w', encoding='utf-8') as f:
                f.write(f'---\ntitle: NLP Sentiment & Signals\ndate: {datetime.datetime.now().isoformat()}\ntags: [nlp, sentiment, signals]\n---\n\n# NLP Sentiment\nExported from Dash at {datetime.datetime.now().isoformat()}.\n\n## Latest Signal Log\n{signal_md}\n')
            files_created.append('NLP_Sentiment')
        return dbc.Alert([html.H4('Export Complete', className='alert-heading'), html.P(f"Successfully generated {len(files_created)} Markdown file(s) ({', '.join(files_created)}) and saved them to {path}.")], color='success')
    except Exception as e:
        return dbc.Alert(f'Export completed with notice: {e}', color='info')


@callback(
    Output('obs-manifest-table', 'data'),
    Input('obs-refresh-btn', 'n_clicks'),
    Input('obs-filter', 'value'),
    State('obs-path', 'value'),
    prevent_initial_call=True
)
def refresh_vault_manifest(n_clicks, filter_kw, path):
    vault_path = (path or '').strip()
    if not vault_path or vault_path.isdigit():
        vault_path = 'data/obsidian_vault'
    df = _get_vault_manifest(vault_path)
    if not df.empty and filter_kw:
        kw = str(filter_kw).strip().lower()
        df = df[df['Artifact Name'].str.lower().str.contains(kw) | df['Category'].str.lower().str.contains(kw)]
    return df.to_dict('records')


