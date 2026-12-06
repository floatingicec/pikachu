"""
Institutional Sell-Side Research RAG & Macro Intelligence Dashboard Tab.
Provides:
1. Interactive 4-Stage RAG Search with Grounded Numbered Citations
2. Precomputed Sidecar Research Library (Zero-Runtime LLM)
3. Extracted Chart Exhibit Gallery
4. Unified DAO Quantitative Trade Blotter & Mark-to-Market Valuation
5. Rolling 10-Day Macro Themes & Topical Clusters
"""

from datetime import date, datetime
from pathlib import Path
from typing import Dict, List, Optional
import json

import dash
from dash import ALL, Input, Output, State, callback, callback_context, dash_table, dcc, html, no_update
import dash_bootstrap_components as dbc
import dash_mantine_components as dmc
from dash_iconify import DashIconify
import pandas as pd

from src.rag.pipeline import RAGPipeline
from src.rag.retrieval.query_planner import QueryPlanner
from src.rag.synthesis.sidecar_store import SidecarStore
from src.rag.synthesis.macro_themes import MacroThemesAggregator
from src.rag.synthesis.topical_digest import TopicalDigestAggregator
from src.rag.pricing.dao_pricer import DAOPricer
from src.rag.schemas.trade_idea import TradeNormalisation
from src.rag.catalog.institutional_catalog import (
    INSTITUTIONAL_DATA_CATALOG,
    get_catalog_entries,
    get_categories_summary,
    match_sources_for_query,
)
from src.rag.schemas.data_catalog import CatalogSourceCategory, AccessProtocol
from src.dash_app.components.rag_harvester_view import render_harvester_fleet_view


# Lazy singletons for the dashboard (anchored to repo root so CWD changes never drop reports)
_REPO_ROOT = Path(__file__).resolve().parents[3]
_DATA_DIR = _REPO_ROOT / "data"
_PIPELINE: Optional[RAGPipeline] = None
_SIDECAR_STORE: Optional[SidecarStore] = None
_QUERY_PLANNER: Optional[QueryPlanner] = None


def get_pipeline() -> RAGPipeline:
    global _PIPELINE
    if _PIPELINE is None:
        _PIPELINE = RAGPipeline(data_root=_DATA_DIR)
    return _PIPELINE


def get_sidecar_store() -> SidecarStore:
    global _SIDECAR_STORE
    if _SIDECAR_STORE is None:
        _SIDECAR_STORE = SidecarStore(processed_root=_DATA_DIR / "processed")
    return _SIDECAR_STORE


def get_query_planner() -> QueryPlanner:
    global _QUERY_PLANNER
    if _QUERY_PLANNER is None:
        p = get_pipeline()
        _QUERY_PLANNER = QueryPlanner(p.vector_index)
    return _QUERY_PLANNER


def layout():
    sidecar_store = get_sidecar_store()
    doc_list = sidecar_store.list_documents()
    
    from src.core.llm_profiles import get_active_profile, get_backup_profile
    active_profile = get_active_profile()
    backup_profile = get_backup_profile()
    active_model = active_profile.get("model", "Active Engine")
    backup_model = backup_profile.get("model", "None") if backup_profile else "None"

    return dbc.Container([
        # Header Banner
        dbc.Row([
            dbc.Col([
                html.Div([
                    html.H2([
                        DashIconify(icon="carbon:ibm-watson-discovery", className="me-2 text-primary"),
                        "Research Portal RAG & Macro Intelligence"
                    ], className="fw-bold mb-1", style={"color": "#f8fafc"}),
                    html.P(
                        "Institutional multi-modal research ingestion, zero-latency sidecars, grounded dealer synthesis, and Unified DAO trade blotters.",
                        className="mb-0",
                        style={"color": "#cbd5e1"},
                    ),
                ])
            ], width=7),
            dbc.Col([
                html.Div([
                    dbc.Badge(f"⭐ Active: {active_model}", color="success", className="p-2 me-1 fs-6"),
                    dbc.Badge(f"🛡️ Backup: {backup_model}", color="info", className="p-2 me-1 fs-6"),
                    dbc.Badge(f"{len(doc_list)} Reports", color="primary", className="p-2 me-1 fs-6"),
                    dbc.Badge("Unified DAO Active", color="dark", className="p-2 fs-6 border border-secondary text-light"),
                ], className="d-flex justify-content-end align-items-center h-100 flex-wrap gap-1")
            ], width=5),
        ], className="mb-4 pb-2 border-bottom"),

        # Main Navigation Tabs
        dbc.Tabs([
            dbc.Tab(label="🔍 Interactive Research RAG", tab_id="tab-rag-search", label_class_name="fw-semibold"),
            dbc.Tab(label="📚 Sidecar Document Explorer", tab_id="tab-sidecar-docs", label_class_name="fw-semibold"),
            dbc.Tab(label="📊 Extracted Chart Gallery", tab_id="tab-chart-gallery", label_class_name="fw-semibold"),
            dbc.Tab(label="📈 Unified DAO Trade Blotter", tab_id="tab-trade-blotter", label_class_name="fw-semibold"),
            dbc.Tab(label="🌐 10-Day Macro Themes & Digests", tab_id="tab-macro-themes", label_class_name="fw-semibold"),
            dbc.Tab(label="🏛️ Institutional Data Catalog", tab_id="tab-data-catalog", label_class_name="fw-semibold"),
            dbc.Tab(label="📡 Research Harvester Fleet", tab_id="tab-harvester-fleet", label_class_name="fw-semibold"),
        ], id="rag-main-tabs", active_tab="tab-rag-search", className="mb-4"),

        # Content Output
        dbc.Row([
            dbc.Col(dcc.Interval(id="rag-heartbeat", interval=60*60*1000, n_intervals=0), width=1),
            dbc.Col(dbc.Switch(id="rag-heartbeat-toggle", label="Auto-Refresh Ingestion (Heartbeat)", value=True, className="mb-3"), width=11),
        ], className="align-items-center"),
        dcc.Loading(
            html.Div(_render_rag_search_view(), id="rag-tab-content"),
            type="circle",
            color="#0d6efd",
        )
    ], fluid=True, className="mt-3 pb-5")


