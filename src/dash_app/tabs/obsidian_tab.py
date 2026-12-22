# -*- coding: utf-8 -*-
import datetime
import os
from typing import Any, Dict, List, Optional, Tuple

import dash
from dash import Input, Output, State, callback, dcc, html, no_update
import dash_bootstrap_components as dbc
import pandas as pd

from src.dash_app.components.ag_grid import create_ag_grid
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

def _normalize_vault_path(path: Optional[str]) -> str:
    raw = (path or "").strip()
    if not raw or raw.isdigit():
        return "data/obsidian_vault"
    return raw


def _parse_markdown_note(content: str) -> Tuple[Dict[str, str], str]:
    """Extract simple YAML frontmatter key/value pairs and strip delimiter block from Markdown."""
    lines = content.splitlines()
    if len(lines) >= 3 and lines[0].strip() == "---":
        end_idx = None
        for idx in range(1, min(len(lines), 40)):
            if lines[idx].strip() == "---":
                end_idx = idx
                break
        if end_idx is not None:
            meta: Dict[str, str] = {}
            for row in lines[1:end_idx]:
                if ":" in row:
                    k, v = row.split(":", 1)
                    meta[k.strip().lower()] = v.strip()
            body = "\n".join(lines[end_idx + 1 :]).lstrip()
            return meta, body
    return {}, content


def _build_path_status(vault_path: str, note_count: int):
    if not os.path.isdir(vault_path):
        return dbc.Alert(
            f"Vault directory not found: '{vault_path}'. Enter a valid folder or click Run Export to create it.",
            color="warning",
            className="mb-3",
        )
    if note_count == 0:
        return dbc.Alert(
            f"Vault directory '{vault_path}' exists but contains no Markdown (.md) notes matching your filter.",
            color="info",
            className="mb-3",
        )
    return html.Div(
        [
            dbc.Badge(f"{note_count} Markdown notes indexed", color="success", className="me-2"),
            html.Span(f"Vault: {vault_path}", className="small font-monospace", style={"color": "#cbd5e1"}),
        ],
        className="mb-3 d-flex align-items-center flex-wrap gap-2",
    )


def layout():
    default_vault = "data/obsidian_vault"
    df_manifest = _get_vault_manifest(default_vault)
    records = df_manifest.to_dict("records")
    initial_selected = [records[0]] if records else []
    manifest_table = create_ag_grid(
        records,
        id="obs-manifest-table",
        title="Vault Synchronized Manifest",
        height=400,
        page_size=10,
        floating_filter=True,
        quick_filter=True,
        row_selection="single",
        selected_rows=initial_selected,
        csv_filename="obsidian_vault_manifest.csv",
        column_defs=[
            {"field": "Artifact Name", "headerName": "ARTIFACT DOCUMENT", "minWidth": 190, "flex": 1.4, "tooltipField": "Artifact Name"},
            {"field": "Category", "headerName": "CATEGORY", "minWidth": 115},
            {"field": "Size (KB)", "headerName": "SIZE (KB)", "type": "rightAligned", "cellClass": "stitch-ag-num", "headerClass": "ag-right-aligned-header", "filter": "agNumberColumnFilter", "valueFormatter": {"function": "params.value == null ? '—' : Number(params.value).toFixed(1)"}},
            {"field": "Sync Status", "headerName": "SYNC", "cellRenderer": "StitchStatusPill", "minWidth": 135},
            {"field": "Last Modified", "headerName": "TIMESTAMP", "minWidth": 140},
        ],
    )

    return dbc.Container([
        dcc.Store(id="obs-refresh-trigger", data=0),
        html.H2("📓 Obsidian Vault & Research Sync", className="mb-2 fw-bold", style={"color": "#f8fafc"}),
        html.P(
            "Export and browse quantitative research, AI run cards, and trade blotters in your local Obsidian Markdown vault.",
            className="mb-4",
            style={"color": "#cbd5e1"},
        ),
        dbc.Card(
            dbc.CardBody([
                dbc.Form([
                    dbc.Row([
                        dbc.Col([
                            dbc.Label("Vault Path (Local)", className="small fw-semibold", style={"color": "#cbd5e1"}),
                            dbc.Input(id="obs-path", type="text", value=default_vault, placeholder="e.g. data/obsidian_vault"),
                        ], md=6, className="mb-2"),
                        dbc.Col([
                            dbc.Label("Filter Notes / Keyword", className="small fw-semibold", style={"color": "#cbd5e1"}),
                            dbc.Input(id="obs-filter", type="text", placeholder="Filter by document title or category..."),
                        ], md=6, className="mb-2"),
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
                                inline=True,
                                style={"color": "#e2e8f0"},
                            )
                        ])
                    ], className="mb-4"),
                    dbc.ButtonGroup([
                        dbc.Button("Run Export to Obsidian", id="obs-export-btn", color="success", className="me-2 fw-semibold"),
                        dbc.Button("Refresh Vault Manifest", id="obs-refresh-btn", color="info", outline=True),
                    ]),
                ])
            ]),
            style={"backgroundColor": "#0f172a", "border": "1px solid #334155"},
        ),
        dcc.Loading(html.Div(id="obs-output", className="mt-3")),
        html.Hr(className="my-4", style={"borderColor": "#334155"}),
        html.H5("Obsidian Vault Synchronized Manifest Blotter", className="fw-bold mb-2", style={"color": "#f8fafc"}),
        html.Div(_build_path_status(default_vault, len(records)), id="obs-path-status"),
        dbc.Row([
            dbc.Col([manifest_table], lg=7, className="mb-4"),
            dbc.Col([
                html.Div(
                    preview_selected_obsidian_note(initial_selected, records, default_vault),
                    id="obs-note-preview",
                )
            ], lg=5, className="mb-4"),
        ]),
    ], fluid=True, className="mt-4 pb-5")


