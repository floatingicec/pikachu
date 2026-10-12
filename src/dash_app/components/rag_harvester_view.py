"""
Institutional Research Harvester Fleet & Ingestion Tracing Component.
Provides:
1. Subtab 7: Research Harvester Fleet control center.
2. Portal Health Cards (JPMM, Citi Velocity, GS Marquee) showing Active/Expired/Unconfigured states.
3. 1-Click Bootstrap Login (Chrome / Edge), Run Fleet button, and Auto-Ingest switch.
4. Execution Waterfall & Job Trace Explorer showing timing breakdown across spans:
   (source_acquisition -> docling_parse -> schema_extraction -> trade_normalization -> vector_indexing -> sidecar_generation).
5. Recent Downloads & Ingestion Blotter backed by ManifestStore.
6. External Source Audit & Live Debug Console with filterable DataTable and JSON payload inspection modal.
"""

from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import threading
import time
from typing import Dict, List, Optional, Any

import dash
from dash import html, dcc, Input, Output, State, callback, dash_table, ctx, no_update
import dash_bootstrap_components as dbc
from dash_iconify import DashIconify

from src.rag.ingestion.portal_auth import PortalAuthManager, BrowserChannel
from src.rag.ingestion.harvest_manager import HarvestManager
from src.rag.tracing.tracer import RAGTracer
from src.rag.audit.audit_logger import ExternalSourceAuditLogger
from src.rag.ingestion.manifest_store import ManifestStore
from src.rag.ingestion.rules_engine import HarvesterRulesEngine

logger = logging.getLogger(__name__)

PORTALS = [
    {
        "id": "jpmm",
        "name": "J.P. Morgan Markets",
        "code": "JPMM",
        "icon": "carbon:finance",
        "url": "https://markets.jpmorgan.com/research",
    },
    {
        "id": "citi",
        "name": "Citi Velocity",
        "code": "Citi",
        "icon": "carbon:data-vis-4",
        "url": "https://citivelocity.com",
    },
    {
        "id": "gs",
        "name": "Goldman Sachs Marquee",
        "code": "GS",
        "icon": "carbon:analytics",
        "url": "https://marquee.gs.com/research",
    },
]

SPAN_DISPLAY_MAP = {
    "source_acquisition": ("Source Acquisition", "info"),
    "docling_parse": ("Docling Parse", "primary"),
    "document_parsing": ("Docling Parse", "primary"),
    "schema_extraction": ("Schema Extraction", "warning"),
    "trade_normalization": ("Trade Normalization", "success"),
    "vector_indexing": ("Vector Indexing", "danger"),
    "vector_embedding_indexing": ("Vector Indexing", "danger"),
    "sidecar_generation": ("Sidecar Generation", "secondary"),
}


# =============================================================================
# TOP-LEVEL VIEW BUILDER
# =============================================================================

def render_harvester_fleet_view() -> html.Div:
    """Builds the complete Subtab 7 Research Harvester Fleet layout."""
    return html.Div([
        # Header Controls & Toolbar
        dbc.Card([
            dbc.CardBody([
                dbc.Row([
                    dbc.Col([
                        html.H4([
                            DashIconify(icon="carbon:cloud-service-management", className="me-2 text-primary"),
                            "Research Harvester Fleet & Ingestion Tracing"
                        ], className="fw-bold mb-1"),
                        html.P(
                            "Multi-dealer automated research acquisition (JPMM, Citi Velocity, GS Marquee) "
                            "with waterfall execution telemetry, SHA-256 deduplication manifests, and audit logging.",
                            className="text-muted small mb-0"
                        ),
                    ], width=7),
                    dbc.Col([
                        html.Div([
                            # Browser Selector
                            html.Div([
                                html.Small("Browser Engine:", className="text-muted d-block mb-1 fw-semibold"),
                                dbc.RadioItems(
                                    id="harvester-browser-choice",
                                    options=[
                                        {"label": " Google Chrome (Primary)", "value": "chrome"},
                                        {"label": " Microsoft Edge (Fallback)", "value": "msedge"},
                                    ],
                                    value="chrome",
                                    inline=True,
                                    className="small text-light",
                                ),
                            ], className="me-3"),

                            # Auto-Ingest Toggle
                            html.Div([
                                html.Small("Ingestion:", className="text-muted d-block mb-1 fw-semibold"),
                                dbc.Switch(
                                    id="harvester-auto-ingest-toggle",
                                    label="Auto-Ingest into RAG",
                                    value=True,
                                    className="small text-light",
                                ),
                            ], className="me-3"),

                            # Action Buttons
                            html.Div([
                                dbc.Button(
                                    [DashIconify(icon="carbon:play-filled-alt", className="me-1"), "Run Harvester Fleet Now"],
                                    id="btn-run-harvester-fleet",
                                    color="success",
                                    className="fw-bold me-2 px-3 shadow-sm",
                                    size="sm",
                                ),
                                dbc.Button(
                                    [DashIconify(icon="carbon:renew", className="me-1"), "Refresh Fleet"],
                                    id="btn-refresh-harvester-status",
                                    color="secondary",
                                    outline=True,
                                    size="sm",
                                ),
                            ], className="d-flex align-items-end mt-2"),
                        ], className="d-flex flex-wrap justify-content-end align-items-center h-100"),
                    ], width=5),
                ], className="align-items-center"),
            ])
        ], className="border border-secondary border-opacity-25 bg-dark bg-opacity-25 shadow-sm mb-4"),

        # Execution Feedback Alert Banner
        html.Div(id="harvester-execution-status-banner", className="mb-3"),

        # Section 1: Portal Authentication & Health Cards
        html.Div([
            html.Div([
                html.H5([
                    DashIconify(icon="carbon:security", className="me-2 text-info"),
                    "Institutional Dealer Portal Authentication & Health"
                ], className="fw-semibold mb-1"),
                html.P(
                    "Real-time session status monitoring across Chromium browser storage states (config/browser_state/). "
                    "One-click bootstrap opens an interactive DOM window for manual multi-factor login capture.",
                    className="text-muted small mb-3"
                ),
            ]),
            html.Div(render_portal_health_cards(), id="harvester-health-cards-container"),
        ], className="mb-4"),

        # Section 2: Execution Waterfall & Job Trace Explorer
        html.Div([
            html.Div([
                html.H5([
                    DashIconify(icon="carbon:chart-waterfall", className="me-2 text-warning"),
                    "Execution Waterfall & Job Trace Explorer"
                ], className="fw-semibold mb-1"),
                html.P(
                    "End-to-end execution breakdown: source acquisition -> docling parse -> schema extraction "
                    "-> trade normalization -> vector indexing -> sidecar generation.",
                    className="text-muted small mb-3"
                ),
            ]),
            html.Div(render_waterfall_explorer(), id="harvester-waterfall-container"),
        ], className="mb-4"),

        # Section 3: Recent Downloads & Ingestion Blotter
        html.Div([
            html.Div([
                html.H5([
                    DashIconify(icon="carbon:document-blank", className="me-2 text-primary"),
                    "Recent Downloads & Ingestion Blotter"
                ], className="fw-semibold mb-1"),
                html.P(
                    "Persistent audit trail of all downloaded institutional research publications from ManifestStore "
                    "with SHA-256 content deduplication.",
                    className="text-muted small mb-3"
                ),
            ]),
            html.Div(render_manifest_blotter(), id="harvester-manifest-container"),
        ], className="mb-4"),

        # Section 4: External Source Audit & Live Debug Console
        html.Div([
            html.Div([
                html.H5([
                    DashIconify(icon="carbon:terminal", className="me-2 text-success"),
                    "External Source Audit & Live Debug Console"
                ], className="fw-semibold mb-1"),
                html.P(
                    "Comprehensive audit logs of external HTTP requests, Playwright browser automations, latencies, "
                    "and JSON payload inspection.",
                    className="text-muted small mb-3"
                ),
            ]),
            html.Div(render_audit_console(), id="harvester-audit-container"),
        ], className="mb-4"),

        # JSON Payload Inspection Modal
        render_audit_modal(),
        # Watchlist & Rules Editor Modal
        render_rules_modal(),
    ])