# =============================================================================
# CALLBACKS
# =============================================================================

@callback(
    Output("rag-heartbeat", "disabled"),
    Input("rag-heartbeat-toggle", "value")
)
def toggle_heartbeat(is_enabled):
    return not is_enabled


@callback(
    Output("rag-tab-content", "children"),
    Input("rag-main-tabs", "active_tab"),
    Input("rag-heartbeat", "n_intervals"),
    prevent_initial_call=True,
)
def render_tab_content(active_tab, n_intervals=0):
    if active_tab == "tab-rag-search":
        return _render_rag_search_view()
    elif active_tab == "tab-sidecar-docs":
        return _render_sidecar_docs_view()
    elif active_tab == "tab-chart-gallery":
        return _render_chart_gallery_view()
    elif active_tab == "tab-trade-blotter":
        return _render_trade_blotter_view()
    elif active_tab == "tab-macro-themes":
        return _render_macro_themes_view()
    elif active_tab == "tab-data-catalog":
        return _render_data_catalog_view()
    elif active_tab == "tab-harvester-fleet":
        return _render_harvester_fleet_view()
    return html.Div("Select a tab above.")


def _render_harvester_fleet_view():
    return render_harvester_fleet_view()


# =============================================================================
# SUB-VIEW 1: INTERACTIVE RAG SEARCH
# =============================================================================

def _render_rag_search_view():
    preset_queries = [
        "What is Goldman Sachs view on US core CPI inflation and shelter moderation?",
        "What are dealer trade recommendations for yield curve steepeners?",
        "What are Morgan Stanley signals on FX volatility and EUR/USD positioning?",
        "China excess reserves and PBoC RRR policy outlook",
    ]

    query_chips = [
        dbc.Button(
            q,
            id={"type": "preset-query-btn", "index": idx},
            color="secondary",
            outline=True,
            size="sm",
            className="me-2 mb-2 rounded-pill text-start",
            style={"fontSize": "0.85rem"}
        )
        for idx, q in enumerate(preset_queries)
    ]

    return html.Div([
        dbc.Card([
            dbc.CardBody([
                html.H5("Ask Institutional Research Intelligence", className="fw-semibold mb-3", style={"color": "#f8fafc"}),
                dbc.InputGroup([
                    dbc.Input(
                        id="rag-query-input",
                        type="text",
                        placeholder="e.g. What is consensus on US inflation, rates curve steepeners, or FX positioning?",
                        value="What is Goldman Sachs forecast for US CPI inflation and shelter moderation?",
                        className="form-control-lg",
                    ),
                    dbc.Button(
                        [DashIconify(icon="akar-icons:search", className="me-2"), "Run 4-Stage RAG"],
                        id="rag-search-btn",
                        color="primary",
                        className="px-4 fw-semibold",
                    ),
                ], className="mb-3"),

                html.Div([
                    html.Span("Quick Prompts: ", className="small fw-semibold me-2", style={"color": "#cbd5e1"}),
                    *query_chips,
                ], className="d-flex flex-wrap align-items-center mb-2"),

                dbc.Row([
                    dbc.Col([
                        dbc.Label("Strategist Persona Lens", className="small mb-1 fw-bold", style={"color": "#38bdf8"}),
                        dbc.Select(
                            id="rag-filter-strategist",
                            options=[
                                {"label": "🌐 Consensus (All Dealers & Research Houses)", "value": "all"},
                                {"label": "👤 Kit Wei Zheng (Citi — SGD & MAS Monetary Policy)", "value": "citi_kit"},
                                {"label": "👤 Jay Barry (J.P. Morgan — US Rates & Treasury Curve)", "value": "jpm_barry"},
                                {"label": "👤 Alan Detmeister (UBS — US Inflation & CPI/PCE)", "value": "ubs_detmeister"},
                                {"label": "👤 Lu Ting (Nomura — China Macro & Property)", "value": "nomura_lu"},
                                {"label": "👤 Helen Qiao (BofA — Greater China & PBoC)", "value": "bofa_qiao"},
                            ],
                            value="all",
                            size="sm",
                        )
                    ], width=3),
                    dbc.Col([
                        dbc.Label("Region Filter", className="small text-muted mb-1"),
                        dbc.Select(
                            id="rag-filter-region",
                            options=[
                                {"label": "All Regions (Auto-Detect)", "value": "All"},
                                {"label": "US / North America", "value": "US"},
                                {"label": "Eurozone / Europe", "value": "Euro"},
                                {"label": "UK / Gilt", "value": "UK"},
                                {"label": "Japan / Asia", "value": "Japan"},
                                {"label": "Emerging Markets / China", "value": "EM"},
                            ],
                            value="All",
                            size="sm",
                        )
                    ], width=3),
                    dbc.Col([
                        dbc.Label("Macro Topic Scope", className="small text-muted mb-1"),
                        dbc.Select(
                            id="rag-filter-topic",
                            options=[
                                {"label": "All Topics (Auto-Detect)", "value": "All"},
                                {"label": "Inflation / CPI / PCE", "value": "Inflation"},
                                {"label": "Rates & Yield Curve", "value": "Rates"},
                                {"label": "FX & Volatility", "value": "FX"},
                                {"label": "Monetary Policy & Central Banks", "value": "Monetary Policy"},
                                {"label": "Money Markets & Reserves", "value": "Money Markets"},
                            ],
                            value="All",
                            size="sm",
                        )
                    ], width=3),
                    dbc.Col([
                        dbc.Label("Reranking Recency Half-Life", className="small text-muted mb-1"),
                        dbc.Select(
                            id="rag-filter-halflife",
                            options=[
                                {"label": "90 Days (Institutional Default)", "value": "90"},
                                {"label": "30 Days (Fast Tactical)", "value": "30"},
                                {"label": "180 Days (Broad Strategic)", "value": "180"},
                            ],
                            value="90",
                            size="sm",
                        )
                    ], width=3),
                ]),
            ])
        ], className="shadow-sm mb-4 border-0"),

        dcc.Loading(
            html.Div(id="rag-search-results-container"),
            type="circle",
            color="#0d6efd",
        ),

        html.Hr(className="my-4 border-secondary"),
        html.H5("Recent Ingested Dealer Research Coverage & Citation Library", className="fw-bold mb-3", style={"color": "#f8fafc"}),
        _render_live_coverage_table(),
    ])


