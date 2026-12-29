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
from src.rag.ingestion.harvesters import PortalRecipe, RecipeStore, teach_portal_navigation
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
        "url": "https://www.citivelocity.com/login/",
    },
    {
        "id": "gs",
        "name": "Goldman Sachs Marquee",
        "code": "GS",
        "icon": "carbon:analytics",
        "url": "https://marquee.gs.com/content/research/themes/homepage.html",
    },
    {
        "id": "bnp",
        "name": "BNP Paribas Markets 360",
        "code": "BNP",
        "icon": "carbon:globe",
        "url": "https://markets360.bnpparibas.com/contentportal/portal-content-service/markets360",
    },
    {
        "id": "db",
        "name": "Deutsche Bank Research",
        "code": "DB",
        "icon": "carbon:chart-line-data",
        "url": "https://research.db.com/Research/",
    },
    {
        "id": "ms",
        "name": "Morgan Stanley Matrix",
        "code": "MS",
        "icon": "carbon:portfolio",
        "url": "https://ny.matrix.ms.com/eqr/research/portal/home/global",
    },
    {
        "id": "ubs",
        "name": "UBS Neo",
        "code": "UBS",
        "icon": "carbon:enterprise",
        "url": "https://neo.ubs.com/",
    },
    {
        "id": "vanda",
        "name": "Vanda Research",
        "code": "Vanda",
        "icon": "carbon:chart-network",
        "url": "https://www.vanda-analytics.com/launchpad",
    },
]

_PORTAL_IDS = tuple(p["id"] for p in PORTALS)
_HARVEST_BTN_IDS = frozenset(f"btn-harvest-{pid}" for pid in _PORTAL_IDS)
_LOGIN_BTN_IDS = frozenset(f"btn-login-{pid}" for pid in _PORTAL_IDS)
_IMPORT_COOKIE_BTN_IDS = frozenset(f"btn-import-cookies-{pid}" for pid in _PORTAL_IDS)
_TEACH_BTN_IDS = frozenset(f"btn-teach-{pid}" for pid in _PORTAL_IDS)
_RECIPE_BTN_IDS = frozenset(f"btn-recipe-{pid}" for pid in _PORTAL_IDS)

SPAN_DISPLAY_MAP = {
    "source_acquisition": ("Source Acquisition", "info"),
    "fleet_summary": ("Fleet Summary", "info"),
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
                        ], className="fw-bold mb-1", style={"color": "#f8fafc"}),
                        html.P(
                            "Multi-dealer automated research acquisition (JPMM, Citi Velocity, GS Marquee, "
                            "BNP Paribas Markets 360, Deutsche Bank Research, Morgan Stanley Matrix, UBS Neo, Vanda Research) "
                            "with waterfall execution telemetry, SHA-256 deduplication manifests, and audit logging.",
                            className="small mb-0",
                            style={"color": "#cbd5e1"},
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
                ], className="fw-semibold mb-1", style={"color": "#f8fafc"}),
                html.P(
                    "Real-time session status monitoring across Chromium browser storage states (config/browser_state/). "
                    "One-click bootstrap opens an interactive DOM window for manual multi-factor login capture.",
                    className="small mb-3",
                    style={"color": "#cbd5e1"},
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
                ], className="fw-semibold mb-1", style={"color": "#f8fafc"}),
                html.P(
                    "End-to-end execution breakdown: source acquisition -> docling parse -> schema extraction "
                    "-> trade normalization -> vector indexing -> sidecar generation.",
                    className="small mb-3",
                    style={"color": "#cbd5e1"},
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
                ], className="fw-semibold mb-1", style={"color": "#f8fafc"}),
                html.P(
                    "Persistent audit trail of all downloaded institutional research publications from ManifestStore "
                    "with SHA-256 content deduplication.",
                    className="small mb-3",
                    style={"color": "#cbd5e1"},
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
                ], className="fw-semibold mb-1", style={"color": "#f8fafc"}),
                html.P(
                    "Comprehensive audit logs of external HTTP requests, Playwright browser automations, latencies, "
                    "and JSON payload inspection.",
                    className="small mb-3",
                    style={"color": "#cbd5e1"},
                ),
            ]),
            html.Div(render_audit_console(), id="harvester-audit-container"),
        ], className="mb-4"),

        # JSON Payload Inspection Modal
        render_audit_modal(),

        # Manual Session Cookie / cURL Import Modal (no popup browser required)
        render_cookie_import_modal(),

        # Learned Navigation Recipe Inspector / YAML Editor Modal
        render_recipe_modal(),
    ])


# =============================================================================
# SECTION 1: PORTAL HEALTH CARDS
# =============================================================================