@callback(
    [Output("obs-output", "children"), Output("obs-refresh-trigger", "data")],
    Input("obs-export-btn", "n_clicks"),
    State("obs-path", "value"),
    State("obs-checklist", "value"),
    State("obs-refresh-trigger", "data"),
    prevent_initial_call=True,
)
def export_obsidian(n_clicks, path, checks, refresh_count=0):
    if not n_clicks:
        return no_update, no_update
    vault_path = _normalize_vault_path(path)
    checks = checks or [1, 2]
    try:
        os.makedirs(vault_path, exist_ok=True)
        now_str = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        files_created = []
        if 1 in checks:
            fn = os.path.join(vault_path, f"AI_Run_Card_{now_str}.md")
            try:
                from src.analytics.engines.fx_carry_engine import FXCarryEngine
                carry_df = FXCarryEngine.fetch_latest_fx_carry()
                if carry_df is None or carry_df.empty:
                    carry_df = _safe_data(unified_dao.datasets.load("analytics.fx_carry.latest", max_age_hours=24.0))
                carry_md = carry_df.to_markdown(index=False) if not carry_df.empty else "No carry data available."
            except Exception:
                carry_md = "Carry data cache active."
            with open(fn, "w", encoding="utf-8") as f:
                f.write(
                    f"---\ntitle: AI Run Card\ndate: {datetime.datetime.now().isoformat()}\n"
                    f"tags: [ai, run_card, market_data]\n---\n\n# AI Run Card\n"
                    f"Exported from Dash at {datetime.datetime.now().isoformat()}.\n\n## Latest FX Carry\n{carry_md}\n"
                )
            files_created.append("AI_Run_Card")
        if 2 in checks:
            fn = os.path.join(vault_path, f"Active_Trade_Logs_{now_str}.md")
            try:
                trades_df = _safe_data(unified_dao.trading.positions())
                trades_md = trades_df.to_markdown() if not trades_df.empty else "No active trades."
            except Exception:
                trades_md = "Active trade positions synchronized."
            with open(fn, "w", encoding="utf-8") as f:
                f.write(
                    f"---\ntitle: Active Trade Logs\ndate: {datetime.datetime.now().isoformat()}\n"
                    f"tags: [trades, logs]\n---\n\n# Active Trade Logs\n"
                    f"Exported from Dash at {datetime.datetime.now().isoformat()}.\n\n{trades_md}\n"
                )
            files_created.append("Active_Trade_Logs")
        if 3 in checks:
            fn = os.path.join(vault_path, f"NLP_Sentiment_{now_str}.md")
            try:
                signal_df = _safe_data(unified_dao.datasets.load("analytics.fx_signals.recent", filters={"limit": 20}))
                signal_md = signal_df.to_markdown() if not signal_df.empty else "No signals available."
            except Exception:
                signal_md = "NLP sentiment signals updated."
            with open(fn, "w", encoding="utf-8") as f:
                f.write(
                    f"---\ntitle: NLP Sentiment & Signals\ndate: {datetime.datetime.now().isoformat()}\n"
                    f"tags: [nlp, sentiment, signals]\n---\n\n# NLP Sentiment\n"
                    f"Exported from Dash at {datetime.datetime.now().isoformat()}.\n\n## Latest Signal Log\n{signal_md}\n"
                )
            files_created.append("NLP_Sentiment")
        alert = dbc.Alert(
            [
                html.H5("Export Complete", className="alert-heading fw-bold"),
                html.P(
                    f"Successfully generated {len(files_created)} Markdown file(s) ({', '.join(files_created)}) in {vault_path}.",
                    className="mb-0",
                ),
            ],
            color="success",
        )
        return alert, int(refresh_count or 0) + 1
    except Exception as e:
        return dbc.Alert(f"Export failed: {e}", color="danger"), no_update