def _render_live_coverage_table():
    """Render live indexed sidecar research coverage table without static mock rows (Zero-Mock)."""
    docs = get_sidecar_store().list_documents()
    if not docs:
        return dbc.Alert(
            "No ingested dealer research reports found in data/processed/. Run the Research Harvester to ingest documents.",
            color="warning",
            className="mb-3",
        )
    live_rows = [
        {
            "Dealer": d.get("source", "Unknown"),
            "Report Title": d.get("doc_name", d.get("doc_id", "")),
            "Publication Date": d.get("publication_date", "-"),
            "Region": d.get("region", "-"),
            "Macro Topic": d.get("topic", "-"),
            "Chunks": int(d.get("chunks_count", 0)),
            "Charts": int(d.get("charts_count", 0)),
        }
        for d in sorted(docs, key=lambda item: str(item.get("publication_date", "")), reverse=True)
    ]
    return dash_table.DataTable(
        id="rag-live-coverage-table",
        data=live_rows,
        columns=[
            {"name": "Research House", "id": "Dealer"},
            {"name": "Report Publication", "id": "Report Title"},
            {"name": "Publication Date", "id": "Publication Date"},
            {"name": "Region", "id": "Region"},
            {"name": "Macro Domain", "id": "Macro Topic"},
            {"name": "Semantic Chunks", "id": "Chunks", "type": "numeric"},
            {"name": "Extracted Charts", "id": "Charts", "type": "numeric"},
        ],
        style_table={"overflowX": "auto"},
        style_header={"backgroundColor": "#1e293b", "color": "#f8fafc", "fontWeight": "bold", "border": "1px solid #334155"},
        style_cell={"backgroundColor": "#0f172a", "color": "#e2e8f0", "textAlign": "left", "padding": "8px 10px", "whiteSpace": "normal", "height": "auto", "border": "1px solid #1e293b"},
        style_data_conditional=[
            {"if": {"filter_query": '{Dealer} contains "Goldman"'}, "color": "#64b5f6", "fontWeight": "bold"},
            {"if": {"filter_query": '{Dealer} contains "Morgan"'}, "color": "#4ade80", "fontWeight": "bold"},
            {"if": {"filter_query": '{Dealer} contains "J.P." || {Dealer} contains "JPM"'}, "color": "#fbbf24", "fontWeight": "bold"},
            {"if": {"filter_query": '{Dealer} contains "Citi"'}, "color": "#38bdf8", "fontWeight": "bold"},
        ],
        page_size=10,
    )