def _get_harvest_metrics() -> Dict[str, Any]:
    """Return latest fleet run summary, per-portal last-run fetched counts, and stored totals."""
    last_sync: Dict[str, str] = {}
    last_by_portal: Dict[str, Dict[str, Any]] = {}
    last_fleet: Optional[Dict[str, Any]] = None
    stored_by_portal: Dict[str, int] = {pid: 0 for pid in _PORTAL_IDS}

    try:
        traces_path = RAGTracer().jsonl_path
    except Exception:
        traces_path = Path("data/logs/rag_job_traces.jsonl")
    if not traces_path.is_file():
        traces_path = Path("data/logs/rag_job_traces.jsonl")

    if traces_path.is_file():
        try:
            for line in traces_path.read_text(encoding="utf-8", errors="replace").splitlines():
                if not line.strip():
                    continue
                try:
                    rec = json.loads(line)
                except Exception:
                    continue
                if not isinstance(rec, dict):
                    continue
                jtype = rec.get("job_type")
                ts = rec.get("end_time") or rec.get("start_time") or ""
                spans = rec.get("spans") or []

                if jtype == "HARVEST":
                    pid = (rec.get("source") or "").lower()
                    if pid and ts and ts >= last_sync.get(pid, ""):
                        last_sync[pid] = ts
                    if pid and ts >= (last_by_portal.get(pid, {}).get("timestamp") or ""):
                        acq_out: Dict[str, Any] = {}
                        for sp in spans:
                            if sp.get("span_name") == "source_acquisition":
                                acq_out = sp.get("output_summary") or {}
                                break
                        dl_cnt = acq_out.get("downloaded_count")
                        if dl_cnt is None:
                            dl_cnt = acq_out.get("downloaded")
                        if dl_cnt is None:
                            dl_cnt = len([a for a in (rec.get("artifacts_created") or []) if str(a).lower().endswith((".pdf", ".md"))])
                        last_by_portal[pid] = {
                            "status": rec.get("status", "UNKNOWN"),
                            "outcome": acq_out.get("outcome", rec.get("status", "UNKNOWN")),
                            "discovered": int(acq_out.get("discovered", 0) or 0),
                            "downloaded": int(dl_cnt or 0),
                            "timestamp": ts,
                        }
                elif jtype == "HARVEST_ALL":
                    if last_fleet is None or ts >= (last_fleet.get("timestamp") or ""):
                        summary_out: Dict[str, Any] = {}
                        for sp in spans:
                            if sp.get("span_name") == "fleet_summary":
                                summary_out = sp.get("output_summary") or {}
                                break
                        artifacts = rec.get("artifacts_created") or []
                        dl_total = summary_out.get("total_downloaded")
                        if dl_total is None:
                            dl_total = len([a for a in artifacts if str(a).lower().endswith((".pdf", ".md"))])
                        last_fleet = {
                            "trace_id": rec.get("trace_id", ""),
                            "status": rec.get("status", "COMPLETED"),
                            "timestamp": ts,
                            "total_discovered": int(summary_out.get("total_discovered", 0) or 0),
                            "total_downloaded": int(dl_total or 0),
                            "total_ingested": int(summary_out.get("total_ingested", 0) or 0),
                            "portals": summary_out.get("portals") or {},
                        }
        except Exception:
            pass

    try:
        manifest_path = ManifestStore().manifest_path
    except Exception:
        manifest_path = Path("data/raw_research/.manifest.json")
    if not manifest_path.is_file():
        manifest_path = Path("data/raw_research/.manifest.json")

    if manifest_path.is_file():
        try:
            mdata = json.loads(manifest_path.read_text(encoding="utf-8"))
            for rep in mdata.get("reports", []):
                pid = (rep.get("portal") or "").lower()
                if pid:
                    stored_by_portal[pid] = stored_by_portal.get(pid, 0) + 1
                ts = rep.get("downloaded_at") or ""
                if pid and ts and ts > last_sync.get(pid, ""):
                    last_sync[pid] = ts
        except Exception:
            pass

    return {
        "last_sync": last_sync,
        "last_by_portal": last_by_portal,
        "last_fleet": last_fleet,
        "stored_by_portal": stored_by_portal,
        "total_stored": sum(stored_by_portal.values()),
    }


def _get_last_sync_by_portal() -> Dict[str, str]:
    """Return latest harvest/download ISO timestamp per portal from traces & manifest."""
    return _get_harvest_metrics()["last_sync"]


def _format_local_ts(raw_ts: Optional[str]) -> str:
    if not raw_ts:
        return "Never"
    try:
        dt_utc = datetime.fromisoformat(raw_ts.replace("Z", "+00:00"))
        return dt_utc.astimezone().strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return raw_ts[:19].replace("T", " ")


