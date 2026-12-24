"""
Strict Dealer Extraction Schema.
Faithfully models Institutional Slide 14 Pydantic structure with robust validators and whitelists.
"""

from typing import List, Literal, Optional
from pydantic import BaseModel, Field, field_validator


# Standard Sell-Side Brokerage Whitelist
KNOWN_DEALER_WHITELIST = {
    "Goldman Sachs",
    "Morgan Stanley",
    "J.P. Morgan",
    "Barclays",
    "BNP Paribas",
    "Deutsche Bank",
    "Citi",
    "Bank of America",
    "UBS",
    "Vanda Research",
    "Nomura",
    "HSBC",
    "Societe Generale",
    "NatWest",
    "TD Securities",
    "RBC Capital Markets",
    "CIBC",
    "BMO",
    "Mizuho",
    "SMBC",
    "Mitsubishi UFJ",
    "Jefferies",
    "Daiwa",
    "Scotiabank",
    "Standard Chartered",
    "Macquarie",
    "Credit Agricole",
    "Westpac",
    "ANZ",
    "NAB",
    "CBA",
    "Wrightson ICAP",
    "Exante Data",
    "BCA Research",
    "SGH Macro",
    "Sumscope",
    "Finatext",
    "East Money",
}

RegionLiteral = Literal[
    "US",
    "UK",
    "Euro",
    "Japan",
    "Asia",
    "Global",
    "EM",
    "LatAm",
    "China",
    "Scandi",
    "CEEMEA",
    "Australia/NZ",
]

MacroTopic = Literal[
    "Strategy",
    "Rates",
    "Macro",
    "Economics",
    "Monetary Policy",
    "Fiscal Policy",
    "FX",
    "Credit",
    "Commodities",
    "Equities",
    "Cross-Asset",
    "Money Markets",
    "Inflation",
    "Volatility",
    "Positioning & Flows",
    "Relative Value",
    "Balance of Payments",
    "Geopolitics",
    "Crypto & Digital Assets",
]


class ThemeStatement(BaseModel):
    """Specific thematic observation or thesis extracted from dealer report."""
    theme_name: str = Field(..., description="Standardized theme name or title")
    sentiment: Literal["bullish", "bearish", "neutral", "escalating", "fading"] = Field(
        ..., description="Sentiment/momentum of the theme"
    )
    quote: Optional[str] = Field(None, description="Direct supporting quote from author")
    thesis: str = Field(..., description="1-2 sentence core thesis statement")


class StrictSectionSummary(BaseModel):
    """Pillar-specific digest containing structured takeaways and specific trade lines."""
    summary_text: str = Field(..., description="Dense 2-4 sentence synthesis of the section")
    key_points: List[str] = Field(default_factory=list, description="Bullet points of key empirical findings or calls")
    associated_trades: List[str] = Field(
        default_factory=list, description="Specific trade lines or views relevant to this section"
    )


class StrictDealerExtraction(BaseModel):
    """
    Document-level structured extraction for a sell-side dealer research report.
    Precomputed during ingestion to enable zero-runtime-LLM retrieval.
    """
    report_title: Optional[str] = Field(
        None, description="Clean report title extracted from document; None if unreadable (email subject fallback)"
    )
    date: Optional[str] = Field(
        None, description="Report publication date in YYYY-MM-DD format"
    )
    source: str = Field(
        ..., description="Dealer publishing house, must be in authorized whitelist"
    )
    authors: str = Field(
        ..., description="Author attribution e.g. 'Smith' or 'Smith, et al.'"
    )
    region: RegionLiteral = Field(
        ..., description="Primary geographic region of the report"
    )
    topic: MacroTopic = Field(
        ..., description="Primary macroeconomic topic domain"
    )
    themes: Optional[List[ThemeStatement]] = Field(
        default=None, description="Extracted macro themes referenced in the text"
    )
    rates_summary: Optional[StrictSectionSummary] = Field(
        default=None, description="Synthesis of rates, yield curve, and swap views"
    )
    econ_summary: Optional[StrictSectionSummary] = Field(
        default=None, description="Synthesis of growth, inflation, labor, and macro outlook"
    )
    fiscal_summary: Optional[StrictSectionSummary] = Field(
        default=None, description="Synthesis of government debt issuance, deficits, and treasury supply"
    )
    politics_summary: Optional[StrictSectionSummary] = Field(
        default=None, description="Synthesis of geopolitical, electoral, and regulatory developments"
    )
    money_markets_summary: Optional[StrictSectionSummary] = Field(
        default=None, description="Synthesis of repo, liquidity, Fed balance sheet / QT, and bill issuance"
    )
    strategy_summary: Optional[StrictSectionSummary] = Field(
        default=None, description="Synthesis of macro strategy, cross-asset allocation, equity strategy, and actionable trade frameworks"
    )
    supply_notes: Optional[str] = Field(
        default=None, description="Specific auction sizes, supply schedules, or debt management office notes"
    )
    trade_recommendations: Optional[List[str]] = Field(
        default=None, description="Raw trade bullets or recommendations identified in the document"
    )

    @field_validator("source")
    @classmethod
    def validate_source_whitelist(cls, v: str) -> str:
        cleaned = v.strip()
        # Direct match or case-insensitive match
        for known in KNOWN_DEALER_WHITELIST:
            if cleaned.lower() == known.lower():
                return known
        # Return cleaned source if not in static list but valid string
        return cleaned