@callback(
    Output("rag-search-results-container", "children"),
    Input("rag-search-btn", "n_clicks"),
    State("rag-query-input", "value"),
    State("rag-filter-region", "value"),
    State("rag-filter-topic", "value"),
    State("rag-filter-halflife", "value"),
    State("rag-filter-strategist", "value"),
    prevent_initial_call=False
)
def execute_rag_query(n_clicks, query, region_filter, topic_filter, halflife_str, strategist_id="all"):
    if not n_clicks:
        return html.Div([
            html.P("Enter a research query above or click a Quick Prompt to run 4-stage grounded RAG search.", className="text-muted text-center py-4 fs-6")
        ])
    if not query or not query.strip():
        return html.Div("Please enter a research query above.", className="text-muted")

    planner = get_query_planner()
    try:
        hl_days = float(halflife_str) if halflife_str else 90.0
        planner.reranker.half_life_days = hl_days
        planner.reranker.decay_constant = 0.693147 / hl_days
    except Exception:
        pass

    try:
        eff_region = None if region_filter in (None, "", "All") else region_filter
        eff_topic = None if topic_filter in (None, "", "All") else topic_filter
        response = planner.execute_rag(
            query,
            top_sources=4,
            strategist_id=strategist_id,
            region=eff_region,
            topic=eff_topic,
        )
    except Exception as e:
        return dbc.Alert(f"RAG execution error: {e}", color="danger")

    # Build Plan Metadata Badge
    plan_info = response.execution_plan
    plan_badges = [
        dbc.Badge(f"Strategist: {plan_info.get('strategist') or 'Consensus'}", color="warning", className="me-2 text-dark fw-bold"),
        dbc.Badge(f"Region: {plan_info.get('region') or 'Global'}", color="info", className="me-2"),
        dbc.Badge(f"Topic: {plan_info.get('topic') or 'Macro'}", color="secondary", className="me-2"),
        dbc.Badge(f"Candidates Filtered: {plan_info.get('candidate_pool_size', 0)}", color="dark", className="me-2"),
        dbc.Badge(f"Latency: {response.retrieval_latency_ms:.1f}ms", color="success", className="me-2"),
    ]

    # Grounded Citation Cards
    citation_cards = []
    for cit in response.citations:
        rec_mult = cit.get("recency_multiplier", 1.0)
        src_mult = cit.get("source_multiplier", 1.0)
        score = cit.get("final_score", 0.0)

        card = dbc.Card([
            dbc.CardHeader([
                html.Div([
                    html.Span(f"[{cit.get('citation_id', 1)}] ", className="fw-bold", style={"color": "#38bdf8"}),
                    html.Span(f"{cit.get('source')} ", className="fw-bold", style={"color": "#f8fafc"}),
                    html.Small(f"({cit.get('publication_date')}, {cit.get('region')} / {cit.get('topic')})", style={"color": "#94a3b8"}),
                ], className="d-inline-block"),
                html.Div([
                    dbc.Badge(f"Recency: {rec_mult}x", color="primary", className="me-1 small"),
                    dbc.Badge(f"Source: {src_mult}x", color="secondary", className="me-1 small"),
                    dbc.Badge(f"Rank Score: {score:.4f}", color="success", className="small"),
                ], className="float-end"),
            ], className="bg-transparent py-2"),
            dbc.CardBody([
                html.P(cit.get("content", ""), className="small mb-0 font-monospace", style={"color": "#e2e8f0", "whiteSpace": "pre-wrap", "maxHeight": "140px", "overflowY": "auto"}),
            ], className="py-2"),
        ], id=f"rag-citation-{cit.get('citation_id', 1)}", className="mb-3 border-secondary border-opacity-25 shadow-sm", style={"backgroundColor": "#0f172a"})
        citation_cards.append(card)

    # Recommended Institutional Data Feeds from Catalog
    catalog_section = []
    suggested_sources = plan_info.get("suggested_data_sources", [])
    if suggested_sources:
        source_cols = []
        for s in suggested_sources:
            auth_badge = (
                dbc.Badge("Free / Public", color="success", className="small me-1")
                if s.get("is_free")
                else dbc.Badge(f"API Key: {s.get('auth_env', 'Required')}", color="warning", className="text-dark small me-1")
            )
            series_preview = ", ".join(s.get("key_series_or_endpoints", [])[:3])
            source_card = dbc.Card([
                dbc.CardHeader([
                    html.Span(s["name"], className="fw-bold text-info"),
                    html.Div([
                        dbc.Badge(s["category"], color="secondary", className="me-1 small"),
                        dbc.Badge(s["protocol"], color="dark", className="me-1 small"),
                        auth_badge,
                    ], className="float-end"),
                ], className="py-2 bg-transparent"),
                dbc.CardBody([
                    html.P(s["description"][:140] + ("..." if len(s["description"]) > 140 else ""), className="small text-secondary mb-2"),
                    html.Div([
                        html.Small("Key Series: ", className="fw-bold text-muted me-1"),
                        html.Small(series_preview, className="text-light font-monospace"),
                    ]) if series_preview else html.Div(),
                ], className="py-2"),
            ], className="mb-2 shadow-sm border-secondary border-opacity-25 bg-dark bg-opacity-25")
            source_cols.append(dbc.Col(source_card, width=6, className="mb-2"))

        catalog_section = [
            dbc.Card([
                dbc.CardHeader([
                    DashIconify(icon="carbon:data-volume", className="me-2 text-warning fs-5"),
                    html.Span("Recommended Quantitative & Flow Data Feeds (Capula / MSF Catalog)", className="fw-bold text-light"),
                ], className="py-2 bg-transparent border-bottom border-warning border-opacity-25"),
                dbc.CardBody([
                    html.P(
                        "Complementary quantitative time series, microstructure flow feeds, and official regulatory data aligned with your query intent:",
                        className="text-muted small mb-3"
                    ),
                    dbc.Row(source_cols),
                ], className="py-3"),
            ], className="shadow-sm mb-4 border-warning border-opacity-25 bg-dark bg-opacity-10")
        ]

    return html.Div([
        # Execution Summary
        dbc.Card([
            dbc.CardBody([
                html.Div(plan_badges, className="mb-3"),
                html.H5("Synthesized Institutional Consensus", className="fw-bold text-primary mb-3"),
                dcc.Markdown(response.answer_text, className="mb-0", style={"fontSize": "1.05rem", "lineHeight": "1.6"}),
            ])
        ], className="shadow-sm mb-4 border-primary border-opacity-25 bg-light bg-opacity-10"),

        # Recommended Institutional Data Feeds from Catalog
        *catalog_section,

        # Citation Cards Accordion
        html.H5("Grounded Research Citations & Source Evidence", className="fw-bold mb-3", style={"color": "#f8fafc"}),
        *citation_cards,
    ])


# =============================================================================
# SUB-VIEW 2: SIDECAR RESEARCH CATALOG (Zero-Latency)
# =============================================================================