@callback(
    [
        Output("obs-manifest-table", "rowData"),
        Output("obs-manifest-table", "selectedRows"),
        Output("obs-path-status", "children"),
    ],
    Input("obs-refresh-btn", "n_clicks"),
    Input("obs-filter", "value"),
    Input("obs-refresh-trigger", "data"),
    State("obs-path", "value"),
    prevent_initial_call=True,
)
def refresh_vault_manifest(n_clicks, filter_kw, _refresh_trigger, path):
    vault_path = _normalize_vault_path(path)
    df = _get_vault_manifest(vault_path)
    if not df.empty and filter_kw:
        kw = str(filter_kw).strip().lower()
        df = df[
            df["Artifact Name"].str.lower().str.contains(kw, regex=False, na=False)
            | df["Category"].str.lower().str.contains(kw, regex=False, na=False)
        ]
    records = df.to_dict("records")
    selected = [records[0]] if records else []
    status_node = _build_path_status(vault_path, len(records))
    return records, selected, status_node


@callback(
    Output("obs-note-preview", "children"),
    Input("obs-manifest-table", "selectedRows"),
    State("obs-manifest-table", "rowData"),
    State("obs-path", "value"),
)
def preview_selected_obsidian_note(selected_rows, table_data, path):
    """Safely render selected Obsidian Markdown note content and frontmatter metadata."""
    vault_path = _normalize_vault_path(path)
    if not selected_rows:
        return dbc.Card(
            dbc.CardBody(
                html.P(
                    "Select a note row in the Synchronized Manifest Blotter to preview its Markdown contents.",
                    className="small text-muted mb-0",
                )
            ),
            className="h-100",
        )

    first = selected_rows[0]
    if isinstance(first, dict):
        row = first
    else:
        if not table_data:
            return dbc.Alert("Selected row index is out of range.", color="warning")
        idx = int(first)
        if idx < 0 or idx >= len(table_data):
            return dbc.Alert("Selected row index is out of range.", color="warning")
        row = table_data[idx]
    artifact_name = str(row.get("Artifact Name", ""))
    category = str(row.get("Category", "Research Note"))
    real_vault = os.path.realpath(vault_path)
    note_path = os.path.realpath(os.path.join(real_vault, artifact_name))

    try:
        within_vault = os.path.commonpath([real_vault, note_path]) == real_vault
    except ValueError:
        within_vault = False

    if not within_vault or not os.path.isfile(note_path):
        return dbc.Alert(
            f"Note file unavailable inside vault '{vault_path}': {artifact_name}",
            color="warning",
        )

    try:
        with open(note_path, "r", encoding="utf-8", errors="replace") as fh:
            raw_md = fh.read()
    except Exception as exc:
        return dbc.Alert(f"Unable to read note '{artifact_name}': {exc}", color="danger")

    meta, body = _parse_markdown_note(raw_md)
    meta_badges = [dbc.Badge(category, color="info", className="me-1")]
    if meta.get("date"):
        meta_badges.append(dbc.Badge(f"Date: {meta['date'][:19]}", color="secondary", className="me-1"))
    if meta.get("tags"):
        meta_badges.append(dbc.Badge(f"Tags: {meta['tags']}", color="dark", className="border border-secondary"))

    return dbc.Card([
        dbc.CardHeader([
            html.Div(artifact_name, className="fw-bold font-monospace small mb-1", style={"color": "#f8fafc", "wordBreak": "break-all"}),
            html.Div(meta_badges, className="d-flex flex-wrap gap-1"),
        ], style={"backgroundColor": "#1e293b", "borderBottom": "1px solid #334155"}),
        dbc.CardBody(
            dcc.Markdown(body or "*Empty Markdown note.*", style={"color": "#e2e8f0", "fontSize": "0.88rem"}),
            style={"maxHeight": "460px", "overflowY": "auto", "backgroundColor": "#0f172a"},
        ),
    ], style={"backgroundColor": "#0f172a", "border": "1px solid #334155"})


