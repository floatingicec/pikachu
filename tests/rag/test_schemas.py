"""
Tests for RAG schemas and strict validation with Unified DAO integration.
"""

import pytest
from pydantic import ValidationError
from src.rag.schemas.dealer_report import (
    StrictDealerExtraction,
    StrictSectionSummary,
    ThemeStatement,
    KNOWN_DEALER_WHITELIST,
)
from src.rag.schemas.trade_idea import TradeNormalisation
from src.rag.schemas.hawk_dove import HawkDoveScoreExtract, EnsembleProvenance


def test_strict_dealer_extraction_valid():
    """Tests valid dealer extraction instantiation."""
    extraction = StrictDealerExtraction(
        report_title="US Daily: CPI Inflation Preview",
        date="2024-03-12",
        source="Goldman Sachs",
        authors="Abecasis, Hill",
        region="US",
        topic="Inflation",
        themes=[
            ThemeStatement(
                theme_name="Disinflation Pipeline",
                sentiment="bullish",
                thesis="Core goods and shelter will continue normalizing through 2024.",
            )
        ],
        rates_summary=StrictSectionSummary(
            summary_text="Rates expected to anchor near current levels until clear disinflation signal.",
            key_points=["Shelter moderation expected.", "Auto prices normalizing."],
            associated_trades=["Receive 2Y SOFR"],
        ),
        trade_recommendations=["Receive USD 2Y SOFR", "USD 5s30s steepener"],
    )
    assert extraction.source == "Goldman Sachs"
    assert extraction.region == "US"
    assert len(extraction.trade_recommendations) == 2


def test_trade_normalisation_schema():
    """Tests trade normalisation schema with DAO symbols and pricing expression."""
    trade = TradeNormalisation(
        asset_class="Rates Curve",
        instrument_label="USD 2s10s",
        dao_symbols=["USD_SOFR_2Y", "USD_SOFR_10Y"],
        pricing_expression="USD_SOFR_10Y - USD_SOFR_2Y",
        direction="steepener",
        sign=1,
        entry=45.0,
        target=75.0,
        stop=30.0,
        unit="bp",
        quote_convention="spread",
        priceable_claim=True,
    )
    assert trade.sign == 1
    assert trade.direction == "steepener"
    assert trade.pricing_expression == "USD_SOFR_10Y - USD_SOFR_2Y"
    assert len(trade.dao_symbols) == 2


def test_hawk_dove_abstention_gate():
    """Tests that abstaining speech sets score to None."""
    extract = HawkDoveScoreExtract(
        speaker_name="Jerome H. Powell",
        institution="Fed",
        date="2024-05-15",
        event_type="speech",
        expresses_conjuncture_view=False,
        key_phrases=["Historical overview of payment rails and digital currency architecture."],
        reasoning="Speech is educational and structural, no conjuncture view expressed.",
    )
    assert extract.score is None
    assert extract.stance is None
    assert extract.next_move is None


def test_hawk_dove_active_scoring():
    """Tests calibrated scoring on active conjuncture speech."""
    extract = HawkDoveScoreExtract(
        speaker_name="Jerome H. Powell",
        institution="Fed",
        date="2024-06-12",
        event_type="press_conference",
        expresses_conjuncture_view=True,
        key_phrases=["Policy is well-positioned", "We need greater confidence on inflation before cutting"],
        reasoning="Leans slightly hawkish, maintaining restrictive stance for longer.",
        stance="about right",
        next_move="hold",
        bias="tightening",
        score=3,
        confidence=0.90,
    )
    assert extract.score == 3
    assert extract.stance == "about right"