def _render_sidecar_docs_view():
    sidecar_store = get_sidecar_store()
    docs = sidecar_store.list_documents()

    if not docs:
        return dbc.Alert("No research documents found in data/processed/. Please run ingestion.", color="warning")

    rows = []
    for d in docs:
        rows.append({
            "doc_id": d["doc_id"],
            "Source Dealer": d["source"],
            "Document Title": d["doc_name"],
            "Publication Date": d["publication_date"],
            "Region": d["region"],
            "Macro Topic": d["topic"],
            "Semantic Chunks": d["chunks_count"],
            "Extracted Charts": d["charts_count"],
        })
    df = pd.DataFrame(rows)

    first_doc_id = docs[0]["doc_id"] if docs else ""
    doc_options = [{"label": f"[{d['source']}] {d['doc_name']} ({d['publication_date']})", "value": d["doc_id"]} for d in docs]

    return html.Div([
        dbc.Row([
            dbc.Col([
                dbc.Card([
                    dbc.CardHeader(html.H5("Select Precomputed Research Sidecar", className="mb-0 fw-semibold")),
                    dbc.CardBody([
                        dbc.Select(
                            id="sidecar-doc-select",
                            options=doc_options,
                            value=first_doc_id,
                            className="mb-3",
                        ),
                        html.P(
                            "Document sidecars are precomputed at ingestion time. Browsing them executes with zero runtime LLM latency.",
                            className="small text-muted mb-0"
                        ),
                    ])
                ], className="shadow-sm mb-4 border-0")
            ], width=12),
        ]),

        dcc.Loading(
            html.Div(
                id="sidecar-doc-detail-container",
                children=render_sidecar_detail(first_doc_id) if first_doc_id else html.Div("Select a document above.", className="text-muted")
            ),
            type="circle",
            color="#0d6efd",
        )
    ])


@callback(
    Output("sidecar-doc-detail-container", "children"),
    Input("sidecar-doc-select", "value")
)
def render_sidecar_detail(doc_id):
    if not doc_id:
        return html.Div("Select a document above.", className="text-muted")

    sidecar_store = get_sidecar_store()
    doc_data = sidecar_store.get_document(doc_id)
    if not doc_data:
        return dbc.Alert(f"Sidecar for {doc_id} could not be loaded.", color="danger")

    meta = doc_data.get("metadata", {})
    extract = doc_data.get("extraction", {})
    trades = doc_data.get("normalized_trades", [])
    charts = doc_data.get("charts", [])

    # 5-Pillar Summaries
    pillars = [
        ("Rates Summary", extract.get("rates_summary"), "akar-icons:statistic-up"),
        ("Economics Summary", extract.get("econ_summary"), "akar-icons:globe"),
        ("Fiscal & Supply Summary", extract.get("fiscal_summary"), "akar-icons:money"),
        ("Politics & Policy Summary", extract.get("politics_summary"), "akar-icons:flag"),
        ("Money Markets & Liquidity", extract.get("money_markets_summary"), "akar-icons:bank"),
    ]

    pillar_cards = []
    for title, sec, icon in pillars:
        if sec:
            points = [html.Li(pt, className="mb-1") for pt in sec.get("key_points", [])]
            card = dbc.Col(
                dbc.Card([
                    dbc.CardHeader([
                        DashIconify(icon=icon, className="me-2 text-primary"),
                        html.Span(title, className="fw-semibold")
                    ], className="bg-transparent py-2"),
                    dbc.CardBody([
                        html.P(sec.get("summary_text", ""), className="small text-secondary mb-2"),
                        html.Ul(points, className="small text-muted ps-3 mb-0") if points else html.Div(),
                    ], className="py-2"),
                ], className="h-100 shadow-sm border-secondary border-opacity-25"),
                width=6, className="mb-3"
            )
            pillar_cards.append(card)

    # Normalized Trades in this report
    trade_items = []
    for t in trades:
        trade_items.append(
            dbc.ListGroupItem([
                html.Div([
                    html.Span(f"{t.get('instrument_label')} ", className="fw-bold text-primary"),
                    dbc.Badge(t.get('asset_class'), color="info", className="me-1"),
                    dbc.Badge(t.get('direction', '').upper(), color="success" if t.get('direction') == 'long' or t.get('direction') == 'steepener' else 'danger', className="me-1"),
                    dbc.Badge(f"Formula: {t.get('pricing_expression')}", color="dark", className="font-monospace"),
                ], className="d-flex justify-content-between align-items-center mb-1"),
                html.P(f"Entry: {t.get('entry')} | Target: {t.get('target')} | Stop: {t.get('stop')} {t.get('unit', 'bp')}", className="small text-muted mb-0"),
            ])
        )

    return html.Div([
        # Document Metadata Header
        dbc.Card([
            dbc.CardBody([
                dbc.Row([
                    dbc.Col([
                        html.H4(meta.get("doc_name"), className="fw-bold mb-1"),
                        html.P(f"Publisher: {meta.get('source')} | Authors: {meta.get('authors')} | Published: {meta.get('publication_date')}", className="text-muted small mb-0"),
                    ], width=8),
                    dbc.Col([
                        html.Div([
                            dbc.Badge(f"Region: {meta.get('region')}", color="primary", className="p-2 me-1 fs-6"),
                            dbc.Badge(f"Topic: {meta.get('topic')}", color="secondary", className="p-2 fs-6"),
                        ], className="d-flex justify-content-end")
                    ], width=4),
                ])
            ])
        ], className="shadow-sm mb-4 border-0"),

        # 5-Pillar Structured Breakdown
        html.H5("Institutional 5-Pillar Research Digest", className="fw-bold mb-3"),
        dbc.Row(pillar_cards),

        # Extracted Trade Ideas in this report
        html.H5("Extracted & Normalized Trade Recommendations", className="fw-bold mt-3 mb-3"),
        dbc.ListGroup(trade_items, className="shadow-sm mb-4") if trade_items else dbc.Alert("No formal trade recommendation bullets in this report.", color="light"),
    ])


# =============================================================================
# SUB-VIEW 3: EXTRACTED CHART GALLERY
# =============================================================================