# =============================================================================
# SECTION 1: PORTAL HEALTH CARDS
# =============================================================================

def render_portal_health_cards(browser_label: str = "Chrome") -> dbc.Row:
    """Renders the 3 Dealer Portal Health cards (JPMM, Citi, GS)."""
    auth_mgr = PortalAuthManager()
    rules_engine = HarvesterRulesEngine()

    cards = []
    for p in PORTALS:
        pid = p["id"]
        pname = p["name"]
        pcode = p["code"]
        picon = p["icon"]

        status_info = auth_mgr.check_session_status(pid)
        status = status_info.get("status", "NOT_CONFIGURED")
        hours_rem = status_info.get("hours_remaining", 0.0)
        cookie_count = status_info.get("cookie_count", 0)
        last_mod = status_info.get("last_modified")

        if status == "ACTIVE":
            badge = dbc.Badge("🟢 Active", color="success", className="fs-6 px-2 py-1")
            hours_text = f"{hours_rem:.1f} hrs valid"
            hours_color = "text-success"
        elif status == "EXPIRED":
            badge = dbc.Badge("🔴 Expired", color="danger", className="fs-6 px-2 py-1")
            hours_text = "Expired"
            hours_color = "text-danger"
        else:
            badge = dbc.Badge("⚪ Unconfigured", color="secondary", className="fs-6 px-2 py-1")
            hours_text = "Not Configured"
            hours_color = "text-muted"

        pcfg = rules_engine.get_portal_config(pid)
        is_enabled = bool(pcfg and pcfg.enabled)
        lookback = pcfg.max_lookback_days if pcfg else 7
        max_dl = pcfg.max_downloads_per_run if pcfg else 20
        author_count = len(pcfg.author_watchlist) if pcfg else 0
        kw_count = len(pcfg.keyword_watchlist) if pcfg else 0
        pacing_min = getattr(pcfg, "min_download_interval_sec", 20.0) if pcfg else 20.0
        pacing_max = getattr(pcfg, "max_download_interval_sec", 120.0) if pcfg else 120.0

        last_sync_str = last_mod[:19].replace("T", " ") if last_mod else "Never"

        card = dbc.Col([
            dbc.Card([
                dbc.CardHeader([
                    html.Div([
                        html.Div([
                            DashIconify(icon=picon, className="me-2 text-info", width=22),
                            html.Span(pname, className="fw-bold text-light fs-5"),
                        ], className="d-flex align-items-center"),
                        badge,
                    ], className="d-flex justify-content-between align-items-center"),
                ], className="bg-dark bg-opacity-50 border-bottom border-secondary border-opacity-25 py-2"),

                dbc.CardBody([
                    # Key Metrics Row
                    html.Div([
                        html.Div([
                            html.Small("Session Remaining", className="text-muted d-block"),
                            html.Span(hours_text, className=f"fw-bold {hours_color}"),
                        ], className="p-2 border border-secondary border-opacity-25 rounded bg-dark bg-opacity-25 text-center flex-fill me-2"),
                        html.Div([
                            html.Small("Stored Cookies", className="text-muted d-block"),
                            html.Span(f"{cookie_count} cookies", className="fw-bold text-light"),
                        ], className="p-2 border border-secondary border-opacity-25 rounded bg-dark bg-opacity-25 text-center flex-fill me-2"),
                        html.Div([
                            html.Small("Rules Engine", className="text-muted d-block"),
                            dbc.Badge("Enabled" if is_enabled else "Disabled", color="info" if is_enabled else "secondary", className="mt-1"),
                        ], className="p-2 border border-secondary border-opacity-25 rounded bg-dark bg-opacity-25 text-center flex-fill"),
                    ], className="d-flex mb-3"),

                    # Rules & Watchlist Summary
                    html.Div([
                        html.Div([
                            DashIconify(icon="carbon:user-avatar", className="me-1 text-secondary"),
                            html.Span(f"Watchlist: {author_count} authors, {kw_count} keywords", className="text-muted"),
                        ], className="small mb-1"),
                        html.Div([
                            DashIconify(icon="carbon:calendar", className="me-1 text-secondary"),
                            html.Span(f"Lookback: {lookback} days | Max: {max_dl} docs/run", className="text-muted"),
                        ], className="small mb-1"),
                        html.Div([
                            DashIconify(icon="carbon:time", className="me-1 text-secondary"),
                            html.Span(f"Last sync: {last_sync_str}", className="text-muted font-monospace"),
                        ], className="small"),
                    ], className="mb-3 p-2 bg-dark bg-opacity-25 rounded border border-secondary border-opacity-25"),

                    # Human-like Download Pacing Control
                    html.Div([
                        html.Div([
                            html.Div([
                                DashIconify(icon="carbon:timer", className="me-1 text-warning"),
                                html.Span("Download Pacing:", className="fw-semibold small text-light"),
                            ], className="d-flex align-items-center mb-1"),
                            html.Div([
                                dbc.Input(
                                    id=f"card-pacing-min-{pid}",
                                    type="number",
                                    value=int(pacing_min),
                                    min=0,
                                    max=600,
                                    step=1,
                                    size="sm",
                                    style={"width": "62px", "display": "inline-block"},
                                    className="me-1 text-center font-monospace"
                                ),
                                html.Span("to", className="text-muted small me-1"),
                                dbc.Input(
                                    id=f"card-pacing-max-{pid}",
                                    type="number",
                                    value=int(pacing_max),
                                    min=1,
                                    max=600,
                                    step=1,
                                    size="sm",
                                    style={"width": "62px", "display": "inline-block"},
                                    className="me-1 text-center font-monospace"
                                ),
                                html.Span("sec", className="text-muted small me-2"),
                                dbc.Button(
                                    DashIconify(icon="carbon:save", width=14),
                                    id=f"btn-save-card-pacing-{pid}",
                                    color="secondary",
                                    outline=True,
                                    size="sm",
                                    className="p-1 px-2",
                                    title="Save pacing interval"
                                ),
                            ], className="d-flex align-items-center"),
                            html.Div(id=f"card-pacing-feedback-{pid}", className="small text-success mt-1"),
                        ], className="p-2 rounded bg-dark bg-opacity-25 border border-secondary border-opacity-25 mb-3"),
                    ]),

                    # Action Buttons
                    dbc.Button(
                        [DashIconify(icon="carbon:settings-adjust", className="me-1"), "Configure Rules & Watchlist"],
                        id=f"btn-config-{pid}",
                        color="info",
                        outline=True,
                        size="sm",
                        className="w-100 fw-semibold mb-2 shadow-sm",
                    ),
                    dbc.Button(
                        [DashIconify(icon="carbon:login", className="me-1"), f"Login: {pcode} ({browser_label})"],
                        id=f"btn-login-{pid}",
                        color="primary",
                        size="sm",
                        className="w-100 fw-semibold mb-2 shadow-sm",
                    ),
                    dbc.Button(
                        [DashIconify(icon="carbon:download", className="me-1"), f"Harvest {pcode}"],
                        id=f"btn-harvest-{pid}",
                        color="secondary",
                        outline=True,
                        size="sm",
                        className="w-100",
                    ),
                ], className="py-3"),
            ], className="h-100 border border-secondary border-opacity-25 bg-dark bg-opacity-25 shadow-sm")
        ], width=4, className="mb-3")

        cards.append(card)

    return dbc.Row(cards)


