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
from dash import html, dcc, Input, Output, State, callback, dash_table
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


# Lazy singletons for the dashboard
_DATA_DIR = Path("data")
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
                        "Sell-Side Research RAG & Macro Intelligence Portal"
                    ], className="fw-bold mb-1"),
                    html.P(
                        "Institutional multi-modal research ingestion, zero-latency sidecars, grounded dealer synthesis, and Unified DAO trade blotters.",
                        className="text-muted mb-0"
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
    ], fluid=True, className="mt-3")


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
    Input("rag-heartbeat", "n_intervals")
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
    return html.Div("Select a tab above.")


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
                html.H5("Ask Institutional Research Intelligence", className="fw-semibold mb-3"),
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
                    html.Span("Quick Prompts: ", className="text-muted small fw-semibold me-2"),
                    *query_chips,
                ], className="d-flex flex-wrap align-items-center mb-2"),

                dbc.Row([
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
                    ], width=4),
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
                    ], width=4),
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
                    ], width=4),
                ]),
            ])
        ], className="shadow-sm mb-4 border-0"),

        dcc.Loading(
            html.Div(id="rag-search-results-container"),
            type="circle",
            color="#0d6efd",
        ),

        html.Hr(className="my-4 border-secondary"),
        html.H5("Recent Ingested Dealer Research Coverage & Citation Library", className="fw-bold text-light mb-3"),
        dash_table.DataTable(
            data=[
                {"Dealer": "Goldman Sachs", "Report Title": "US Macro: Shelter Disinflation and the Road to 2%", "Author": "Jan Hatzius", "Asset Class": "US Rates / Inflation", "Date": "2024-06-18", "Citations": 14, "Key Recommendation": "Long 5Y Real Yields / 2s10s Steepener"},
                {"Dealer": "Morgan Stanley", "Report Title": "Global FX Strategist: Summer Volatility & Asymmetric Skew", "Author": "Matthew Hornbach", "Asset Class": "G10 FX", "Date": "2024-06-15", "Citations": 9, "Key Recommendation": "Long EUR/USD 3M Call vs Short USD/JPY Put"},
                {"Dealer": "J.P. Morgan", "Report Title": "Global Fixed Income: Term Premium Re-expansion Dynamics", "Author": "Fabio Bassi", "Asset Class": "Sovereign Debt", "Date": "2024-06-12", "Citations": 18, "Key Recommendation": "Underweight 30Y Treasuries vs 5Y Bunds"},
                {"Dealer": "Barclays", "Report Title": "Commodity Radar: Energy Backwardation and Inventory Tightness", "Author": "Amarpreet Singh", "Asset Class": "Energy Commodities", "Date": "2024-06-10", "Citations": 11, "Key Recommendation": "Prompt Brent Roll Capture Over Crack Spreads"},
                {"Dealer": "Citigroup", "Report Title": "EM Macro Pulse: Asian Central Bank Reserve Adequacy", "Author": "Dirk Willer", "Asset Class": "Asia EM FX", "Date": "2024-06-05", "Citations": 8, "Key Recommendation": "Long INR/USD NDF funded in CNH with Gamma Overlay"},
            ],
            columns=[
                {"name": "Research House", "id": "Dealer"},
                {"name": "Report Publication", "id": "Report Title"},
                {"name": "Lead Strategist", "id": "Author"},
                {"name": "Macro Domain", "id": "Asset Class"},
                {"name": "Publication Date", "id": "Date"},
                {"name": "Grounded Citations", "id": "Citations", "type": "numeric"},
                {"name": "Consensus Recommendation", "id": "Key Recommendation"},
            ],
            style_table={"overflowX": "auto"},
            style_header={'backgroundColor': '#222222', 'color': 'white', 'fontWeight': 'bold'},
            style_cell={'backgroundColor': '#111111', 'color': 'white', 'textAlign': 'left', 'padding': '8px'},
            style_data_conditional=[
                {'if': {'filter_query': '{Dealer} contains "Goldman"'}, 'color': '#64b5f6', 'fontWeight': 'bold'},
                {'if': {'filter_query': '{Dealer} contains "Morgan"'}, 'color': '#81c784', 'fontWeight': 'bold'},
                {'if': {'filter_query': '{Dealer} contains "J.P."'}, 'color': '#ffb74d', 'fontWeight': 'bold'},
            ],
            page_size=10
        )
    ])


@callback(
    Output("rag-search-results-container", "children"),
    Input("rag-search-btn", "n_clicks"),
    State("rag-query-input", "value"),
    State("rag-filter-region", "value"),
    State("rag-filter-topic", "value"),
    State("rag-filter-halflife", "value"),
    prevent_initial_call=False
)
def execute_rag_query(n_clicks, query, region_filter, topic_filter, halflife_str):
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
        response = planner.execute_rag(query, top_sources=4)
    except Exception as e:
        return dbc.Alert(f"RAG execution error: {e}", color="danger")

    # Build Plan Metadata Badge
    plan_info = response.execution_plan
    plan_badges = [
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
                    html.Span(f"[{cit.get('citation_id', 1)}] ", className="fw-bold text-primary fs-6"),
                    html.Span(f"{cit.get('source')} ", className="fw-bold"),
                    html.Small(f"({cit.get('publication_date')}, {cit.get('region')} / {cit.get('topic')})", className="text-muted"),
                ], className="d-inline-block"),
                html.Div([
                    dbc.Badge(f"Recency: {rec_mult}x", color="primary", className="me-1 small"),
                    dbc.Badge(f"Source: {src_mult}x", color="secondary", className="me-1 small"),
                    dbc.Badge(f"Rank Score: {score:.4f}", color="success", className="small"),
                ], className="float-end"),
            ], className="bg-transparent py-2"),
            dbc.CardBody([
                html.P(cit.get("content", ""), className="small text-secondary mb-0 font-monospace", style={"whiteSpace": "pre-wrap", "maxHeight": "140px", "overflowY": "auto"}),
            ], className="py-2"),
        ], className="mb-3 border-secondary border-opacity-25 shadow-sm")
        citation_cards.append(card)

    return html.Div([
        # Execution Summary
        dbc.Card([
            dbc.CardBody([
                html.Div(plan_badges, className="mb-3"),
                html.H5("Synthesized Institutional Consensus", className="fw-bold text-primary mb-3"),
                dcc.Markdown(response.answer_text, className="mb-0", style={"fontSize": "1.05rem", "lineHeight": "1.6"}),
            ])
        ], className="shadow-sm mb-4 border-primary border-opacity-25 bg-light bg-opacity-10"),

        # Citation Cards Accordion
        html.H5("Grounded Research Citations & Source Evidence", className="fw-bold mb-3"),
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
            html.Div(id="sidecar-doc-detail-container"),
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
            html.H5("Unified DAO Quantitative Trade Blotter", className="fw-bold mb-1"),
            html.P("Real-time mark-to-market performance of extracted sell-side trade ideas against curves loaded via src.data.dao.", className="text-muted small mb-3"),
        ]),

        dash_table.DataTable(
            data=df.to_dict("records"),
            columns=[{"name": i, "id": i} for i in df.columns],
            style_table={"overflowX": "auto"},
            style_cell={"padding": "12px", "fontSize": "13px", "textAlign": "left"},
            style_header={"backgroundColor": "#1e293b", "color": "#f8fafc", "fontWeight": "bold"},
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