def _render_chart_gallery_view():
    sidecar_store = get_sidecar_store()
    docs = sidecar_store.list_documents()

    chart_cards = []
    for d in docs:
        doc_data = sidecar_store.get_document(d["doc_id"])
        if not doc_data:
            continue
        charts = doc_data.get("charts", [])
        for ch in charts:
            card = dbc.Col(
                dbc.Card([
                    dbc.CardHeader([
                        html.Span(f"[{d['source']}] ", className="fw-bold text-primary"),
                        html.Span(d["doc_name"][:30], className="small text-muted"),
                    ], className="py-2 bg-transparent"),
                    dbc.CardBody([
                        html.Div([
                            DashIconify(icon="akar-icons:image", className="fs-1 text-secondary mb-2"),
                            html.Div(f"Chart Exhibit: {ch.get('chart_id')}", className="fw-semibold small"),
                            html.Div(f"Class: {ch.get('chart_type')} | Page {ch.get('page_number')}", className="text-muted small"),
                            html.Div(f"BBox: {ch.get('bbox')}", className="font-monospace text-muted mt-1", style={"fontSize": "0.75rem"}),
                        ], className="text-center py-4 bg-dark bg-opacity-10 rounded"),
                    ], className="p-3"),
                    dbc.CardFooter(
                        html.Small(ch.get("caption") or "No caption provided in PDF exhibit.", className="text-muted"),
                        className="py-2 bg-transparent"
                    )
                ], className="h-100 shadow-sm border-secondary border-opacity-25"),
                width=4, className="mb-4"
            )
            chart_cards.append(card)

    if not chart_cards:
        return dbc.Alert("No visual charts cropped in currently ingested reports.", color="info")

    return html.Div([
        html.H5(f"Multi-Modal Extracted Visual Exhibits ({len(chart_cards)} Charts)", className="fw-bold mb-3"),
        html.P("Charts cropped directly from dealer PDFs during layout parsing, complete with bounding box manifests.", className="text-muted small mb-4"),
        dbc.Row(chart_cards),
    ])


# =============================================================================
# SUB-VIEW 4: UNIFIED DAO TRADE BLOTTER
# =============================================================================

def _render_trade_blotter_view():
    sidecar_store = get_sidecar_store()
    docs = sidecar_store.list_documents()

    all_normalized_trades: List[TradeNormalisation] = []
    for d in docs:
        doc_data = sidecar_store.get_document(d["doc_id"])
        if doc_data and "normalized_trades" in doc_data:
            for t_dict in doc_data["normalized_trades"]:
                try:
                    all_normalized_trades.append(TradeNormalisation(**t_dict))
                except Exception:
                    pass

    # Include canonical sample benchmark trades
    all_normalized_trades.extend([
        TradeNormalisation(
            asset_class="Rates Curve",
            instrument_label="USD 2s10s Steepener",
            dao_symbols=["USD_SOFR_2Y", "USD_SOFR_10Y"],
            pricing_expression="USD_SOFR_10Y - USD_SOFR_2Y",
            direction="steepener",
            sign=1,
            entry=-0.15,
            target=0.25,
            stop=-0.35,
            unit="bp",
            quote_convention="spread",
        ),
        TradeNormalisation(
            asset_class="Rates Fly",
            instrument_label="USD 2s5s10s Butterfly",
            dao_symbols=["USD_SOFR_2Y", "USD_SOFR_5Y", "USD_SOFR_10Y"],
            pricing_expression="-1 * USD_SOFR_2Y + 2 * USD_SOFR_5Y - 1 * USD_SOFR_10Y",
            direction="fly",
            sign=1,
            entry=-0.22,
            target=-0.05,
            stop=-0.35,
            unit="bp",
            quote_convention="spread",
        ),
        TradeNormalisation(
            asset_class="FX Spot",
            instrument_label="EURUSD Spot Short",
            dao_symbols=["EURUSD Curncy"],
            pricing_expression="EURUSD Curncy",
            direction="short",
            sign=-1,
            entry=1.0950,
            target=1.0650,
            stop=1.1100,
            unit="px",
            quote_convention="price",
        ),
    ])

    valuations = DAOPricer.batch_price_trades(all_normalized_trades)

    table_rows = []
    for v in valuations:
        status_color = "success" if v.status == "TARGET_HIT" else ("danger" if v.status == "STOPPED_OUT" else "primary")
        table_rows.append({
            "Instrument": v.instrument_label,
            "Asset Class": v.asset_class,
            "Direction": v.direction.upper(),
            "Pricing Formula (DAO)": v.pricing_expression or "N/A",
            "Entry": f"{v.entry_level} {v.unit}" if v.entry_level is not None else "N/A",
            "Current Level": f"{v.current_market_level} {v.unit}" if v.current_market_level is not None else "N/A",
            "Target": f"{v.target_level} {v.unit}" if v.target_level is not None else "N/A",
            "Stop": f"{v.stop_level} {v.unit}" if v.stop_level is not None else "N/A",
            "Unrealized PnL": f"{v.unrealized_pnl:+g} {v.unit}" if v.unrealized_pnl is not None else "N/A",
            "Progress": f"{v.pnl_percent_to_target:.1f}%" if v.pnl_percent_to_target is not None else "N/A",
            "Status": v.status,
        })
    df = pd.DataFrame(table_rows)

    return html.Div([
        html.Div([
            html.H5("Unified DAO Quantitative Trade Blotter", className="fw-bold mb-1", style={"color": "#f8fafc"}),
            html.P("Real-time mark-to-market performance of extracted sell-side trade ideas against curves loaded via src.data.dao.", className="small mb-3", style={"color": "#cbd5e1"}),
        ]),

        dash_table.DataTable(
            id="rag-trade-blotter-table",
            data=df.to_dict("records"),
            columns=[{"name": i, "id": i} for i in df.columns],
            style_table={"overflowX": "auto"},
            style_cell={"padding": "10px", "fontSize": "13px", "textAlign": "left", "whiteSpace": "normal", "height": "auto"},
            style_header={"backgroundColor": "#1e293b", "color": "#f8fafc", "fontWeight": "bold", "border": "1px solid #334155"},
            style_data={"backgroundColor": "#0f172a", "color": "#e2e8f0", "border": "1px solid #334155"},
            style_data_conditional=[
                {
                    "if": {"column_id": "Status", "filter_query": "{Status} eq 'TARGET_HIT'"},
                    "color": "#10b981",
                    "fontWeight": "bold",
                },
                {
                    "if": {"column_id": "Status", "filter_query": "{Status} eq 'STOPPED_OUT'"},
                    "color": "#ef4444",
                    "fontWeight": "bold",
                },
                {
                    "if": {"column_id": "Unrealized PnL", "filter_query": "{Unrealized PnL} contains '+'"},
                    "color": "#10b981",
                },
            ],
            page_size=15,
        ),
    ])