# =============================================================================
# SECTION 2: EXECUTION WATERFALL & TRACE EXPLORER
# =============================================================================

def render_waterfall_explorer() -> html.Div:
    """Renders the Execution Waterfall & Job Trace Explorer."""
    tracer = RAGTracer()
    traces = tracer.get_recent_traces(limit=10)

    if not traces:
        return dbc.Card([
            dbc.CardBody([
                html.Div([
                    DashIconify(icon="carbon:chart-waterfall", width=42, className="text-warning mb-2"),
                    html.H6("No Ingestion Traces Found", className="fw-bold text-light"),
                    html.P(
                        "Execution traces will automatically record here when Harvester Fleet runs or RAG ingestion pipeline executes. "
                        "Click 'Run Harvester Fleet Now' above to trigger an execution cycle.",
                        className="text-muted small mb-0"
                    ),
                ], className="text-center py-4"),
            ])
        ], className="border border-secondary border-opacity-25 bg-dark bg-opacity-25 shadow-sm")

    cards = []
    for tr in traces:
        trace_id = tr.get("trace_id", "")
        job_type = tr.get("job_type", "GENERAL")
        source = tr.get("source", "unknown").upper()
        status = tr.get("status", "UNKNOWN")
        duration_ms = tr.get("duration_ms", 0.0)
        start_time = tr.get("start_time", "")
        artifacts = tr.get("artifacts_created") or []

        spans = tracer.get_trace_spans(trace_id)

        # Status badge
        if status == "SUCCESS":
            status_badge = dbc.Badge("SUCCESS", color="success", className="px-2 py-1")
        elif status == "PARTIAL":
            status_badge = dbc.Badge("PARTIAL", color="warning", className="px-2 py-1 text-dark")
        else:
            status_badge = dbc.Badge("FAILED", color="danger", className="px-2 py-1")

        # Duration text
        duration_str = f"{duration_ms:.1f} ms" if duration_ms < 1000.0 else f"{duration_ms / 1000.0:.2f} s"
        start_str = start_time[:19].replace("T", " ") if start_time else ""

        # Progress multi-segment waterfall bar
        progress_segments = []
        pills = []
        total_time = max(duration_ms, 1.0)

        for s in spans:
            s_name = s.get("span_name", "step")
            s_dur = max(0.0, s.get("duration_ms", 0.0))
            s_status = s.get("status", "SUCCESS")
            pct = max(1.0, min(100.0, (s_dur / total_time) * 100.0))

            display_name, color = SPAN_DISPLAY_MAP.get(s_name, (s_name.replace("_", " ").title(), "secondary"))

            lbl = f"{s_dur:.0f}ms" if pct > 8.0 else ""
            progress_segments.append(
                dbc.Progress(
                    value=pct,
                    color=color,
                    label=lbl,
                    bar=True,
                    style={"fontSize": "0.75rem"},
                )
            )

            # Detail pill
            s_out = s.get("output_summary") or {}
            out_desc = []
            if "downloaded" in s_out:
                out_desc.append(f"dl: {s_out['downloaded']}")
            if "chunks" in s_out:
                out_desc.append(f"{s_out['chunks']} chunks")
            if "trades_extracted" in s_out:
                out_desc.append(f"{s_out['trades_extracted']} trades")
            if "normalized_trades_count" in s_out:
                out_desc.append(f"{s_out['normalized_trades_count']} norm trades")
            if "indexed_count" in s_out:
                out_desc.append(f"{s_out['indexed_count']} indexed")

            desc_text = f" ({', '.join(out_desc)})" if out_desc else ""

            pills.append(
                html.Div([
                    html.Span(f"{display_name}: ", className="text-light fw-semibold"),
                    dbc.Badge(f"{s_dur:.1f}ms", color=color, className="me-1"),
                    dbc.Badge(
                        "OK" if s_status == "SUCCESS" else s_status,
                        color="success" if s_status == "SUCCESS" else "danger",
                        className="me-1"
                    ),
                    html.Small(desc_text, className="text-muted") if desc_text else html.Span(),
                ], className="p-1 px-2 border border-secondary border-opacity-25 rounded bg-dark bg-opacity-50 small me-2 mb-2")
            )

        card = dbc.Card([
            dbc.CardHeader([
                html.Div([
                    html.Div([
                        DashIconify(icon="carbon:flow-stream", className="me-2 text-warning", width=18),
                        dbc.Badge(source, color="info", className="me-2"),
                        dbc.Badge(job_type, color="dark", className="border border-secondary me-2"),
                        html.Span(f"Trace: {trace_id[:16]}...", className="text-muted font-monospace small me-2"),
                        html.Small(f"Started: {start_str}", className="text-muted"),
                    ], className="d-flex align-items-center flex-wrap"),
                    html.Div([
                        dbc.Badge(duration_str, color="dark", className="border border-secondary fs-6 me-2"),
                        status_badge,
                    ], className="d-flex align-items-center"),
                ], className="d-flex justify-content-between align-items-center flex-wrap gap-2"),
            ], className="bg-dark bg-opacity-50 border-bottom border-secondary border-opacity-25 py-2"),

            dbc.CardBody([
                # Multi-segment horizontal waterfall
                html.Div([
                    dbc.Progress(progress_segments, style={"height": "22px"}, className="mb-2 shadow-sm")
                    if progress_segments else html.Div("No child spans recorded for this trace.", className="text-muted small mb-2"),
                ]),

                # Spans Pills Breakdown
                html.Div(pills, className="d-flex flex-wrap mt-2") if pills else html.Div(),

                # Created Artifacts
                html.Div([
                    html.Small("Artifacts: ", className="text-muted fw-bold me-1"),
                    html.Span([
                        dbc.Badge(Path(a).name, color="dark", className="border border-secondary text-info me-1 font-monospace")
                        for a in artifacts[:4]
                    ]),
                ], className="mt-2 small") if artifacts else html.Div(),
            ], className="py-2"),
        ], className="border border-secondary border-opacity-25 bg-dark bg-opacity-25 shadow-sm mb-3")

        cards.append(card)

    return html.Div(cards)


# =============================================================================
# SECTION 3: RECENT DOWNLOADS & INGESTION BLOTTER
# =============================================================================

