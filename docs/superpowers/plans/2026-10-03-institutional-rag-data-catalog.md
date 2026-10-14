# Institutional RAG Data Catalog & Multi-Source Architecture Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Integrate the comprehensive institutional data catalog (derived from MSF Institutional `Data_catalog1-7.png` and `agenthub1-7.png`) into Pikachu's RAG system, establishing a structured 25-source catalog registry, multi-source query planning routing, and an interactive Dash explorer tab.

**Architecture:** Create a strongly-typed data catalog schema and institutional registry module (`src/rag/schemas/data_catalog.py` & `src/rag/catalog/institutional_catalog.py`) capturing all 25 institutional sources across 6 core domains. Integrate these sources into `QueryPlanner` to recommend quantitative/flow sources alongside research citations, and expose an interactive 6th tab `🏛️ Institutional Data Catalog` in `research_rag_tab.py`.

**Tech Stack:** Python 3.10+, Dash / Dash Bootstrap Components / Dash Mantine Components, Pydantic/Dataclasses, Pytest, Playwright.

## Global Constraints

- Zero Mock / Synthetic Data Policy: All catalog metadata, endpoints, and identifiers must reflect genuine institutional APIs and data specifications (FRED, BLS, ECB, BoE, BIS, SEC EDGAR, CFTC, TreasuryDirect, Unified DAO).
- Strict Non-Breaking Dash UI: Preserve all existing tabs (Search, Sidecars, Charts, Trade Blotter, Macro Themes) and AI profile badges (`⭐ Active`, `🛡️ Backup`).
- Pure Deterministic Logic: Catalog registry lookups must execute with zero LLM runtime overhead (<5ms).

---

### Task 1: Data Catalog Schema & Institutional Registry Module

**Files:**
- Create: `src/rag/schemas/data_catalog.py`
- Create: `src/rag/catalog/institutional_catalog.py`
- Modify: `src/rag/schemas/__init__.py`
- Test: `tests/rag/test_institutional_catalog.py`

**Interfaces:**
- Consumes: None (pure data model & registry).
- Produces:
  - `CatalogSourceCategory` (Enum: MACRO_CENTRAL_BANKS, RATES_CURVES, FLOWS_MICROSTRUCTURE, CORPORATE_FILINGS, DEALER_RESEARCH, NEWS_EVENTS).
  - `AccessProtocol` (Enum: REST_API, PYTHON_DAO, SDMX_WEB_SERVICE, XBRL_API, LOCAL_STORE, RSS_STREAM).
  - `DataCatalogEntry` (Dataclass with id, name, category, protocol, auth_env, cadence, description, key_series_or_endpoints, sample_queries).
  - `INSTITUTIONAL_DATA_CATALOG: Dict[str, DataCatalogEntry]` (Registry of 25 sources).
  - `get_catalog_entries(category=None, query=None) -> List[DataCatalogEntry]`
  - `match_sources_for_query(query: str) -> List[DataCatalogEntry]`

- [ ] **Step 1: Write the failing unit tests for the data catalog registry**

Write `tests/rag/test_institutional_catalog.py` checking catalog initialization, category filtering, search keyword matching, and query source routing for key macro/rates queries.

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/rag/test_institutional_catalog.py -v`
Expected: FAIL (module not found).

- [ ] **Step 3: Implement data catalog schema and registry**

Create `src/rag/schemas/data_catalog.py` and `src/rag/catalog/institutional_catalog.py` codifying all 25 institutional sources:
1. FRED (St. Louis Fed)
2. Unified DAO / Rates DSL (Amadis)
3. Flows API (Ecotech - TGA, Z.1, STRIPS, Auctions, Bill Spreads, Buybacks, Central Bank Balances, CFTC COT, FX Hedge, Liquidity, Money Markets, FR2004, TIC)
4. BLS (Bureau of Labor Statistics)
5. ECB Data Portal (SDW)
6. Bank of England (BoE IADB)
7. Deutsche Bundesbank
8. UK ONS (Office for National Statistics)
9. Eurostat
10. BIS (Bank for International Settlements)
11. OECD Data Explorer
12. IMF (WEO & IFS)
13. World Bank (WDI)
14. Japan e-Stat & BoJ
15. Singapore MAS & data.gov.sg
16. Bank of Korea (BOK ECOS)
17. India RBI & data.gov.in
18. SEC EDGAR (XBRL & 10-K/10-Q)
19. UK Companies House
20. Japan EDINET
21. Korea DART
22. Agent Hub / MSF Research Library (Sell-Side Dealer PDFs)
23. News Wires & FinBERT Sentiment
24. Institutional Macro Calendar & Event Engine
25. Yahoo Finance / Fallback Market Data

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/rag/test_institutional_catalog.py -v`
Expected: PASS.