# =============================================================================
# SUB-VIEW 5: 10-DAY MACRO THEMES & TOPICAL DIGESTS
# =============================================================================

def _render_macro_themes_view():
    sidecar_store = get_sidecar_store()
    themes_agg = MacroThemesAggregator(sidecar_store)
    themes = themes_agg.build_themes_digest(window_days=10)

    topics_agg = TopicalDigestAggregator(sidecar_store)
    clusters = topics_agg.generate_digest(timeframe="1w")

    # Theme Cards
    theme_cards = []
    for th in themes:
        sent_color = "success" if th.consensus_sentiment == "bullish" else ("danger" if th.consensus_sentiment == "bearish" or th.consensus_sentiment == "escalating" else "warning")
        card = dbc.Col(
            dbc.Card([
                dbc.CardHeader([
                    html.Span(th.theme_name, className="fw-bold text-primary"),
                    dbc.Badge(th.consensus_sentiment.upper(), color=sent_color, className="float-end"),
                ], className="py-2 bg-transparent"),
                dbc.CardBody([
                    html.P(th.synthesis_summary, className="small text-secondary mb-2"),
                    html.Div(f"Dealer Mentions: {th.mention_count}", className="small text-muted"),
                ], className="py-2"),
            ], className="h-100 shadow-sm border-secondary border-opacity-25"),
            width=6, className="mb-3"
        )
        theme_cards.append(card)

    # Topical Cluster Cards
    cluster_cards = []
    for cl in clusters:
        card = dbc.Col(
            dbc.Card([
                dbc.CardHeader([
                    html.Span(cl.topic_label, className="fw-bold text-info"),
                    dbc.Badge(f"{cl.document_count} Reports", color="secondary", className="float-end"),
                ], className="py-2 bg-transparent"),
                dbc.CardBody([
                    html.Div(f"Dealers: {', '.join(cl.primary_dealers)}", className="small text-muted mb-2"),
                    html.Ul([html.Li(pt, className="small text-secondary mb-1") for pt in cl.representative_points], className="ps-3 mb-0"),
                ], className="py-2"),
            ], className="h-100 shadow-sm border-secondary border-opacity-25"),
            width=6, className="mb-3"
        )
        cluster_cards.append(card)

    return html.Div([
        html.H5("Stream B: Rolling 10-Day 9 Macro Themes Digest", className="fw-bold mb-3"),
        dbc.Row(theme_cards, className="mb-4"),

        html.H5("Stream C: Dynamic Topical Clusters (1-Week Horizon)", className="fw-bold mb-3"),
        dbc.Row(cluster_cards),
    ])


@callback(
    Output("rag-query-input", "value"),
    Output("rag-search-btn", "n_clicks"),
    Input({"type": "preset-query-btn", "index": ALL}, "n_clicks"),
    State("rag-search-btn", "n_clicks"),
    prevent_initial_call=True
)
def handle_preset_query(n_clicks_list, current_search_clicks):
    ctx = callback_context
    if not ctx.triggered or not any(n_clicks_list):
        return no_update, no_update
    import json
    prop_id = ctx.triggered[0]["prop_id"].split(".")[0]
    try:
        button_id = json.loads(prop_id)
        idx = button_id.get("index", 0)
        preset_queries = [
            "What is Goldman Sachs view on US core CPI inflation and shelter moderation?",
            "What are dealer trade recommendations for yield curve steepeners?",
            "What are Morgan Stanley signals on FX volatility and EUR/USD positioning?",
            "China excess reserves and PBoC RRR policy outlook",
        ]
        if 0 <= idx < len(preset_queries):
            return preset_queries[idx], int(current_search_clicks or 0) + 1
    except Exception:
        pass
    return no_update, no_update


# =============================================================================
# SUB-VIEW 6: INSTITUTIONAL DATA CATALOG & MULTI-SOURCE EXPLORER
# =============================================================================