def render_manifest_blotter() -> html.Div:
    """Renders the Recent Downloads & Ingestion Blotter backed by ManifestStore."""
    store = ManifestStore()
    reports = store.get_all_reports()

    if not reports:
        return dbc.Card([
            dbc.CardBody([
                html.Div([
                    DashIconify(icon="carbon:document-blank", width=42, className="text-primary mb-2"),
                    html.H6("No Ingestion Records in Manifest", className="fw-bold text-light"),
                    html.P(
                        "Reports acquired by harvesters will automatically populate this blotter with cryptographic SHA-256 signatures.",
                        className="text-muted small mb-0"
                    ),
                ], className="text-center py-4"),
            ])
        ], className="border border-secondary border-opacity-25 bg-dark bg-opacity-25 shadow-sm")

    # Format data for table
    table_rows = []
    for r in reversed(reports):
        sz = r.get("file_size")
        if sz is not None:
            sz_str = f"{sz / 1024:.1f} KB" if sz < 1024 * 1024 else f"{sz / (1024 * 1024):.2f} MB"
        else:
            sz_str = "N/A"

        dl_at = r.get("downloaded_at", "")
        dl_str = dl_at[:19].replace("T", " ") if dl_at else ""

        sha_short = (r.get("sha256") or "")[:12] + "..." if r.get("sha256") else ""

        table_rows.append({
            "Portal": r.get("portal", "").upper(),
            "Report ID": r.get("report_id", ""),
            "Title": r.get("title", ""),
            "Authors": ", ".join(r.get("authors") or []),
            "Pub Date": r.get("pub_date", ""),
            "Downloaded At": dl_str,
            "File Size": sz_str,
            "SHA-256": sha_short,
            "File": Path(r.get("file_path", "")).name,
        })

    return dash_table.DataTable(
        id="harvester-manifest-table",
        data=table_rows,
        columns=[{"name": col, "id": col} for col in table_rows[0].keys()] if table_rows else [],
        page_size=10,
        sort_action="native",
        filter_action="native",
        style_table={"overflowX": "auto"},
        style_cell={"padding": "10px", "fontSize": "13px", "textAlign": "left"},
        style_header={"backgroundColor": "#1e293b", "color": "#f8fafc", "fontWeight": "bold"},
        style_data={"backgroundColor": "#0f172a", "color": "#e2e8f0", "border": "1px solid #334155"},
        style_data_conditional=[
            {"if": {"column_id": "Portal", "filter_query": "{Portal} eq 'JPMM'"}, "color": "#60a5fa", "fontWeight": "bold"},
            {"if": {"column_id": "Portal", "filter_query": "{Portal} eq 'CITI'"}, "color": "#38bdf8", "fontWeight": "bold"},
            {"if": {"column_id": "Portal", "filter_query": "{Portal} eq 'GS'"}, "color": "#fbbf24", "fontWeight": "bold"},
        ],
    )


# =============================================================================
# SECTION 4: AUDIT CONSOLE & MODAL
# =============================================================================

def render_audit_console(source_filter: Optional[str] = None, status_filter: Optional[str] = None, action_filter: Optional[str] = None) -> html.Div:
    """Renders the External Source Audit & Live Debug Console."""
    audit_logger = ExternalSourceAuditLogger()
    src = None if source_filter in (None, "all") else source_filter
    st = None if status_filter in (None, "all") else status_filter
    act = None if action_filter in (None, "all") else action_filter

    events = audit_logger.get_recent_audit_logs(limit=50, source_id=src, status=st, action_type=act)

    # Format table data
    table_rows = []
    for ev in events:
        ts = ev.get("timestamp", "")
        ts_str = ts[:19].replace("T", " ") if ts else ""
        lat = ev.get("latency_ms", 0.0)
        lat_str = f"{lat:.1f}" if lat is not None else "0.0"

        artifacts = ev.get("artifacts_generated") or []
        art_count = f"{len(artifacts)} files" if artifacts else "None"

        table_rows.append({
            "Timestamp": ts_str,
            "Source": (ev.get("source_id") or "").upper(),
            "Action Type": ev.get("action_type", ""),
            "Status": ev.get("status", ""),
            "Latency (ms)": lat_str,
            "Endpoint / URL": (ev.get("endpoint_or_url") or "")[:45],
            "Artifacts": art_count,
            "Inspect": "🔍 View Payload",
            "Event ID": ev.get("event_id", ""),
        })

    filter_bar = dbc.Row([
        dbc.Col([
            html.Small("Filter by Dealer Portal:", className="text-muted d-block mb-1"),
            dbc.Select(
                id="audit-filter-source",
                options=[
                    {"label": "All Portals", "value": "all"},
                    {"label": "J.P. Morgan Markets (JPMM)", "value": "jpmm"},
                    {"label": "Citi Velocity (CITI)", "value": "citi"},
                    {"label": "Goldman Sachs Marquee (GS)", "value": "gs"},
                ],
                value=source_filter or "all",
                size="sm",
            ),
        ], width=4),
        dbc.Col([
            html.Small("Filter by Status:", className="text-muted d-block mb-1"),
            dbc.Select(
                id="audit-filter-status",
                options=[
                    {"label": "All Statuses", "value": "all"},
                    {"label": "SUCCESS", "value": "SUCCESS"},
                    {"label": "FAILURE / FAILED", "value": "FAILED"},
                    {"label": "ABSTAIN", "value": "ABSTAIN"},
                    {"label": "TIMEOUT", "value": "TIMEOUT"},
                ],
                value=status_filter or "all",
                size="sm",
            ),
        ], width=4),
        dbc.Col([
            html.Small("Filter by Action Type:", className="text-muted d-block mb-1"),
            dbc.Select(
                id="audit-filter-action",
                options=[
                    {"label": "All Action Types", "value": "all"},
                    {"label": "INTERACTIVE_LOGIN", "value": "INTERACTIVE_LOGIN"},
                    {"label": "HARVEST", "value": "HARVEST"},
                    {"label": "NAVIGATE", "value": "NAVIGATE"},
                    {"label": "HTTP_REQUEST", "value": "HTTP_REQUEST"},
                    {"label": "BROWSER_AUTOMATION", "value": "BROWSER_AUTOMATION"},
                ],
                value=action_filter or "all",
                size="sm",
            ),
        ], width=4),
    ], className="mb-3")

    table = dash_table.DataTable(
        id="harvester-audit-table",
        data=table_rows,
        columns=[
            {"name": col, "id": col} for col in [
                "Timestamp", "Source", "Action Type", "Status",
                "Latency (ms)", "Endpoint / URL", "Artifacts", "Inspect", "Event ID"
            ]
        ],
        page_size=10,
        sort_action="native",
        style_table={"overflowX": "auto"},
        style_cell={"padding": "10px", "fontSize": "13px", "textAlign": "left"},
        style_header={"backgroundColor": "#1e293b", "color": "#f8fafc", "fontWeight": "bold"},
        style_data={"backgroundColor": "#0f172a", "color": "#e2e8f0", "border": "1px solid #334155", "cursor": "pointer"},
        style_data_conditional=[
            {"if": {"column_id": "Status", "filter_query": "{Status} eq 'SUCCESS'"}, "color": "#4ade80", "fontWeight": "bold"},
            {"if": {"column_id": "Status", "filter_query": "{Status} eq 'FAILURE' || {Status} eq 'FAILED'"}, "color": "#f87171", "fontWeight": "bold"},
            {"if": {"column_id": "Status", "filter_query": "{Status} eq 'ABSTAIN'"}, "color": "#fbbf24", "fontWeight": "bold"},
            {"if": {"column_id": "Inspect"}, "color": "#38bdf8", "fontWeight": "bold", "textDecoration": "underline"},
        ],
    )

    return html.Div([
        filter_bar,
        table,
    ])


def render_audit_modal() -> dbc.Modal:
    """Renders the JSON Payload Inspection Modal."""
    return dbc.Modal([
        dbc.ModalHeader(
            dbc.ModalTitle([
                DashIconify(icon="carbon:terminal", className="me-2 text-info"),
                "External Source Audit Event Inspector"
            ]),
            close_button=True,
            className="bg-dark text-light border-bottom border-secondary border-opacity-25"
        ),
        dbc.ModalBody(
            id="harvester-audit-modal-body",
            className="bg-dark text-light",
            style={"maxHeight": "70vh", "overflowY": "auto"}
        ),
        dbc.ModalFooter(
            dbc.Button("Close", id="btn-close-audit-modal", color="secondary", className="ms-auto"),
            className="bg-dark border-top border-secondary border-opacity-25"
        ),
    ], id="harvester-audit-modal", is_open=False, size="lg")