---

### Task 2: Query Planner Multi-Source Routing Integration

**Files:**
- Modify: `src/rag/retrieval/query_planner.py`
- Test: `tests/rag/test_query_planner_catalog.py`

**Interfaces:**
- Consumes: `match_sources_for_query` from `src.rag.catalog.institutional_catalog`.
- Produces:
  - Extended `QueryPlan` containing `suggested_data_sources: List[Dict[str, Any]]` and `suggested_flow_metrics: List[str]`.
  - Extended `RAGResponse` carrying the suggested catalog sources in `execution_plan`.

- [ ] **Step 1: Write unit test for query planner catalog routing**

Write `tests/rag/test_query_planner_catalog.py` verifying that queries regarding Treasury auctions, inflation, or ECB rates yield appropriate suggested institutional sources.

- [ ] **Step 2: Run test to verify failure / missing field**

Run: `pytest tests/rag/test_query_planner_catalog.py -v`
Expected: FAIL.

- [ ] **Step 3: Update query_planner.py to populate catalog recommendations**

In `QueryPlanner.plan_query`, invoke `match_sources_for_query(clean_q)` and attach recommended data sources and relevant flow metrics to the `QueryPlan`. Format source badges in the `RAGResponse` execution plan.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/rag/test_query_planner_catalog.py -v`
Expected: PASS.

---

### Task 3: Dash UI - Institutional Data Catalog Explorer & Search Integration

**Files:**
- Modify: `src/dash_app/tabs/research_rag_tab.py`

**Interfaces:**
- Consumes: `INSTITUTIONAL_DATA_CATALOG`, `get_catalog_entries`, `match_sources_for_query` from `src.rag.catalog.institutional_catalog`.
- Produces:
  - New tab: `🏛️ Institutional Data Catalog` in `rag-main-tabs`.
  - Live filtering by 6 category chips (All, Macro & Central Banks, Rates & Curves, Flows & Microstructure, Corporate Filings, Dealer Research & News).
  - Search input with debounce/instant filtering.
  - Interactive grid cards for all sources showing protocols, update cadences, series codes, auth status, and "Use Query" buttons.
  - In `_render_rag_search_view()`, a "Recommended Quantitative & Flow Data Feeds" badge container below the RAG response highlighting relevant catalog sources.

- [ ] **Step 1: Implement the UI tab and callbacks in `research_rag_tab.py`**

Add tab `tab-data-catalog` to `rag-main-tabs`, create `_render_data_catalog_view()`, add callback for category filtering and search queries, and update RAG search callback to display matching catalog feeds.

- [ ] **Step 2: Syntax and sanity check**

Run python compilation / lint check on `src/dash_app/tabs/research_rag_tab.py`.

---

### Task 4: End-to-End Browser UI & Playwright Verification

**Files:**
- Create: `tests/rag/verify_catalog_ui.py`

**Interfaces:**
- Connects to running Dash app at `http://localhost:8050/`.
- Verifies:
  - Tab navigation to `🏛️ Institutional Data Catalog`.
  - All 25 sources are present or filterable.
  - Category filtering works (e.g. clicking "Flows & Microstructure" shows Flows API).
  - Search filtering works (e.g. searching "Treasury" filters properly).
  - Interactive RAG search displays recommended catalog sources for a macro query.
  - 0 Dash frontend errors (`.dash-fe-error`).
  - Capture artifact screenshot: `institutional_data_catalog_ui.png`.

- [ ] **Step 1: Write and run `verify_catalog_ui.py`**
- [ ] **Step 2: Inspect screenshot and assert 0 errors**