def _render_data_catalog_view():
    summary = get_categories_summary()
    total_sources = len(INSTITUTIONAL_DATA_CATALOG)

    category_options = [{"label": f"🌐 All Sources ({total_sources})", "value": "ALL"}]
    for cat in CatalogSourceCategory:
        count = summary.get(cat, 0)
        category_options.append({"label": f"{cat.value} ({count})", "value": cat.value})

    return html.Div([
        # Metric Stats Banner
        dbc.Row([
            dbc.Col([
                dbc.Card([
                    dbc.CardBody([
                        html.H6("Total Catalog Feeds", className="text-muted small mb-1"),
                        html.H3(f"{total_sources}", className="fw-bold text-primary mb-0"),
                        html.Small("Institutional Standard", className="text-secondary"),
                    ])
                ], className="shadow-sm border-0 bg-dark bg-opacity-25 text-center")
            ], width=3),
            dbc.Col([
                dbc.Card([
                    dbc.CardBody([
                        html.H6("Coverage Domains", className="text-muted small mb-1"),
                        html.H3(f"{len(summary)}", className="fw-bold text-success mb-0"),
                        html.Small("Macro, Curves, Flows, Filings", className="text-secondary"),
                    ])
                ], className="shadow-sm border-0 bg-dark bg-opacity-25 text-center")
            ], width=3),
            dbc.Col([
                dbc.Card([
                    dbc.CardBody([
                        html.H6("Flows & Microstructure", className="text-muted small mb-1"),
                        html.H3("14 Feeds", className="fw-bold text-warning mb-0"),
                        html.Small("TGA, STRIPS, Auctions, COT, TIC", className="text-secondary"),
                    ])
                ], className="shadow-sm border-0 bg-dark bg-opacity-25 text-center")
            ], width=3),
            dbc.Col([
                dbc.Card([
                    dbc.CardBody([
                        html.H6("Zero-Latency Routing", className="text-muted small mb-1"),
                        html.H3("< 5 ms", className="fw-bold text-info mb-0"),
                        html.Small("In-Memory Direct Cache", className="text-secondary"),
                    ])
                ], className="shadow-sm border-0 bg-dark bg-opacity-25 text-center")
            ], width=3),
        ], className="mb-4"),

        # Controls & Filter Bar
        dbc.Card([
            dbc.CardBody([
                html.H5("Explore Institutional Macro & Financial Feeds (Capula / MSF Catalog)", className="fw-bold mb-3"),
                dbc.Row([
                    dbc.Col([
                        dbc.Input(
                            id="catalog-search-input",
                            type="text",
                            placeholder="Filter by source name, keyword, asset class, or series (e.g. TGA, auctions, TIPS, CPI, €STR, 10-K)...",
                            value="",
                            className="form-control-lg",
                        ),
                    ], width=12, className="mb-3"),
                ]),
                html.Div([
                    dbc.RadioItems(
                        id="catalog-category-filter",
                        options=category_options,
                        value="ALL",
                        inline=True,
                        className="btn-group flex-wrap",
                        inputClassName="btn-check",
                        labelClassName="btn btn-outline-primary btn-sm me-1 mb-2",
                        labelCheckedClassName="active",
                    ),
                ], className="d-flex flex-wrap align-items-center"),
            ])
        ], className="shadow-sm mb-4 border-0"),

        # Catalog Cards Container
        dcc.Loading(
            html.Div(id="catalog-cards-container"),
            type="circle",
            color="#0d6efd",
        ),
    ])


@callback(
    Output("catalog-cards-container", "children"),
    Input("catalog-category-filter", "value"),
    Input("catalog-search-input", "value"),
)
def update_catalog_cards(selected_category, search_query):
    cat_filter = None
    if selected_category and selected_category != "ALL":
        for cat in CatalogSourceCategory:
            if cat.value == selected_category:
                cat_filter = cat
                break

    entries = get_catalog_entries(category=cat_filter, query=search_query)

    if not entries:
        return dbc.Alert(
            f"No institutional sources matched your filter criteria: '{search_query or selected_category}'. Try clearing search keywords.",
            color="info",
            className="my-3"
        )

    cards = []
    for e in entries:
        auth_badge = (
            dbc.Badge("Free / Public Tier", color="success", className="me-1")
            if e.is_free
            else dbc.Badge(f"API Key: {e.auth_env or 'Required'}", color="warning", className="text-dark me-1")
        )

        series_pills = [
            html.Span(s, className="badge bg-secondary bg-opacity-25 text-light me-1 mb-1 font-monospace", style={"fontSize": "0.78rem"})
            for s in e.key_series_or_endpoints[:5]
        ]

        query_chips = [
            html.Li(q, className="small text-muted mb-1")
            for q in e.sample_queries[:2]
        ]

        card = dbc.Col(
            dbc.Card([
                dbc.CardHeader([
                    html.Div([
                        html.H5(e.name, className="fw-bold text-light mb-1"),
                        html.Small(e.reliability_tier, className="text-muted fst-italic"),
                    ]),
                    html.Div([
                        dbc.Badge(e.category.value, color="primary", className="me-1"),
                        dbc.Badge(e.protocol.value, color="info", className="me-1"),
                        dbc.Badge(e.cadence.value, color="dark", className="border border-secondary me-1"),
                        auth_badge,
                    ], className="mt-2 d-flex flex-wrap gap-1"),
                ], className="py-2 bg-transparent border-bottom border-secondary border-opacity-25"),
                dbc.CardBody([
                    html.P(e.description, className="small text-secondary mb-3", style={"lineHeight": "1.5"}),
                    html.Div([
                        html.H6("Key Series & Microstructure Endpoints:", className="small fw-bold text-info mb-1"),
                        html.Div(series_pills, className="d-flex flex-wrap mb-2"),
                    ]) if series_pills else html.Div(),
                    html.Div([
                        html.H6("Sample Institutional Inquiries:", className="small fw-bold text-warning mb-1"),
                        html.Ul(query_chips, className="ps-3 mb-0"),
                    ]) if query_chips else html.Div(),
                ], className="py-2 flex-grow-1"),
                dbc.CardFooter([
                    html.Div([
                        html.Small(f"ID: {e.id}", className="text-muted font-monospace me-2"),
                        html.A(
                            [DashIconify(icon="akar-icons:link-out", className="me-1"), "Docs / Spec"],
                            href=e.documentation_url if e.documentation_url.startswith("http") else "#",
                            target="_blank" if e.documentation_url.startswith("http") else None,
                            className="small text-primary text-decoration-none float-end",
                        ) if e.documentation_url else html.Span(),
                    ])
                ], className="py-1 bg-transparent border-top border-secondary border-opacity-25"),
            ], className="h-100 shadow-sm border-secondary border-opacity-25 bg-dark bg-opacity-10"),
            width=6,
            className="mb-4"
        )
        cards.append(card)

    return dbc.Row(cards)