def render_rules_modal() -> dbc.Modal:
    """Renders the Watchlist & Rules Editor modal dialog for dealer research portals."""
    return dbc.Modal([
        dbc.ModalHeader([
            dbc.ModalTitle([
                DashIconify(icon="carbon:settings-adjust", className="me-2 text-info"),
                html.Span(id="modal-rules-title", children="Configure Rules & Watchlist")
            ]),
        ], close_button=True, className="bg-dark text-light border-bottom border-secondary border-opacity-25"),
        dbc.ModalBody([
            dcc.Store(id="modal-rules-portal-id", data=""),
            html.Div(id="modal-rules-feedback-banner", className="mb-3"),

            dbc.Switch(
                id="modal-rules-enabled",
                label="Enable this Portal in Harvester Fleet",
                value=True,
                className="fw-semibold text-light mb-3"
            ),

            html.Div([
                html.Label([
                    DashIconify(icon="carbon:user-avatar", className="me-1 text-info"),
                    "Monitored Strategists (Author Watchlist):"
                ], className="fw-semibold text-light small mb-1"),
                html.Small("Select strategists from the dropdown or click × on pills to remove.", className="text-muted d-block mb-1"),
                dcc.Dropdown(
                    id="modal-rules-authors",
                    multi=True,
                    searchable=True,
                    clearable=True,
                    options=[],
                    value=[],
                    placeholder="Select or remove monitored strategists...",
                    className="dash-dropdown-dark mb-2",
                    style={"color": "#000"}
                ),
                dbc.InputGroup([
                    dbc.Input(
                        id="modal-rules-add-author-input",
                        placeholder="Add new strategist name (e.g. Marko Kolanovic)...",
                        size="sm",
                    ),
                    dbc.Button(
                        [DashIconify(icon="carbon:add", className="me-1"), "Add Author"],
                        id="btn-add-author",
                        color="secondary",
                        outline=True,
                        size="sm",
                    ),
                ], size="sm", className="mb-3"),
            ]),

            html.Div([
                html.Label([
                    DashIconify(icon="carbon:tag", className="me-1 text-warning"),
                    "Keyword Watchlist (Title & Topic Matchers):"
                ], className="fw-semibold text-light small mb-1"),
                html.Small("Select title keywords from the dropdown or click × on pills to remove.", className="text-muted d-block mb-1"),
                dcc.Dropdown(
                    id="modal-rules-keywords",
                    multi=True,
                    searchable=True,
                    clearable=True,
                    options=[],
                    value=[],
                    placeholder="Select or remove keywords...",
                    className="dash-dropdown-dark mb-2",
                    style={"color": "#000"}
                ),
                dbc.InputGroup([
                    dbc.Input(
                        id="modal-rules-add-keyword-input",
                        placeholder="Add new title keyword (e.g. S&P 500, Yield Curve)...",
                        size="sm",
                    ),
                    dbc.Button(
                        [DashIconify(icon="carbon:add", className="me-1"), "Add Keyword"],
                        id="btn-add-keyword",
                        color="secondary",
                        outline=True,
                        size="sm",
                    ),
                ], size="sm", className="mb-3"),
            ]),

            html.Div([
                html.Label([
                    DashIconify(icon="carbon:category", className="me-1 text-success"),
                    "Research Categories:"
                ], className="fw-semibold text-light small mb-1"),
                html.Small("Select research categories published by this portal.", className="text-muted d-block mb-1"),
                dcc.Dropdown(
                    id="modal-rules-categories",
                    multi=True,
                    searchable=True,
                    clearable=True,
                    options=[],
                    value=[],
                    placeholder="Select or remove research categories...",
                    className="dash-dropdown-dark mb-2",
                    style={"color": "#000"}
                ),
                dbc.InputGroup([
                    dbc.Input(
                        id="modal-rules-add-category-input",
                        placeholder="Add new research category...",
                        size="sm",
                    ),
                    dbc.Button(
                        [DashIconify(icon="carbon:add", className="me-1"), "Add Category"],
                        id="btn-add-category",
                        color="secondary",
                        outline=True,
                        size="sm",
                    ),
                ], size="sm", className="mb-3"),
            ]),

            dbc.Row([
                dbc.Col([
                    html.Label("Lookback Window (Days):", className="fw-semibold text-light small mb-1"),
                    dbc.Input(
                        id="modal-rules-lookback",
                        type="number",
                        min=1,
                        max=90,
                        step=1,
                        value=14,
                        size="sm",
                    ),
                    html.Small("Ignore reports older than this.", className="text-muted"),
                ], width=6),
                dbc.Col([
                    html.Label("Max Downloads per Run:", className="fw-semibold text-light small mb-1"),
                    dbc.Input(
                        id="modal-rules-max-downloads",
                        type="number",
                        min=1,
                        max=100,
                        step=1,
                        value=20,
                        size="sm",
                    ),
                    html.Small("Batch cap per cycle.", className="text-muted"),
                ], width=6),
            ], className="mb-3"),

            dbc.Row([
                dbc.Col([
                    html.Label("Min Download Interval (sec):", className="fw-semibold text-light small mb-1"),
                    dbc.Input(
                        id="modal-rules-pacing-min",
                        type="number",
                        min=0,
                        max=600,
                        step=1,
                        value=20,
                        size="sm",
                    ),
                    html.Small("Minimum human delay.", className="text-muted"),
                ], width=6),
                dbc.Col([
                    html.Label("Max Download Interval (sec):", className="fw-semibold text-light small mb-1"),
                    dbc.Input(
                        id="modal-rules-pacing-max",
                        type="number",
                        min=1,
                        max=600,
                        step=1,
                        value=120,
                        size="sm",
                    ),
                    html.Small("Maximum human delay.", className="text-muted"),
                ], width=6),
            ], className="mb-2"),
        ], className="bg-dark text-light", style={"maxHeight": "75vh", "overflowY": "auto"}),
        dbc.ModalFooter([
            dbc.Button("Cancel", id="btn-cancel-rules-modal", color="secondary", outline=True, size="sm"),
            dbc.Button(
                [DashIconify(icon="carbon:save", className="me-1"), "Save & Apply Rules"],
                id="btn-save-rules-modal",
                color="success",
                size="sm",
                className="fw-semibold"
            ),
        ], className="bg-dark border-top border-secondary border-opacity-25"),
    ], id="harvester-rules-modal", is_open=False, size="lg")



# =============================================================================
# DASH CALLBACKS
# =============================================================================

@callback(
    Output("btn-login-jpmm", "children"),
    Output("btn-login-citi", "children"),
    Output("btn-login-gs", "children"),
    Input("harvester-browser-choice", "value"),
    prevent_initial_call=True
)
def update_login_button_labels(browser_choice: str):
    """Updates the login button labels to reflect the selected browser engine."""
    bname = "Chrome" if browser_choice == "chrome" else "Edge"
    return (
        [DashIconify(icon="carbon:login", className="me-1"), f"Login: JPMM ({bname})"],
        [DashIconify(icon="carbon:login", className="me-1"), f"Login: Citi ({bname})"],
        [DashIconify(icon="carbon:login", className="me-1"), f"Login: GS ({bname})"],
    )