def render_fleet_summary_strip(
    metrics: Dict[str, Any],
    last_fleet_result: Optional[Dict[str, Any]] = None,
) -> dbc.Card:
    """Renders a persistent summary bar showing how many reports the fleet fetched."""
    fleet = None
    is_live_fleet = False
    if isinstance(last_fleet_result, dict) and last_fleet_result:
        is_live_fleet = True
        p_raw = last_fleet_result.get("portals") or {}
        fleet = {
            "status": last_fleet_result.get("status", "COMPLETED"),
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "total_discovered": int(last_fleet_result.get("total_discovered", sum(int(r.get("discovered_count", 0)) for r in p_raw.values()))),
            "total_downloaded": int(last_fleet_result.get("total_downloaded", 0)),
            "total_ingested": int(last_fleet_result.get("total_ingested", 0)),
            "portals": {
                pid: {
                    "status": r.get("status", "UNKNOWN"),
                    "discovered": int(r.get("discovered_count", 0)),
                    "downloaded": int(r.get("downloaded_count", 0)),
                    "ingested": int(r.get("ingested_count", 0)),
                }
                for pid, r in p_raw.items()
            },
        }
    elif metrics.get("last_fleet"):
        fleet = metrics["last_fleet"]

    last_by_portal = metrics.get("last_by_portal") or {}
    stored_by_portal = metrics.get("stored_by_portal") or {}
    total_stored = int(metrics.get("total_stored", 0))

    if fleet:
        fetched_total = int(fleet.get("total_downloaded", 0))
        discovered_total = int(fleet.get("total_discovered", 0))
        ingested_total = int(fleet.get("total_ingested", 0))
        fleet_status = str(fleet.get("status", "COMPLETED")).upper()
        fleet_ts = _format_local_ts(fleet.get("timestamp"))
        run_label = "Last Fleet Run" + (" (Just Now)" if is_live_fleet else "")
        per_portal_map = fleet.get("portals") or last_by_portal
    else:
        fetched_total = sum(int(v.get("downloaded", 0)) for v in last_by_portal.values())
        discovered_total = sum(int(v.get("discovered", 0)) for v in last_by_portal.values())
        ingested_total = 0
        fleet_status = "PER-PORTAL" if last_by_portal else "IDLE"
        latest_ts = max((v.get("timestamp", "") for v in last_by_portal.values()), default="")
        fleet_ts = _format_local_ts(latest_ts) if latest_ts else "No runs yet"
        run_label = "Latest Portal Runs"
        per_portal_map = last_by_portal

    status_color = (
        "success" if fleet_status == "SUCCESS"
        else ("warning" if fleet_status in ("PARTIAL", "PER-PORTAL") else ("danger" if fleet_status == "FAILED" else "secondary"))
    )

    portal_badges = []
    for p in PORTALS:
        pid = p["id"]
        pcode = p["code"]
        pinfo = per_portal_map.get(pid) or last_by_portal.get(pid)
        if pinfo:
            dl = int(pinfo.get("downloaded", 0))
            st = str(pinfo.get("status", "")).upper()
            if st == "ABSTAIN":
                b_color = "warning"
                b_txt = f"{pcode}: skipped (auth)"
            elif st == "FAILED":
                b_color = "danger"
                b_txt = f"{pcode}: failed"
            elif dl > 0:
                b_color = "success"
                b_txt = f"{pcode}: {dl} fetched"
            else:
                b_color = "secondary"
                b_txt = f"{pcode}: 0 new"
        else:
            b_color = "dark"
            b_txt = f"{pcode}: —"
        portal_badges.append(
            dbc.Badge(
                b_txt,
                color=b_color,
                className="me-2 mb-1 px-2 py-1 border border-secondary border-opacity-25",
            )
        )

    sub_parts = [f"{discovered_total} discovered"]
    if ingested_total:
        sub_parts.append(f"{ingested_total} ingested")
    sub_parts.append(f"at {fleet_ts}")

    return dbc.Card([
        dbc.CardBody([
            dbc.Row([
                dbc.Col([
                    html.Div([
                        html.Small(run_label, className="text-muted text-uppercase fw-semibold d-block"),
                        html.Div([
                            html.Span(
                                f"{fetched_total} report{'s' if fetched_total != 1 else ''} fetched",
                                className="fs-4 fw-bold text-success me-2" if fetched_total > 0 else "fs-4 fw-bold text-light me-2",
                            ),
                            dbc.Badge(fleet_status, color=status_color, className="align-middle"),
                        ], className="d-flex align-items-center flex-wrap"),
                        html.Small(" · ".join(sub_parts), className="text-muted font-monospace"),
                    ]),
                ], md=4, className="mb-2 mb-md-0"),
                dbc.Col([
                    html.Small("Per-Dealer Last Fetch", className="text-muted text-uppercase fw-semibold d-block mb-1"),
                    html.Div(portal_badges, className="d-flex flex-wrap align-items-center"),
                ], md=6, className="mb-2 mb-md-0"),
                dbc.Col([
                    html.Div([
                        html.Small("Total Stored Library", className="text-muted text-uppercase fw-semibold d-block"),
                        html.Span(f"{total_stored} PDFs", className="fs-4 fw-bold text-info"),
                        html.Small(
                            f" ({sum(1 for c in stored_by_portal.values() if c > 0)}/{len(PORTALS)} dealers)",
                            className="text-muted d-block",
                        ),
                    ], className="text-md-end"),
                ], md=2),
            ], className="align-items-center"),
        ], className="py-2 px-3"),
    ], id="harvester-fleet-summary-card", className="border border-info border-opacity-25 bg-dark bg-opacity-50 shadow-sm mb-3")


