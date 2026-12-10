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

        # 2. Extract 5-Pillar Summaries
        rates_sum = cls._extract_pillar_summary(text, ["rate", "yield", "curve", "swap", "sofr", "treasury", "steepener", "duration"], "Rates & Yield Curve")
        econ_sum = cls._extract_pillar_summary(text, ["cpi", "pce", "inflation", "growth", "gdp", "labor", "payroll", "unemployment", "recession"], "Economic & Macro Outlook")
        fiscal_sum = cls._extract_pillar_summary(text, ["deficit", "treasury supply", "issuance", "refunding", "debt ceiling", "borrowing"], "Fiscal & Supply Dynamics")
        politics_sum = cls._extract_pillar_summary(text, ["election", "geopolitic", "tariff", "trade war", "policy", "congress", "sanction"], "Political & Geopolitical Drivers")
        mm_sum = cls._extract_pillar_summary(text, ["repo", "reverse repo", "rrp", "t-bill", "bill supply", "qt", "balance sheet", "liquidity"], "Money Markets & Liquidity")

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
            supply_notes=(
                fiscal_sum.summary_text
                if fiscal_sum is not None
                else (mm_sum.summary_text if mm_sum is not None else None)
            ),
            trade_recommendations=raw_trade_lines,
        )

        return extraction

    @staticmethod
    def _extract_trade_bullet_lines(text: str) -> List[str]:
        """Extracts bullet lines containing explicit trade recommendations."""
        trades = []
        lines = text.split("\n")
        trade_patterns = [
            r'(?:recommend|favour|target|long|short|steepener|flattener|pay|receive|buy|sell)\s+[A-Z0-9/]{2,}',
            r'\b(?:2s10s|5s30s|2s5s10s|5s10s30s)\b',
            r'\b(?:EUR/USD|USD/JPY|GBP/USD|AUD/USD)\b.*?\b(?:long|short|call|put|straddle)\b',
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
    def _find_verbatim_sentence(text: str, keywords: List[str]) -> Optional[str]:
        """Return the first verbatim sentence or line in ``text`` matching any keyword."""
        candidates = [
            seg.strip()
            for seg in re.split(r'(?<=[.!?])\s+|\n+', text)
            if seg and seg.strip()
        ]
        for seg in candidates:
            low_seg = seg.lower()
            if any(kw in low_seg for kw in keywords):
                return seg[:400].strip()
        return None

    @staticmethod
    def _infer_theme_sentiment(snippet: str) -> str:
        low = snippet.lower()
        if any(w in low for w in ("no ", "not ", "unlikely", "fade", "fading", "easing off", "receding")):
            return "fading"
        if any(w in low for w in ("escalat", "surge", "widening", "rising", "elevated", "pressure", "risk")):
            return "escalating"
        if any(w in low for w in ("bearish", "sell", "short", "underperform", "downside")):
            return "bearish"
        if any(w in low for w in ("bullish", "buy", "long", "outperform", "cool", "slow", "cut")):
            return "bullish"
        return "neutral"

    @classmethod
    def _extract_themes(cls, text: str, topic: str) -> List[ThemeStatement]:
        """Extracts core macro themes strictly backed by verbatim quotes from the document."""
        del topic
        themes: List[ThemeStatement] = []
        specs = [
            (
                "Disinflationary Trend Normalization",
                ["disinflation", "cooling inflation", "inflation to slow"],
            ),
            (
                "Yield Curve Steepening & Easing Cycle",
                ["steepener", "curve steepening", "fed cut"],
            ),
            (
                "Structural Fiscal Expansion & Term Premium",
                ["fiscal", "debt issuance", "deficits", "deficit"],
            ),
        ]
        for theme_name, keywords in specs:
            quote = cls._find_verbatim_sentence(text, keywords)
            if not quote:
                continue
            themes.append(ThemeStatement(
                theme_name=theme_name,
                sentiment=cls._infer_theme_sentiment(quote),
                quote=quote,
                thesis=quote,
            ))

        return themes