@callback(
    Output("harvester-execution-status-banner", "children", allow_duplicate=True),
    Output("harvester-health-cards-container", "children", allow_duplicate=True),
    Output("harvester-waterfall-container", "children"),
    Output("harvester-manifest-container", "children"),
    Output("harvester-audit-container", "children"),
    Input("btn-run-harvester-fleet", "n_clicks"),
    Input("btn-harvest-jpmm", "n_clicks"),
    Input("btn-harvest-citi", "n_clicks"),
    Input("btn-harvest-gs", "n_clicks"),
    Input("btn-login-jpmm", "n_clicks"),
    Input("btn-login-citi", "n_clicks"),
    Input("btn-login-gs", "n_clicks"),
    Input("btn-refresh-harvester-status", "n_clicks"),
    State("harvester-browser-choice", "value"),
    State("harvester-auto-ingest-toggle", "value"),
    prevent_initial_call=True
)
def handle_harvester_actions(
    n_run_fleet,
    n_h_jpmm, n_h_citi, n_h_gs,
    n_l_jpmm, n_l_citi, n_l_gs,
    n_refresh,
    browser_choice,
    auto_ingest,
):
    """Handles all execution actions (Run fleet, harvest individual, login bootstrap, refresh)."""
    trigger_id = ctx.triggered_id
    if not trigger_id:
        return no_update, no_update, no_update, no_update, no_update

    b_choice = browser_choice or "chrome"
    b_label = "Chrome" if b_choice == "chrome" else "Edge"
    should_auto_ingest = bool(auto_ingest)

    alert_banner = None

    if trigger_id == "btn-run-harvester-fleet":
        try:
            mgr = HarvestManager()
            res = mgr.run_all(auto_ingest=should_auto_ingest, browser_choice=b_choice)
            status = res.get("status", "COMPLETED")
            total_dl = res.get("total_downloaded", 0)
            total_ing = res.get("total_ingested", 0)
            trace_id = res.get("trace_id", "N/A")

            alert_color = "success" if status == "SUCCESS" else ("warning" if status == "PARTIAL" else "info")
            alert_banner = dbc.Alert([
                html.Strong(f"Harvester Fleet Run {status}: "),
                f"Downloaded {total_dl} publications, ingested {total_ing} documents into RAG pipeline. ",
                html.Span(f"(Trace ID: {trace_id})", className="font-monospace small"),
            ], color=alert_color, dismissable=True)
        except Exception as e:
            alert_banner = dbc.Alert(f"Harvester Fleet run failed: {str(e)}", color="danger", dismissable=True)

    elif trigger_id in ("btn-harvest-jpmm", "btn-harvest-citi", "btn-harvest-gs"):
        portal_id = trigger_id.replace("btn-harvest-", "")
        try:
            mgr = HarvestManager()
            res = mgr.run_harvest(portal=portal_id, auto_ingest=should_auto_ingest, browser_choice=b_choice)
            status = res.get("status", "COMPLETED")
            dl_cnt = res.get("downloaded_count", 0)
            ing_cnt = res.get("ingested_count", 0)
            trace_id = res.get("trace_id", "N/A")

            alert_banner = dbc.Alert([
                html.Strong(f"{portal_id.upper()} Harvest {status}: "),
                f"Downloaded {dl_cnt} reports, ingested {ing_cnt} documents. ",
                html.Span(f"(Trace ID: {trace_id})", className="font-monospace small"),
            ], color="info" if status in ("SUCCESS", "PARTIAL") else "secondary", dismissable=True)
        except Exception as e:
            alert_banner = dbc.Alert(f"Harvest failed for {portal_id}: {str(e)}", color="danger", dismissable=True)

    elif trigger_id in ("btn-login-jpmm", "btn-login-citi", "btn-login-gs"):
        portal_id = trigger_id.replace("btn-login-", "")
        p_name = next((p["name"] for p in PORTALS if p["id"] == portal_id), portal_id.upper())

        # Spawn background interactive login thread so UI does not block
        def _bg_login(target_portal: str, ch: str):
            try:
                auth_mgr = PortalAuthManager()
                auth_mgr.launch_interactive_login(target_portal, browser_choice=ch, timeout_seconds=300)
            except Exception as exc:
                logger.error(f"Interactive login error for {target_portal}: {exc}")

        threading.Thread(target=_bg_login, args=(portal_id, b_choice), daemon=True).start()

        alert_banner = dbc.Alert([
            html.Strong("🚀 Interactive Login Window Launched: "),
            f"Opened {b_label} browser for {p_name} in the foreground. Please complete login and MFA in the browser window. "
            f"Session cookies will be automatically saved to config/browser_state/{portal_id}_auth.json upon completion.",
        ], color="info", dismissable=True)

    elif trigger_id == "btn-refresh-harvester-status":
        alert_banner = dbc.Alert("Fleet status, traces, and audit logs refreshed.", color="secondary", duration=3000, dismissable=True)

    # Re-render all views
    refreshed_cards = render_portal_health_cards(browser_label=b_label)
    refreshed_waterfall = render_waterfall_explorer()
    refreshed_manifest = render_manifest_blotter()
    refreshed_audit = render_audit_console()

    return alert_banner, refreshed_cards, refreshed_waterfall, refreshed_manifest, refreshed_audit


@callback(
    Output("harvester-audit-table", "data"),
    Input("audit-filter-source", "value"),
    Input("audit-filter-status", "value"),
    Input("audit-filter-action", "value"),
    prevent_initial_call=True
)
def filter_audit_console_table(src_val, status_val, act_val):
    """Filters audit log records dynamically based on dropdown selections."""
    audit_logger = ExternalSourceAuditLogger()
    src = None if src_val in (None, "all") else src_val
    st = None if status_val in (None, "all") else status_val
    act = None if act_val in (None, "all") else act_val

    events = audit_logger.get_recent_audit_logs(limit=50, source_id=src, status=st, action_type=act)

    table_rows = []
    for ev in events:
        ts = ev.get("timestamp", "")
        ts_str = ts[:19].replace("T", " ") if ts else ""
        lat = ev.get("latency_ms", 0.0)
        lat_str = f"{lat:.1f}" if lat is not None else "0.0"
        artifacts = ev.get("artifacts_generated") or []

        table_rows.append({
            "Timestamp": ts_str,
            "Source": (ev.get("source_id") or "").upper(),
            "Action Type": ev.get("action_type", ""),
            "Status": ev.get("status", ""),
            "Latency (ms)": lat_str,
            "Endpoint / URL": (ev.get("endpoint_or_url") or "")[:45],
            "Artifacts": f"{len(artifacts)} files" if artifacts else "None",
            "Inspect": "🔍 View Payload",
            "Event ID": ev.get("event_id", ""),
        })

    return table_rows


