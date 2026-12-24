"""
Tests for Institutional RAG Data Catalog Registry & Multi-Source Routing.
Verifies coverage of 25 institutional sources derived from MSF Institutional Data Catalog architecture.
"""

import pytest
from src.rag.schemas.data_catalog import (
    CatalogSourceCategory,
    AccessProtocol,
    UpdateCadence,
    DataCatalogEntry,
)
from src.rag.catalog.institutional_catalog import (
    INSTITUTIONAL_DATA_CATALOG,
    get_catalog_entries,
    get_categories_summary,
    match_sources_for_query,
)


def test_catalog_total_sources_count():
    """Verify all 25 institutional data sources are registered."""
    assert len(INSTITUTIONAL_DATA_CATALOG) >= 25
    assert "fred" in INSTITUTIONAL_DATA_CATALOG
    assert "amadis_dao" in INSTITUTIONAL_DATA_CATALOG
    assert "flows_api" in INSTITUTIONAL_DATA_CATALOG
    assert "bls" in INSTITUTIONAL_DATA_CATALOG
    assert "ecb_sdw" in INSTITUTIONAL_DATA_CATALOG
    assert "boe_iadb" in INSTITUTIONAL_DATA_CATALOG
    assert "bundesbank" in INSTITUTIONAL_DATA_CATALOG
    assert "uk_ons" in INSTITUTIONAL_DATA_CATALOG
    assert "eurostat" in INSTITUTIONAL_DATA_CATALOG
    assert "bis" in INSTITUTIONAL_DATA_CATALOG
    assert "oecd" in INSTITUTIONAL_DATA_CATALOG
    assert "imf" in INSTITUTIONAL_DATA_CATALOG
    assert "world_bank" in INSTITUTIONAL_DATA_CATALOG
    assert "japan_estat_boj" in INSTITUTIONAL_DATA_CATALOG
    assert "singapore_mas" in INSTITUTIONAL_DATA_CATALOG
    assert "bok_ecos" in INSTITUTIONAL_DATA_CATALOG
    assert "india_rbi" in INSTITUTIONAL_DATA_CATALOG
    assert "sec_edgar" in INSTITUTIONAL_DATA_CATALOG
    assert "uk_companies_house" in INSTITUTIONAL_DATA_CATALOG
    assert "japan_edinet" in INSTITUTIONAL_DATA_CATALOG
    assert "korea_dart" in INSTITUTIONAL_DATA_CATALOG
    assert "agent_hub_research" in INSTITUTIONAL_DATA_CATALOG
    assert "news_wires" in INSTITUTIONAL_DATA_CATALOG
    assert "macro_calendar" in INSTITUTIONAL_DATA_CATALOG
    assert "yahoo_finance" in INSTITUTIONAL_DATA_CATALOG


def test_category_distribution():
    """Verify categories span all 6 institutional operational domains."""
    summary = get_categories_summary()
    assert summary[CatalogSourceCategory.MACRO_CENTRAL_BANKS] >= 8
    assert summary[CatalogSourceCategory.RATES_CURVES] >= 1
    assert summary[CatalogSourceCategory.FLOWS_MICROSTRUCTURE] >= 1
    assert summary[CatalogSourceCategory.CORPORATE_FILINGS] >= 4
    assert summary[CatalogSourceCategory.DEALER_RESEARCH] >= 1
    assert summary[CatalogSourceCategory.NEWS_EVENTS] >= 2


def test_flows_api_details():
    """Verify Flows API (Ecotech) captures all 14 institutional fixed income microstructure feeds."""
    entry = INSTITUTIONAL_DATA_CATALOG["flows_api"]
    assert entry.category == CatalogSourceCategory.FLOWS_MICROSTRUCTURE
    assert entry.protocol in [AccessProtocol.REST_API, AccessProtocol.PYTHON_DAO]
    # Check specific microstructure components in keywords or series
    desc = entry.description.lower()
    series_text = " ".join(entry.key_series_or_endpoints).lower()
    combined = desc + " " + series_text
    for component in ["tga", "strips", "auction", "cftc", "fr2004", "tic", "liquidity", "h.8"]:
        assert component in combined, f"Missing microstructure component {component} in Flows API entry"


def test_category_filtering():
    """Test filtering catalog entries by category."""
    macro_entries = get_catalog_entries(category=CatalogSourceCategory.MACRO_CENTRAL_BANKS)
    assert len(macro_entries) >= 8
    assert all(e.category == CatalogSourceCategory.MACRO_CENTRAL_BANKS for e in macro_entries)

    filing_entries = get_catalog_entries(category=CatalogSourceCategory.CORPORATE_FILINGS)
    assert len(filing_entries) >= 4
    assert any(e.id == "sec_edgar" for e in filing_entries)


def test_keyword_search():
    """Test full-text search across catalog entries."""
    inflation_entries = get_catalog_entries(query="inflation")
    assert len(inflation_entries) > 0
    ids = [e.id for e in inflation_entries]
    assert "bls" in ids or "fred" in ids

    strips_entries = get_catalog_entries(query="STRIPS")
    assert len(strips_entries) > 0
    assert any(e.id == "flows_api" for e in strips_entries)


def test_query_source_routing():
    """Test smart routing of user queries to appropriate institutional sources."""
    # 1. Treasury supply and auctions
    sources_supply = match_sources_for_query("What are the upcoming Treasury auction sizes and primary dealer allotment?")
    supply_ids = [s.id for s in sources_supply]
    assert "flows_api" in supply_ids or "macro_calendar" in supply_ids

    # 2. ECB interest rates and Eurozone inflation
    sources_ecb = match_sources_for_query("ECB deposit rate decision and Euro area HICP inflation print")
    ecb_ids = [s.id for s in sources_ecb]
    assert "ecb_sdw" in ecb_ids or "eurostat" in ecb_ids

    # 3. SEC EDGAR corporate filings
    sources_filings = match_sources_for_query("Where can I find Apple's 10-K annual report and XBRL balance sheet?")
    filings_ids = [s.id for s in sources_filings]
    assert "sec_edgar" in filings_ids

    # 4. Multi-currency sovereign curve spreads
    sources_rates = match_sources_for_query("USD SOFR and EUR ESTR 2s10s curve slope and butterfly fly")
    rates_ids = [s.id for s in sources_rates]
    assert "amadis_dao" in rates_ids or "fred" in rates_ids
