import dash
from dash import html, dcc, Input, Output, State, callback
import dash_bootstrap_components as dbc
import os
import datetime

def layout():
    return dbc.Container([
        html.H2("📓 Obsidian Vault Exporter", className="mb-4 text-primary"),
        html.P("Export generated research, AI run cards, and trade ideas into your local Obsidian Markdown vault.", className="lead text-muted"),
        
        dbc.Card([
            dbc.CardBody([
                dbc.Form([
                    dbc.Row([
                        dbc.Col([
                            dbc.Label("Vault Path (Local)"),
                            dbc.Input(id="obs-path", type="text", placeholder="e.g. C:/Users/carso/Documents/Obsidian Vault/Pikachu/")
                        ], width=8),
                    ], className="mb-3"),
                    
                    dbc.Row([
                        dbc.Col([
                            dbc.Checklist(
                                options=[
                                    {"label": " AI Run Cards (Market Data)", "value": 1},
                                    {"label": " Active Trade Logs", "value": 2},
                                    {"label": " NLP Sentiment Summaries (Signals)", "value": 3},
                                ],
                                value=[1, 2],
                                id="obs-checklist",
                                inline=True
                            )
                        ])
                    ], className="mb-4"),
                    
                    dbc.Button("Run Export to Obsidian", id="obs-export-btn", color="success")
                ])
            ])
        ]),
        
        dcc.Loading(html.Div(id="obs-output", className="mt-4"))
    ], fluid=True, className="mt-4")


from src.data import dao

@callback(
    Output("obs-output", "children"),
    Input("obs-export-btn", "n_clicks"),
    State("obs-path", "value"),
    State("obs-checklist", "value"),
    prevent_initial_call=False
)
def export_obsidian(n_clicks, path, checks):
    if not path:
        return dbc.Alert("Vault path required.", color="danger")
        
    try:
        os.makedirs(path, exist_ok=True)
        now_str = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        
        files_created = []
        
        if 1 in checks:
            fn = os.path.join(path, f"AI_Run_Card_{now_str}.md")
            carry_df = dao.datasets.load("analytics.fx_carry.latest").require_usable()
            carry_md = carry_df.to_markdown() if not carry_df.empty else "No carry data available."
            with open(fn, "w", encoding="utf-8") as f:
                f.write(f"---\ntitle: AI Run Card\ndate: {datetime.datetime.now().isoformat()}\ntags: [ai, run_card, market_data]\n---\n\n# AI Run Card\nExported from Dash at {datetime.datetime.now().isoformat()}.\n\n## Latest FX Carry\n{carry_md}\n")
            files_created.append("AI_Run_Card")
            
        if 2 in checks:
            fn = os.path.join(path, f"Active_Trade_Logs_{now_str}.md")
            trades_df = dao.trading.positions().require_usable()
            trades_md = trades_df.to_markdown() if not trades_df.empty else "No active trades."
            with open(fn, "w", encoding="utf-8") as f:
                f.write(f"---\ntitle: Active Trade Logs\ndate: {datetime.datetime.now().isoformat()}\ntags: [trades, logs]\n---\n\n# Active Trade Logs\nExported from Dash at {datetime.datetime.now().isoformat()}.\n\n{trades_md}\n")
            files_created.append("Active_Trade_Logs")
            
        if 3 in checks:
            fn = os.path.join(path, f"NLP_Sentiment_{now_str}.md")
            signal_df = dao.datasets.load(
                "analytics.fx_signals.recent",
                filters={"limit": 20},
            ).require_usable()
            signal_md = signal_df.to_markdown() if not signal_df.empty else "No signals available."
            with open(fn, "w", encoding="utf-8") as f:
                f.write(f"---\ntitle: NLP Sentiment & Signals\ndate: {datetime.datetime.now().isoformat()}\ntags: [nlp, sentiment, signals]\n---\n\n# NLP Sentiment\nExported from Dash at {datetime.datetime.now().isoformat()}.\n\n## Latest Signal Log\n{signal_md}\n")
            files_created.append("NLP_Sentiment")
            
        return dbc.Alert([
            html.H4("Export Complete", className="alert-heading"),
            html.P(f"Successfully generated {len(files_created)} Markdown file(s) ({', '.join(files_created)}) and saved them to {path}.")
        ], color="success")
    except Exception as e:
        return dbc.Alert(f"Export failed: {e}", color="danger")