@callback(
    Output("harvester-audit-modal", "is_open"),
    Output("harvester-audit-modal-body", "children"),
    Input("harvester-audit-table", "active_cell"),
    Input("btn-close-audit-modal", "n_clicks"),
    State("harvester-audit-table", "data"),
    State("harvester-audit-modal", "is_open"),
    prevent_initial_call=True
)
def toggle_audit_payload_modal(active_cell, n_close, table_data, is_open):
    """Opens inspection modal showing formatted JSON payloads when user clicks an audit table row."""
    trigger_id = ctx.triggered_id

    if trigger_id == "btn-close-audit-modal":
        return False, no_update

    if active_cell is not None:
        row_idx = active_cell.get("row")
        audit_logger = ExternalSourceAuditLogger()
        events = audit_logger.get_recent_audit_logs(limit=100)

        target_ev = None
        if table_data and row_idx is not None and 0 <= row_idx < len(table_data):
            event_id = table_data[row_idx].get("Event ID")
            target_ev = next((e for e in events if e.get("event_id") == event_id), None)

        if not target_ev and row_idx is not None and 0 <= row_idx < len(events):
            target_ev = events[row_idx]

        if not target_ev:
            body = html.Div("Audit event details not found.", className="text-muted")
            return True, body

        req_json = json.dumps(target_ev.get("request_details") or {}, indent=2)
        resp_json = json.dumps(target_ev.get("response_details") or {}, indent=2)
        artifacts = target_ev.get("artifacts_generated") or []
        err_msg = target_ev.get("error_message")
        stack = target_ev.get("stack_trace")

        body = html.Div([
            dbc.Row([
                dbc.Col([
                    html.Small("Event ID:", className="text-muted d-block"),
                    html.Span(target_ev.get("event_id"), className="font-monospace text-info small"),
                ], width=6),
                dbc.Col([
                    html.Small("Timestamp:", className="text-muted d-block"),
                    html.Span(target_ev.get("timestamp"), className="font-monospace small text-light"),
                ], width=6),
            ], className="mb-3"),

            dbc.Row([
                dbc.Col([
                    html.Small("Source:", className="text-muted d-block"),
                    dbc.Badge(target_ev.get("source_id", "").upper(), color="info", className="me-1"),
                    html.Span(target_ev.get("source_name", ""), className="text-light small"),
                ], width=4),
                dbc.Col([
                    html.Small("Action Type:", className="text-muted d-block"),
                    html.Span(target_ev.get("action_type", ""), className="fw-semibold text-light small"),
                ], width=4),
                dbc.Col([
                    html.Small("Status & Latency:", className="text-muted d-block"),
                    dbc.Badge(
                        target_ev.get("status", ""),
                        color="success" if target_ev.get("status") == "SUCCESS" else "warning",
                        className="me-2"
                    ),
                    html.Span(f"{target_ev.get('latency_ms', 0.0):.1f} ms", className="text-light font-monospace small"),
                ], width=4),
            ], className="mb-3"),

            html.Div([
                html.Small("Endpoint / URL:", className="text-muted d-block"),
                html.Span(target_ev.get("endpoint_or_url") or "N/A", className="font-monospace text-secondary small"),
            ], className="mb-3"),

            html.H6("Request Details Payload:", className="fw-semibold text-warning small mt-3 mb-1"),
            html.Pre(req_json, className="p-3 bg-black border border-secondary border-opacity-25 rounded text-light font-monospace small"),

            html.H6("Response Details Payload:", className="fw-semibold text-info small mt-3 mb-1"),
            html.Pre(resp_json, className="p-3 bg-black border border-secondary border-opacity-25 rounded text-light font-monospace small"),

            html.Div([
                html.H6("Generated Artifacts:", className="fw-semibold text-success small mt-3 mb-1"),
                html.Ul([
                    html.Li(art, className="font-monospace small text-light")
                    for art in artifacts
                ], className="mb-2 ps-3") if artifacts else html.Span("None", className="text-muted small"),
            ]),

            html.Div([
                html.H6("Error Message & Stack Trace:", className="fw-semibold text-danger small mt-3 mb-1"),
                html.Pre(f"{err_msg}\n\n{stack or ''}", className="p-3 bg-black border border-danger border-opacity-25 rounded text-danger font-monospace small"),
            ]) if err_msg else html.Div(),
        ])

        return True, body

    return False, no_update


# =============================================================================
# WATCHLIST & PACING CALLBACKS
# =============================================================================

@callback(
    Output("harvester-rules-modal", "is_open"),
    Output("modal-rules-portal-id", "data"),
    Output("modal-rules-title", "children"),
    Output("modal-rules-enabled", "value"),
    Output("modal-rules-authors", "options", allow_duplicate=True),
    Output("modal-rules-authors", "value", allow_duplicate=True),
    Output("modal-rules-keywords", "options", allow_duplicate=True),
    Output("modal-rules-keywords", "value", allow_duplicate=True),
    Output("modal-rules-categories", "options", allow_duplicate=True),
    Output("modal-rules-categories", "value", allow_duplicate=True),
    Output("modal-rules-lookback", "value"),
    Output("modal-rules-max-downloads", "value"),
    Output("modal-rules-pacing-min", "value"),
    Output("modal-rules-pacing-max", "value"),
    Output("modal-rules-feedback-banner", "children"),
    Input("btn-config-jpmm", "n_clicks"),
    Input("btn-config-citi", "n_clicks"),
    Input("btn-config-gs", "n_clicks"),
    Input("btn-cancel-rules-modal", "n_clicks"),
    prevent_initial_call=True
)
def handle_rules_modal_open_cancel(n_jpmm, n_citi, n_gs, n_cancel):
    """Opens and populates the Watchlist & Rules Editor modal dialog, or closes it on cancel."""
    trigger_id = ctx.triggered_id
    if not trigger_id or trigger_id == "btn-cancel-rules-modal":
        return False, no_update, no_update, no_update, no_update, no_update, no_update, no_update, no_update, no_update, no_update, no_update, no_update, no_update, html.Div()

    portal_id = "jpmm" if "jpmm" in trigger_id else ("citi" if "citi" in trigger_id else "gs")
    rules_engine = HarvesterRulesEngine()
    cfg = rules_engine.get_portal_config(portal_id)

    portal_name_map = {
        "jpmm": "J.P. Morgan Markets (JPMM)",
        "citi": "Citi Velocity (CITI)",
        "gs": "Goldman Sachs Marquee (GS)",
    }
    portal_display_name = portal_name_map.get(portal_id, portal_id.upper())

    authors = cfg.author_watchlist if cfg else []
    keywords = cfg.keyword_watchlist if cfg else []
    categories = cfg.categories if cfg else []
    lookback = cfg.max_lookback_days if cfg else 14
    max_dl = cfg.max_downloads_per_run if cfg else 20
    pacing_min = int(getattr(cfg, "min_download_interval_sec", 20.0)) if cfg else 20
    pacing_max = int(getattr(cfg, "max_download_interval_sec", 120.0)) if cfg else 120
    is_enabled = cfg.enabled if cfg else True

    author_opts = [{"label": a, "value": a} for a in authors]
    kw_opts = [{"label": k, "value": k} for k in keywords]
    cat_opts = [{"label": c, "value": c} for c in categories]

    title = f"Configure Rules & Watchlist: {portal_display_name}"
    return (
        True,
        portal_id,
        title,
        is_enabled,
        author_opts,
        authors,
        kw_opts,
        keywords,
        cat_opts,
        categories,
        lookback,
        max_dl,
        pacing_min,
        pacing_max,
        html.Div(),
    )


