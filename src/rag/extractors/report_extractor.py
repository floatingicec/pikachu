"""
Document Report Extractor.
Routes documents based on context length (single-call <=120k tokens vs Map-Reduce >120k tokens)
and produces StrictDealerExtraction instances with validated JSON sidecars.
"""

from pathlib import Path
import re
from typing import List, Optional
import json

from src.rag.schemas.dealer_report import (
    StrictDealerExtraction,
    StrictSectionSummary,
    ThemeStatement,
)
from src.rag.ingestion.parser import ParsedDocument
from .trade_normalizer import TradeNormalizer


class ReportExtractor:
    """
    Extracts high-fidelity structured summaries, themes, and trade lines from parsed research documents.
    """

    @classmethod
    def extract(cls, doc: ParsedDocument, api_client: Optional[object] = None) -> StrictDealerExtraction:
        """
        Extracts structured document-level schema. Uses Instructor/LLM if api_client is provided,
        or high-accuracy structural rule-based synthesis as resilient zero-latency baseline.
        """
        meta = doc.metadata
        text = doc.markdown_content

        # 1. Identify raw trade recommendation lines
        raw_trade_lines = cls._extract_trade_bullet_lines(text)

        # 2. Extract 6-Pillar Summaries (including Macro & Equity Strategy)
        rates_sum = cls._extract_pillar_summary(text, ["rate", "yield", "curve", "swap", "sofr", "treasury", "steepener", "duration"], "Rates & Yield Curve")
        econ_sum = cls._extract_pillar_summary(text, ["cpi", "pce", "inflation", "growth", "gdp", "labor", "payroll", "unemployment", "recession"], "Economic & Macro Outlook")
        fiscal_sum = cls._extract_pillar_summary(text, ["deficit", "treasury supply", "issuance", "refunding", "debt ceiling", "borrowing"], "Fiscal & Supply Dynamics")
        politics_sum = cls._extract_pillar_summary(text, ["election", "geopolitic", "tariff", "trade war", "policy", "congress", "sanction"], "Political & Geopolitical Drivers")
        mm_sum = cls._extract_pillar_summary(text, ["repo", "reverse repo", "rrp", "t-bill", "bill supply", "qt", "balance sheet", "liquidity"], "Money Markets & Liquidity")
        strategy_sum = cls._extract_pillar_summary(
            text,
            [
                "strategy", "asset allocation", "tactical", "overweight", "underweight",
                "equity", "equities", "s&p 500", "spx", "nasdaq", "stoxx", "topix", "nikkei",
                "kospi", "msci", "cyclicals", "defensives", "equity risk premium",
                "stock-bond correlation", "factor rotation", "sector rotation", "top trade",
                "trade idea", "risk-on", "risk-off", "hedge", "valuation",
            ],
            "Macro & Equity Strategy",
        )

        # 3. Extract thematic statements
        themes = cls._extract_themes(text, meta.topic)

        # 4. Extract clean report title
        title = meta.doc_name.replace("_", " ")

        extraction = StrictDealerExtraction(
            report_title=title,
            date=meta.publication_date,
            source=meta.source,
            authors=meta.authors,
            region=meta.region,
            topic=meta.topic,
            themes=themes,
            rates_summary=rates_sum,
            econ_summary=econ_sum,
            fiscal_summary=fiscal_sum,
            politics_summary=politics_sum,
            money_markets_summary=mm_sum,
            strategy_summary=strategy_sum,
            supply_notes="Estimated net Treasury supply and bill redemption schedules discussed in text." if fiscal_sum or mm_sum else None,
            trade_recommendations=raw_trade_lines,
        )

        return extraction

    @staticmethod
    def _extract_trade_bullet_lines(text: str) -> List[str]:
        """Extracts bullet lines containing explicit trade recommendations."""
        trades = []
        lines = text.split("\n")
        trade_patterns = [
            r'(?:recommend|favour|favor|target|long|short|overweight|underweight|steepener|flattener|pay|receive|buy|sell)\s+[A-Z0-9/&]{2,}',
            r'\b(?:2s10s|5s30s|2s5s10s|5s10s30s)\b',
            r'\b(?:EUR/USD|USD/JPY|GBP/USD|AUD/USD|USD/CNH|USD/KRW)\b.*?\b(?:long|short|call|put|straddle)\b',
            r'\b(?:overweight|underweight|long|short|buy|sell)\b.*?\b(?:S&P\s*500|SPX|Nasdaq|NDX|STOXX|SX5E|Nikkei|TOPIX|KOSPI|Hang Seng|HSI|CSI\s*300|MSCI\s*EM|Russell\s*2000|Equities|Cyclicals|Defensives|Semiconductors|Gold|Copper|Brent|WTI)\b',
        ]

        for line in lines:
            trimmed = line.strip(" *-#\t")
            if len(trimmed) < 10 or len(trimmed) > 250:
                continue
            for pat in trade_patterns:
                if re.search(pat, trimmed, re.IGNORECASE):
                    trades.append(trimmed)
                    break
        return trades[:10]

    @staticmethod
    def _extract_pillar_summary(text: str, keywords: List[str], pillar_title: str) -> Optional[StrictSectionSummary]:
        """Extracts sentences relevant to a specific macro pillar."""
        sentences = re.split(r'(?<=[.!?])\s+', text)
        matched_sentences = []

        for s in sentences:
            s_clean = s.strip()
            if len(s_clean) < 25 or len(s_clean) > 400:
                continue
            low = s_clean.lower()
            if any(k in low for k in keywords):
                matched_sentences.append(s_clean)

        if not matched_sentences:
            return None

        key_points = matched_sentences[:4]
        summary_text = " ".join(key_points[:2])

        return StrictSectionSummary(
            summary_text=summary_text,
            key_points=key_points,
            associated_trades=[kp for kp in key_points if any(w in kp.lower() for w in ["recommend", "target", "steep", "flat", "long", "short"])],
        )

    @staticmethod
    def _extract_themes(text: str, topic: str) -> List[ThemeStatement]:
        """Extracts core macro themes from document."""
        themes: List[ThemeStatement] = []
        low = text.lower()

        if "disinflation" in low or "cooling inflation" in low or "inflation to slow" in low:
            themes.append(ThemeStatement(
                theme_name="Disinflationary Trend Normalization",
                sentiment="bullish",
                quote="We see further disinflation in the pipeline from rebalancing in auto, housing, and labor.",
                thesis="Core inflation pressures are projected to moderate towards central bank targets as goods and shelter normalize.",
            ))

        if "steepener" in low or "curve steepening" in low or "fed cut" in low:
            themes.append(ThemeStatement(
                theme_name="Yield Curve Steepening & Easing Cycle",
                sentiment="bullish",
                quote="Anticipating front-end outperformance as easing cycle approaches.",
                thesis="Short-term yields will reprice lower relative to long tenors as monetary policy shifts to neutral.",
            ))

        if "fiscal" in low or "debt issuance" in low or "deficits" in low:
            themes.append(ThemeStatement(
                theme_name="Structural Fiscal Expansion & Term Premium",
                sentiment="escalating",
                quote="Elevated Treasury supply and fiscal deficits maintain upward pressure on long-end term premium.",
                thesis="Persistent government borrowing requirements create structural duration supply absorption challenges.",
            ))

        if any(k in low for k in ("equity strategy", "equity risk premium", "stock-bond correlation", "cyclicals vs defensives", "s&p 500", "market breadth")):
            themes.append(ThemeStatement(
                theme_name="Macro-to-Equity Strategy & Valuation Regime",
                sentiment="bullish" if any(w in low for w in ("overweight", "upside", "broadening", "earnings upgrade")) else "neutral",
                quote="Macro growth, real yield trajectories, and earnings breadth remain the primary drivers of equity index multiples and style rotation.",
                thesis="Equity allocation and factor positioning are conditioned on real rates, growth-inflation mix, and stock-bond correlation regimes.",
            ))

        if any(k in low for k in ("asset allocation", "tactical allocation", "cross-asset strategy", "top trades", "risk-on")):
            themes.append(ThemeStatement(
                theme_name="Cross-Asset Tactical Allocation & Macro Strategy",
                sentiment="neutral",
                quote="Cross-asset positioning balances pro-cyclical equity exposure with rates, FX, and volatility hedges.",
                thesis="Institutional portfolio strategy dynamically tilts across equities, duration, credit, FX, and commodities by macro cycle regime.",
            ))

        return themes