def render_portal_health_cards(
    browser_label: str = "Chrome",
    last_fleet_result: Optional[Dict[str, Any]] = None,
) -> html.Div:
    """Renders the Fleet Fetch Summary strip + Dealer Portal Health cards (JPMM, Citi, GS, BNP, DB, MS)."""
    auth_mgr = PortalAuthManager()
    rules_engine = HarvesterRulesEngine()
    metrics = _get_harvest_metrics()
    last_sync_map = metrics["last_sync"]
    last_by_portal = metrics["last_by_portal"]
    stored_by_portal = metrics["stored_by_portal"]
    recipes_map = RecipeStore().list_recipes()

    fleet_summary_card = render_fleet_summary_strip(metrics, last_fleet_result=last_fleet_result)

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

        raw_sync = last_sync_map.get(pid) or last_mod
        last_sync_str = _format_local_ts(raw_sync)

        p_last = (
            (last_fleet_result.get("portals") or {}).get(pid)
            if isinstance(last_fleet_result, dict)
            else None
        )
        if p_last:
            last_fetched_cnt = int(p_last.get("downloaded_count", 0))
            last_disc_cnt = int(p_last.get("discovered_count", 0))
            last_run_str = f"{last_fetched_cnt} fetched ({last_disc_cnt} found)"
        elif pid in last_by_portal:
            last_fetched_cnt = int(last_by_portal[pid].get("downloaded", 0))
            last_disc_cnt = int(last_by_portal[pid].get("discovered", 0))
            last_run_str = f"{last_fetched_cnt} fetched ({last_disc_cnt} found)"
        else:
            last_fetched_cnt = 0
            last_run_str = "None yet"
        stored_cnt = int(stored_by_portal.get(pid, 0))

        card = dbc.Col([
            dbc.Card([
                dbc.CardHeader([
                    html.Div([
                        html.Div([
                            DashIconify(icon=picon, className="me-2 text-info", width=22),
                            html.Span(pname, className="fw-bold fs-5", style={"color": "#f8fafc"}),
                        ], className="d-flex align-items-center"),
                        badge,
                    ], className="d-flex justify-content-between align-items-center flex-wrap gap-2"),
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
                            DashIconify(icon="carbon:document-download", className="me-1 text-success"),
                            html.Span(
                                f"Last run: {last_run_str} | Stored: {stored_cnt} PDFs",
                                className="text-light fw-semibold" if last_fetched_cnt > 0 else "text-muted",
                            ),
                        ], className="small mb-1"),
                        html.Div([
                            DashIconify(icon="carbon:time", className="me-1 text-secondary"),
                            html.Span(f"Last sync: {last_sync_str}", className="text-muted font-monospace"),
                        ], className="small mb-1"),
                        html.Div([
                            DashIconify(icon="carbon:bot", className="me-1 text-warning"),
                            html.Span(
                                (
                                    f"Recipe: Learned ({(recipes_map[pid].discovery or {}).get('strategy', 'custom')}, "
                                    f"{(recipes_map[pid].learned_at or '')[:10]})"
                                )
                                if pid in recipes_map
                                else "Recipe: Built-in default",
                                className="text-info fw-semibold" if pid in recipes_map else "text-muted",
                            ),
                        ], className="small"),
                    ], className="mb-3 p-2 bg-dark bg-opacity-25 rounded border border-secondary border-opacity-25"),

                    # Action Buttons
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
                        className="w-100 mb-2",
                    ),
                    dbc.Button(
                        [DashIconify(icon="carbon:password", className="me-1"), "Import Cookies / cURL"],
                        id=f"btn-import-cookies-{pid}",
                        color="info",
                        outline=True,
                        size="sm",
                        className="w-100 mb-2",
                    ),
                    html.Div([
                        dbc.Button(
                            [DashIconify(icon="carbon:education", className="me-1"), "Teach Navigation"],
                            id=f"btn-teach-{pid}",
                            color="warning",
                            outline=True,
                            size="sm",
                            className="flex-fill me-2",
                        ),
                        dbc.Button(
                            [DashIconify(icon="carbon:code", className="me-1"), "Recipe"],
                            id=f"btn-recipe-{pid}",
                            color="secondary",
                            outline=True,
                            size="sm",
                        ),
                    ], className="d-flex w-100"),
                ], className="py-3"),
            ], className="h-100 border border-secondary border-opacity-25 bg-dark bg-opacity-25 shadow-sm")
        ], width=4, className="mb-3")

        cards.append(card)

    return html.Div([fleet_summary_card, dbc.Row(cards)])


# =============================================================================
# SECTION 2: EXECUTION WATERFALL & TRACE EXPLORER
# =============================================================================

def _load_traces_from_jsonl(jsonl_path: Path, limit: int = 10) -> List[Dict[str, Any]]:
    """Fallback trace reader when DuckDB is temporarily locked by another writer."""
    if not jsonl_path.is_file():
        return []
    records: List[Dict[str, Any]] = []
    try:
        for line in jsonl_path.read_text(encoding="utf-8", errors="replace").splitlines():
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
                if isinstance(rec, dict):
                    records.append(rec)
            except Exception:
                continue
    except OSError:
        return []
    records.sort(key=lambda r: r.get("start_time") or "", reverse=True)
    return records[:limit]