@callback(
    Output("harvester-rules-modal", "is_open", allow_duplicate=True),
    Output("harvester-health-cards-container", "children", allow_duplicate=True),
    Output("harvester-execution-status-banner", "children", allow_duplicate=True),
    Input("btn-save-rules-modal", "n_clicks"),
    State("modal-rules-portal-id", "data"),
    State("modal-rules-enabled", "value"),
    State("modal-rules-authors", "value"),
    State("modal-rules-keywords", "value"),
    State("modal-rules-categories", "value"),
    State("modal-rules-lookback", "value"),
    State("modal-rules-max-downloads", "value"),
    State("modal-rules-pacing-min", "value"),
    State("modal-rules-pacing-max", "value"),
    State("harvester-browser-choice", "value"),
    prevent_initial_call=True
)
def handle_save_rules_modal(
    n_clicks,
    portal_id,
    enabled,
    authors,
    keywords,
    categories,
    lookback,
    max_dl,
    pacing_min,
    pacing_max,
    browser_choice,
):
    """Persists updated dealer rules, watchlists, and download pacing delays to config/harvester_rules.yaml."""
    if not n_clicks or not portal_id:
        return no_update, no_update, no_update

    try:
        rules_engine = HarvesterRulesEngine()
        p_min = float(pacing_min) if pacing_min is not None else 20.0
        p_max = float(pacing_max) if pacing_max is not None else 120.0
        if p_min > p_max:
            p_min, p_max = p_max, p_min

        clean_authors = [str(a).strip() for a in (authors or []) if str(a).strip()]
        clean_keywords = [str(k).strip() for k in (keywords or []) if str(k).strip()]
        clean_categories = [str(c).strip() for c in (categories or []) if str(c).strip()]

        rules_engine.save_portal_config(
            portal=portal_id,
            enabled=bool(enabled),
            author_watchlist=clean_authors,
            keyword_watchlist=clean_keywords,
            categories=clean_categories,
            max_lookback_days=int(lookback or 14),
            max_downloads_per_run=int(max_dl or 20),
            min_download_interval_sec=p_min,
            max_download_interval_sec=p_max,
        )

        bname = "Chrome" if browser_choice == "chrome" else "Edge"
        refreshed_cards = render_portal_health_cards(browser_label=bname)
        banner = dbc.Alert(
            [
                DashIconify(icon="carbon:checkmark-filled", className="me-2 text-success fs-5"),
                html.Span(
                    f"Successfully saved rules & watchlist for {portal_id.upper()} to config/harvester_rules.yaml! "
                    f"({len(clean_authors)} authors, {len(clean_keywords)} keywords, pacing {int(p_min)}-{int(p_max)}s)",
                    className="fw-semibold text-light"
                )
            ],
            color="success",
            dismissable=True,
            duration=6000,
            className="mb-3 shadow-sm bg-dark border-success"
        )
        return False, refreshed_cards, banner

    except Exception as exc:
        logger.error(f"Failed to save harvester rules for {portal_id}: {exc}", exc_info=True)
        banner = dbc.Alert(
            f"❌ Failed to save harvester rules for {portal_id}: {exc}",
            color="danger",
            dismissable=True,
            className="mb-3"
        )
        return False, no_update, banner


@callback(
    Output("card-pacing-feedback-jpmm", "children"),
    Output("card-pacing-feedback-citi", "children"),
    Output("card-pacing-feedback-gs", "children"),
    Output("harvester-execution-status-banner", "children", allow_duplicate=True),
    Input("btn-save-card-pacing-jpmm", "n_clicks"),
    Input("btn-save-card-pacing-citi", "n_clicks"),
    Input("btn-save-card-pacing-gs", "n_clicks"),
    State("card-pacing-min-jpmm", "value"),
    State("card-pacing-max-jpmm", "value"),
    State("card-pacing-min-citi", "value"),
    State("card-pacing-max-citi", "value"),
    State("card-pacing-min-gs", "value"),
    State("card-pacing-max-gs", "value"),
    prevent_initial_call=True
)
def handle_save_card_pacing(
    n_jpmm, n_citi, n_gs,
    min_jpmm, max_jpmm,
    min_citi, max_citi,
    min_gs, max_gs
):
    """Saves card-level inline pacing inputs directly to config/harvester_rules.yaml."""
    trigger_id = ctx.triggered_id
    if not trigger_id:
        return no_update, no_update, no_update, no_update

    pid = "jpmm" if "jpmm" in trigger_id else ("citi" if "citi" in trigger_id else "gs")
    if pid == "jpmm":
        p_min_val, p_max_val = min_jpmm, max_jpmm
    elif pid == "citi":
        p_min_val, p_max_val = min_citi, max_citi
    else:
        p_min_val, p_max_val = min_gs, max_gs

    try:
        p_min = float(p_min_val) if p_min_val is not None else 20.0
        p_max = float(p_max_val) if p_max_val is not None else 120.0
        if p_min > p_max:
            p_min, p_max = p_max, p_min

        rules_engine = HarvesterRulesEngine()
        rules_engine.save_portal_config(
            portal=pid,
            min_download_interval_sec=p_min,
            max_download_interval_sec=p_max,
        )

        feedback_msg = html.Span(f"✓ Saved ({int(p_min)}-{int(p_max)}s)", className="text-success small fw-semibold")
        banner = dbc.Alert(
            f"✓ Updated {pid.upper()} download pacing interval to {int(p_min)}-{int(p_max)}s in harvester_rules.yaml.",
            color="success",
            dismissable=True,
            duration=4000,
            className="mb-3 py-2 small"
        )

        fb_jpmm = feedback_msg if pid == "jpmm" else no_update
        fb_citi = feedback_msg if pid == "citi" else no_update
        fb_gs = feedback_msg if pid == "gs" else no_update

        return fb_jpmm, fb_citi, fb_gs, banner

    except Exception as exc:
        logger.error(f"Failed to save card pacing for {pid}: {exc}", exc_info=True)
        err_msg = html.Span("⚠ Error", className="text-danger small")
        return (
            err_msg if pid == "jpmm" else no_update,
            err_msg if pid == "citi" else no_update,
            err_msg if pid == "gs" else no_update,
            dbc.Alert(f"Failed to save pacing for {pid}: {exc}", color="danger", dismissable=True),
        )


@callback(
    Output("modal-rules-authors", "options", allow_duplicate=True),
    Output("modal-rules-authors", "value", allow_duplicate=True),
    Output("modal-rules-add-author-input", "value"),
    Input("btn-add-author", "n_clicks"),
    State("modal-rules-add-author-input", "value"),
    State("modal-rules-authors", "options"),
    State("modal-rules-authors", "value"),
    prevent_initial_call=True
)
def add_author_to_modal(n_clicks, new_name, existing_opts, existing_vals):
    if not n_clicks or not new_name or not new_name.strip():
        return no_update, no_update, no_update
    name = new_name.strip()
    opts = list(existing_opts or [])
    vals = list(existing_vals or [])
    if name not in vals:
        vals.append(name)
    if not any(isinstance(o, dict) and o.get("value") == name for o in opts):
        opts.append({"label": name, "value": name})
    return opts, vals, ""


@callback(
    Output("modal-rules-keywords", "options", allow_duplicate=True),
    Output("modal-rules-keywords", "value", allow_duplicate=True),
    Output("modal-rules-add-keyword-input", "value"),
    Input("btn-add-keyword", "n_clicks"),
    State("modal-rules-add-keyword-input", "value"),
    State("modal-rules-keywords", "options"),
    State("modal-rules-keywords", "value"),
    prevent_initial_call=True
)
def add_keyword_to_modal(n_clicks, new_kw, existing_opts, existing_vals):
    if not n_clicks or not new_kw or not new_kw.strip():
        return no_update, no_update, no_update
    kw = new_kw.strip()
    opts = list(existing_opts or [])
    vals = list(existing_vals or [])
    if kw not in vals:
        vals.append(kw)
    if not any(isinstance(o, dict) and o.get("value") == kw for o in opts):
        opts.append({"label": kw, "value": kw})
    return opts, vals, ""


@callback(
    Output("modal-rules-categories", "options", allow_duplicate=True),
    Output("modal-rules-categories", "value", allow_duplicate=True),
    Output("modal-rules-add-category-input", "value"),
    Input("btn-add-category", "n_clicks"),
    State("modal-rules-add-category-input", "value"),
    State("modal-rules-categories", "options"),
    State("modal-rules-categories", "value"),
    prevent_initial_call=True
)
def add_category_to_modal(n_clicks, new_cat, existing_opts, existing_vals):
    if not n_clicks or not new_cat or not new_cat.strip():
        return no_update, no_update, no_update
    cat = new_cat.strip()
    opts = list(existing_opts or [])
    vals = list(existing_vals or [])
    if cat not in vals:
        vals.append(cat)
    if not any(isinstance(o, dict) and o.get("value") == cat for o in opts):
        opts.append({"label": cat, "value": cat})
    return opts, vals, ""