def _load_audit_from_jsonl(
    jsonl_path: Path,
    limit: int = 50,
    source_id: Optional[str] = None,
    status: Optional[str] = None,
    action_type: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Fallback audit reader when DuckDB is temporarily locked by another writer."""
    if not jsonl_path.is_file():
        return []
    records: List[Dict[str, Any]] = []
    try:
        for line in jsonl_path.read_text(encoding="utf-8", errors="replace").splitlines():
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
            except Exception:
                continue
            if not isinstance(rec, dict):
                continue
            if source_id and rec.get("source_id") != source_id:
                continue
            if status and rec.get("status") != status:
                continue
            if action_type and rec.get("action_type") != action_type:
                continue
            records.append(rec)
    except OSError:
        return []
    records.sort(key=lambda r: r.get("timestamp") or "", reverse=True)
    return records[:limit]


def _safe_render_section(section_label: str, render_fn):
    """Render a harvester UI section without crashing the whole refresh callback."""
    try:
        return render_fn()
    except Exception as exc:
        logger.warning("Harvester section '%s' failed to render: %s", section_label, exc)
        return dbc.Alert(
            f"Unable to refresh {section_label} right now ({type(exc).__name__}: {exc}).",
            color="warning",
            className="small mb-2",
        )


def render_waterfall_explorer() -> html.Div:
    """Renders the Execution Waterfall & Job Trace Explorer."""
    tracer = RAGTracer()
    used_jsonl_fallback = False
    try:
        traces = tracer.get_recent_traces(limit=10)
    except Exception as exc:
        logger.warning("DuckDB trace read unavailable (%s); falling back to JSONL.", exc)
        traces = _load_traces_from_jsonl(tracer.jsonl_path, limit=10)
        used_jsonl_fallback = True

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

        if used_jsonl_fallback:
            spans = tr.get("spans") or []
        else:
            try:
                spans = tracer.get_trace_spans(trace_id)
            except Exception:
                spans = tr.get("spans") or []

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
            if "downloaded_count" in s_out:
                dl_val = s_out["downloaded_count"]
                disc_val = s_out.get("discovered")
                out_desc.append(f"fetched: {dl_val}/{disc_val} found" if disc_val is not None else f"fetched: {dl_val}")
            elif "downloaded" in s_out:
                out_desc.append(f"fetched: {s_out['downloaded']}")
            elif "total_downloaded" in s_out:
                out_desc.append(f"fleet fetched: {s_out['total_downloaded']}")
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

    from src.dash_app.components.perspective_grid import PerspectiveDataTable
    return PerspectiveDataTable(
        id="harvester-manifest-table",
        psp_title="Research Harvester Manifest Blotter (Perspective OLAP)",
        psp_group_by=["Portal"],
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
            {"if": {"column_id": "Portal", "filter_query": "{Portal} eq 'BNP'"}, "color": "#34d399", "fontWeight": "bold"},
            {"if": {"column_id": "Portal", "filter_query": "{Portal} eq 'DB'"}, "color": "#818cf8", "fontWeight": "bold"},
            {"if": {"column_id": "Portal", "filter_query": "{Portal} eq 'MS'"}, "color": "#f472b6", "fontWeight": "bold"},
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

    try:
        events = audit_logger.get_recent_audit_logs(limit=50, source_id=src, status=st, action_type=act)
    except Exception as exc:
        logger.warning("DuckDB audit read unavailable (%s); falling back to JSONL.", exc)
        events = _load_audit_from_jsonl(
            audit_logger.jsonl_path,
            limit=50,
            source_id=src,
            status=st,
            action_type=act,
        )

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
                    *[
                        {"label": f"{p['name']} ({p['id'].upper()})", "value": p["id"]}
                        for p in PORTALS
                    ],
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


# =============================================================================
# DASH CALLBACKS
# =============================================================================

@callback(
    [Output(f"btn-login-{p['id']}", "children") for p in PORTALS],
    Input("harvester-browser-choice", "value"),
    prevent_initial_call=True,
)
def update_login_button_labels(browser_choice: str):
    """Updates the login button labels to reflect the selected browser engine."""
    bname = "Chrome" if browser_choice == "chrome" else "Edge"
    return tuple(
        [DashIconify(icon="carbon:login", className="me-1"), f"Login: {p['code']} ({bname})"]
        for p in PORTALS
    )


@callback(
    [
        Output("harvester-execution-status-banner", "children"),
        Output("harvester-health-cards-container", "children"),
        Output("harvester-waterfall-container", "children"),
        Output("harvester-manifest-container", "children"),
        Output("harvester-audit-container", "children"),
    ],
    [
        Input("btn-run-harvester-fleet", "n_clicks"),
        *[Input(f"btn-harvest-{pid}", "n_clicks") for pid in _PORTAL_IDS],
        *[Input(f"btn-login-{pid}", "n_clicks") for pid in _PORTAL_IDS],
        *[Input(f"btn-teach-{pid}", "n_clicks") for pid in _PORTAL_IDS],
        Input("btn-refresh-harvester-status", "n_clicks"),
    ],
    [
        State("harvester-browser-choice", "value"),
        State("harvester-auto-ingest-toggle", "value"),
    ],
    prevent_initial_call=True,
)
def handle_harvester_actions(*args):
    """Handles all execution actions (Run fleet, harvest individual, login bootstrap, refresh)."""
    triggered = [t for t in (ctx.triggered or []) if t.get("value")]
    if not triggered:
        return no_update, no_update, no_update, no_update, no_update

    prop_id = str(triggered[0].get("prop_id") or "")
    trigger_id = prop_id.split(".")[0] if "." in prop_id else ctx.triggered_id
    if not trigger_id:
        return no_update, no_update, no_update, no_update, no_update

    browser_choice = args[-2] if len(args) >= 2 else "chrome"
    auto_ingest = args[-1] if len(args) >= 2 else True
    b_choice = browser_choice or "chrome"
    b_label = "Chrome" if b_choice == "chrome" else "Edge"
    should_auto_ingest = bool(auto_ingest)

    alert_banner = None
    fleet_res: Optional[Dict[str, Any]] = None

    if trigger_id == "btn-run-harvester-fleet":
        try:
            mgr = HarvestManager()
            res = mgr.run_all(auto_ingest=should_auto_ingest, browser_choice=b_choice)
            fleet_res = res
            status = res.get("status", "COMPLETED")
            total_disc = res.get("total_discovered", 0)
            total_dl = res.get("total_downloaded", 0)
            total_ing = res.get("total_ingested", 0)
            trace_id = res.get("trace_id", "N/A")
            portal_results = res.get("portals") or {}
            breakdown_parts = []
            for p in PORTALS:
                pid = p["id"]
                if pid in portal_results:
                    pr = portal_results[pid]
                    pst = str(pr.get("status", "")).upper()
                    if pst == "ABSTAIN":
                        breakdown_parts.append(f"{p['code']}: skipped")
                    elif pst == "FAILED":
                        breakdown_parts.append(f"{p['code']}: failed")
                    else:
                        breakdown_parts.append(f"{p['code']}: {pr.get('downloaded_count', 0)}")

            alert_color = "success" if status == "SUCCESS" else ("warning" if status == "PARTIAL" else "info")
            alert_banner = dbc.Alert([
                html.Strong(f"Harvester Fleet Run {status}: "),
                f"Fetched {total_dl} report{'s' if total_dl != 1 else ''} "
                f"(discovered {total_disc}, ingested {total_ing} into RAG). ",
                html.Span(
                    f"[{' | '.join(breakdown_parts)}] " if breakdown_parts else "",
                    className="fw-semibold",
                ),
                html.Span(f"(Trace ID: {trace_id})", className="font-monospace small"),
            ], color=alert_color, dismissable=True)
        except Exception as e:
            alert_banner = dbc.Alert(f"Harvester Fleet run failed: {str(e)}", color="danger", dismissable=True)

    elif trigger_id in _HARVEST_BTN_IDS:
        portal_id = trigger_id.replace("btn-harvest-", "")
        try:
            mgr = HarvestManager()
            res = mgr.run_harvest(portal=portal_id, auto_ingest=should_auto_ingest, browser_choice=b_choice)
            status = res.get("status", "COMPLETED")
            disc_cnt = res.get("discovered_count", 0)
            dl_cnt = res.get("downloaded_count", 0)
            ing_cnt = res.get("ingested_count", 0)
            trace_id = res.get("trace_id", "N/A")

            alert_banner = dbc.Alert([
                html.Strong(f"{portal_id.upper()} Harvest {status}: "),
                f"Fetched {dl_cnt} report{'s' if dl_cnt != 1 else ''} "
                f"(discovered {disc_cnt}, ingested {ing_cnt} documents). ",
                html.Span(f"(Trace ID: {trace_id})", className="font-monospace small"),
            ], color="success" if dl_cnt > 0 else ("info" if status in ("SUCCESS", "PARTIAL") else "secondary"), dismissable=True)
        except Exception as e:
            alert_banner = dbc.Alert(f"Harvest failed for {portal_id}: {str(e)}", color="danger", dismissable=True)

    elif trigger_id in _LOGIN_BTN_IDS:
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
            f"Opened {b_label} browser for {p_name}. Complete login and MFA at your own pace, then close the browser window "
            f"— your session cookies will be saved automatically to config/browser_state/{portal_id}_auth.json.",
        ], color="info", dismissable=True)

    elif trigger_id in _TEACH_BTN_IDS:
        portal_id = trigger_id.replace("btn-teach-", "")
        p_name = next((p["name"] for p in PORTALS if p["id"] == portal_id), portal_id.upper())

        def _bg_teach(target_portal: str, ch: str):
            try:
                res = teach_portal_navigation(target_portal, browser_choice=ch, timeout_seconds=300)
                logger.info("Compiled navigation recipe for %s: %s", target_portal, res)
            except Exception as exc:
                logger.error("Teach navigation error for %s: %s", target_portal, exc)

        threading.Thread(target=_bg_teach, args=(portal_id, b_choice), daemon=True).start()

        alert_banner = dbc.Alert([
            html.Strong(f"🎓 Teach Navigation Started ({p_name}): "),
            f"Opened {b_label}. Sign in if needed, navigate to the research feed, click/download 1–2 PDFs, "
            f"then close the browser window. A deterministic recipe will be compiled and saved to "
            f"config/harvester_recipes/{portal_id}.yaml (click Refresh Fleet afterward to inspect).",
        ], color="warning", dismissable=True)

    elif trigger_id == "btn-refresh-harvester-status":
        refreshed_at = datetime.now().strftime("%H:%M:%S")
        alert_banner = dbc.Alert(
            f"Fleet status, traces, and audit logs refreshed at {refreshed_at}.",
            color="secondary",
            duration=3500,
            dismissable=True,
        )

    # Re-render all views safely so a transient lock in one panel cannot break refresh
    refreshed_cards = _safe_render_section(
        "portal health cards",
        (
            (lambda: render_portal_health_cards(browser_label=b_label, last_fleet_result=fleet_res))
            if fleet_res is not None
            else (lambda: render_portal_health_cards(browser_label=b_label))
        ),
    )
    refreshed_waterfall = _safe_render_section("execution waterfall", render_waterfall_explorer)
    refreshed_manifest = _safe_render_section("manifest blotter", render_manifest_blotter)
    refreshed_audit = _safe_render_section("audit console", render_audit_console)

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

    try:
        events = audit_logger.get_recent_audit_logs(limit=50, source_id=src, status=st, action_type=act)
    except Exception as exc:
        logger.warning("DuckDB audit read unavailable (%s); falling back to JSONL.", exc)
        events = _load_audit_from_jsonl(
            audit_logger.jsonl_path,
            limit=50,
            source_id=src,
            status=st,
            action_type=act,
        )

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


def render_cookie_import_modal() -> html.Div:
    """Renders modal allowing analysts to import session cookies without spawning a popup window."""
    return html.Div([
        dcc.Store(id="cookie-import-portal-store", data="gs"),
        dbc.Modal([
            dbc.ModalHeader(
                dbc.ModalTitle(id="cookie-import-modal-title", children="Import Session Cookies"),
                close_button=True,
                className="bg-dark text-light border-secondary",
            ),
            dbc.ModalBody([
                html.P(
                    "Use this when you are already signed in using your desktop browser or when a popup Chrome window "
                    "cannot appear. Raw cookie values are written only to the git-ignored config/browser_state/ file "
                    "and are never written to audit logs.",
                    className="small text-muted mb-2",
                ),
                html.Div([
                    html.Strong("Accepted formats:", className="small text-info d-block mb-1"),
                    html.Ul([
                        html.Li("DevTools → Network → right-click any authenticated request → Copy as cURL (captures HttpOnly cookies)", className="small text-light"),
                        html.Li("Raw Cookie: header string (name1=val1; name2=val2)", className="small text-light"),
                        html.Li("Cookie-Editor JSON array or Playwright storage_state JSON", className="small text-light"),
                    ], className="mb-2 ps-3"),
                ], className="p-2 mb-3 rounded bg-black bg-opacity-50 border border-secondary border-opacity-25"),
                dbc.Textarea(
                    id="cookie-import-textarea",
                    placeholder="Paste Copy-as-cURL command, Cookie: header, or JSON export here...",
                    rows=7,
                    className="font-monospace small bg-black text-light border-secondary mb-2",
                ),
                html.Div(id="cookie-import-feedback"),
            ], className="bg-dark text-light"),
            dbc.ModalFooter([
                dbc.Button("Cancel", id="btn-close-cookie-import", color="secondary", outline=True, size="sm"),
                dbc.Button(
                    [DashIconify(icon="carbon:save", className="me-1"), "Save Session"],
                    id="btn-save-cookie-import",
                    color="info",
                    size="sm",
                    className="fw-semibold",
                ),
            ], className="bg-dark border-secondary"),
        ], id="harvester-cookie-import-modal", is_open=False, size="lg", centered=True),
    ])


@callback(
    [
        Output("harvester-cookie-import-modal", "is_open"),
        Output("cookie-import-portal-store", "data"),
        Output("cookie-import-modal-title", "children"),
        Output("cookie-import-feedback", "children"),
        Output("cookie-import-textarea", "value"),
    ],
    [
        *[Input(f"btn-import-cookies-{pid}", "n_clicks") for pid in _PORTAL_IDS],
        Input("btn-close-cookie-import", "n_clicks"),
    ],
    prevent_initial_call=True,
)
def toggle_cookie_import_modal(*_args):
    """Opens or closes the manual session cookie import modal."""
    triggered = [t for t in (ctx.triggered or []) if t.get("value")]
    if not triggered:
        return no_update, no_update, no_update, no_update, no_update

    prop_id = str(triggered[0].get("prop_id") or "")
    trig = prop_id.split(".")[0] if "." in prop_id else ctx.triggered_id
    if trig == "btn-close-cookie-import":
        return False, no_update, no_update, None, ""

    if trig in _IMPORT_COOKIE_BTN_IDS:
        pid = trig.replace("btn-import-cookies-", "")
        pname = next((p["name"] for p in PORTALS if p["id"] == pid), pid.upper())
        return True, pid, f"🔑 Import Session Cookies — {pname}", None, ""

    return no_update, no_update, no_update, no_update, no_update


@callback(
    Output("harvester-cookie-import-modal", "is_open", allow_duplicate=True),
    Output("cookie-import-feedback", "children", allow_duplicate=True),
    Output("cookie-import-textarea", "value", allow_duplicate=True),
    Output("harvester-execution-status-banner", "children", allow_duplicate=True),
    Output("harvester-health-cards-container", "children", allow_duplicate=True),
    Output("harvester-audit-container", "children", allow_duplicate=True),
    Input("btn-save-cookie-import", "n_clicks"),
    State("cookie-import-portal-store", "data"),
    State("cookie-import-textarea", "value"),
    State("harvester-browser-choice", "value"),
    prevent_initial_call=True,
)
def save_imported_session_cookies(n_clicks, portal_id, raw_input, browser_choice):
    """Validates and persists pasted session cookies, clearing textarea on success."""
    if not n_clicks or not portal_id:
        return no_update, no_update, no_update, no_update, no_update, no_update

    auth_mgr = PortalAuthManager()
    res = auth_mgr.import_session_cookies(portal_id, raw_input or "")
    pname = next((p["name"] for p in PORTALS if p["id"] == portal_id), str(portal_id).upper())

    if not res.get("success"):
        err_alert = dbc.Alert(f"⚠️ Import failed: {res.get('error', 'Invalid input')}", color="danger", className="small mb-0 mt-2")
        return True, err_alert, no_update, no_update, no_update, render_audit_console()

    b_label = "Chrome" if (browser_choice or "chrome") == "chrome" else "Edge"
    banner = dbc.Alert(
        [
            html.Strong(f"✅ {pname} Session Imported: "),
            f"Saved {res['cookie_count']} cookies ({res['valid_cookie_count']} auth cookies, format: {res['format']}). "
            f"Status: {res['session_status'].get('status')} ({res['session_status'].get('hours_remaining', 0):.1f} hrs valid).",
        ],
        color="success",
        dismissable=True,
    )
    return (
        False,
        None,
        "",
        banner,
        render_portal_health_cards(browser_label=b_label),
        render_audit_console(),
    )


def render_recipe_modal() -> html.Div:
    """Renders modal to inspect, edit, or delete a portal's learned YAML navigation recipe."""
    return html.Div([
        dcc.Store(id="recipe-modal-portal-store", data="bnp"),
        dbc.Modal([
            dbc.ModalHeader(
                dbc.ModalTitle(id="recipe-modal-title", children="Navigation Recipe YAML"),
                close_button=True,
                className="bg-dark text-light border-secondary",
            ),
            dbc.ModalBody([
                html.P(
                    "Declarative navigation recipe executed before built-in scraper fallbacks "
                    "(stored at config/harvester_recipes/<portal>.yaml). Use 'Teach Navigation' to auto-generate "
                    "from a recorded browser session, or edit and save directly here.",
                    className="small text-muted mb-2",
                ),
                dbc.Textarea(
                    id="recipe-modal-yaml-textarea",
                    placeholder="No learned recipe yet. Click 'Teach Navigation' on the portal card or paste a YAML recipe here...",
                    rows=14,
                    className="font-monospace small bg-black text-light border-secondary mb-2",
                ),
                html.Div(id="recipe-modal-feedback"),
            ], className="bg-dark text-light"),
            dbc.ModalFooter([
                dbc.Button("Delete Recipe", id="btn-delete-recipe", color="danger", outline=True, size="sm", className="me-auto"),
                dbc.Button("Close", id="btn-close-recipe-modal", color="secondary", outline=True, size="sm"),
                dbc.Button(
                    [DashIconify(icon="carbon:save", className="me-1"), "Save Recipe YAML"],
                    id="btn-save-recipe-yaml",
                    color="warning",
                    size="sm",
                    className="fw-semibold",
                ),
            ], className="bg-dark border-secondary"),
        ], id="harvester-recipe-modal", is_open=False, size="lg", centered=True),
    ])


@callback(
    [
        Output("harvester-recipe-modal", "is_open"),
        Output("recipe-modal-portal-store", "data"),
        Output("recipe-modal-title", "children"),
        Output("recipe-modal-yaml-textarea", "value"),
        Output("recipe-modal-feedback", "children"),
    ],
    [
        *[Input(f"btn-recipe-{pid}", "n_clicks") for pid in _PORTAL_IDS],
        Input("btn-close-recipe-modal", "n_clicks"),
    ],
    prevent_initial_call=True,
)
def toggle_recipe_modal(*_args):
    """Opens or closes the Navigation Recipe YAML inspector/editor modal."""
    triggered = [t for t in (ctx.triggered or []) if t.get("value")]
    if not triggered:
        return no_update, no_update, no_update, no_update, no_update

    prop_id = str(triggered[0].get("prop_id") or "")
    trig = prop_id.split(".")[0] if "." in prop_id else ctx.triggered_id
    if trig == "btn-close-recipe-modal":
        return False, no_update, no_update, no_update, None

    if trig in _RECIPE_BTN_IDS:
        pid = trig.replace("btn-recipe-", "")
        pname = next((p["name"] for p in PORTALS if p["id"] == pid), pid.upper())
        rec = RecipeStore().load_recipe(pid)
        yaml_text = rec.to_yaml() if rec is not None else ""
        return True, pid, f"🧭 Navigation Recipe — {pname}", yaml_text, None

    return no_update, no_update, no_update, no_update, no_update


@callback(
    [
        Output("harvester-recipe-modal", "is_open", allow_duplicate=True),
        Output("recipe-modal-feedback", "children", allow_duplicate=True),
        Output("harvester-execution-status-banner", "children", allow_duplicate=True),
        Output("harvester-health-cards-container", "children", allow_duplicate=True),
    ],
    [
        Input("btn-save-recipe-yaml", "n_clicks"),
        Input("btn-delete-recipe", "n_clicks"),
    ],
    [
        State("recipe-modal-portal-store", "data"),
        State("recipe-modal-yaml-textarea", "value"),
        State("harvester-browser-choice", "value"),
    ],
    prevent_initial_call=True,
)
def save_or_delete_portal_recipe(n_save, n_del, portal_id, raw_yaml, browser_choice):
    """Validates and saves or deletes a portal's YAML navigation recipe."""
    triggered = [t for t in (ctx.triggered or []) if t.get("value")]
    if not triggered or not portal_id:
        return no_update, no_update, no_update, no_update

    prop_id = str(triggered[0].get("prop_id") or "")
    trig = prop_id.split(".")[0] if "." in prop_id else ctx.triggered_id
    b_label = "Chrome" if (browser_choice or "chrome") == "chrome" else "Edge"
    store = RecipeStore()
    pname = next((p["name"] for p in PORTALS if p["id"] == portal_id), str(portal_id).upper())

    if trig == "btn-delete-recipe":
        removed = store.delete_recipe(portal_id)
        banner = dbc.Alert(
            f"Deleted custom recipe for {pname}; reverted to built-in scraper."
            if removed
            else f"No saved recipe existed for {pname}.",
            color="secondary",
            dismissable=True,
        )
        return False, None, banner, render_portal_health_cards(browser_label=b_label)

    if trig == "btn-save-recipe-yaml":
        try:
            recipe = PortalRecipe.from_yaml(raw_yaml or "", default_portal=portal_id)
            recipe.portal = str(portal_id).strip().lower()
            recipe.source = "manual"
            saved_path = store.save_recipe(recipe)
        except Exception as exc:
            err = dbc.Alert(f"⚠️ Invalid recipe YAML: {exc}", color="danger", className="small mb-0 mt-2")
            return True, err, no_update, no_update

        banner = dbc.Alert(
            f"✅ Saved navigation recipe for {pname} ({saved_path}).",
            color="success",
            dismissable=True,
        )
        return False, None, banner, render_portal_health_cards(browser_label=b_label)

    return no_update, no_update, no_update, no_update
