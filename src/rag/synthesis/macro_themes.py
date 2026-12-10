"""
Rolling Macro Themes Aggregator.
Implements Stream B: Tracking 9 key macro themes across all sell-side dealer research
over rolling 10-day analytical windows.
"""

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import List, Dict, Any, Optional
from .sidecar_store import SidecarStore


# The 9 Institutional Macro Themes
CORE_MACRO_THEMES = [
    "US Fiscal Deficit & Treasury Supply Absorption",
    "Central Bank Policy Divergence (Fed vs ECB vs BoJ)",
    "Disinflation Path & Shelter Lag Normalization",
    "Yield Curve Steepeners & Front-End Rate Cuts",
    "Yen Carry Trade Unwind & FX Intervention Risk",
    "Quantitative Tightening (QT) & Bank Reserves Liquidity",
    "China Stimulus & Global Cyclical Spillover",
    "Geopolitical Fragmentation, Tariffs & Supply Chains",
    "Private Credit & Commercial Real Estate Refinancing Risks",
]


def _parse_doc_date(raw: Any) -> Optional[date]:
    if raw is None:
        return None
    if isinstance(raw, datetime):
        return raw.date()
    if isinstance(raw, date):
        return raw
    txt = str(raw).strip()
    if not txt:
        return None
    try:
        return date.fromisoformat(txt[:10])
    except ValueError:
        pass
    for fmt in ("%Y/%m/%d", "%Y%m%d", "%d-%m-%Y"):
        try:
            return datetime.strptime(txt[:10], fmt).date()
        except ValueError:
            continue
    return None


@dataclass
class MacroThemeDigest:
    """Consolidated institutional perspective on a single macro theme over a rolling window."""
    theme_name: str
    mention_count: int
    consensus_sentiment: str  # "bullish", "bearish", "neutral", "escalating", "fading"
    dealers_contributing: List[str]
    recent_quotes: List[Dict[str, str]]
    synthesis_summary: str


class MacroThemesAggregator:
    """
    Aggregates extracted themes from sidecars across a rolling N-day horizon.
    """

    def __init__(self, sidecar_store: SidecarStore):
        self.sidecar_store = sidecar_store

    @staticmethod
    def _infer_consensus_sentiment(quotes: List[Dict[str, str]]) -> str:
        if not quotes:
            return "neutral"
        corpus = " ".join(q.get("text", "").lower() for q in quotes)
        esc_hits = sum(corpus.count(w) for w in ("escalat", "surge", "widen", "elevated", "pressure", "risk", "deficit", "tariff"))
        fade_hits = sum(corpus.count(w) for w in ("fad", "reced", "easing off", "abating", "unlikely", "no longer"))
        bull_hits = sum(corpus.count(w) for w in ("bullish", "buy", "long", "outperform", "cool", "disinflation", "cut"))
        bear_hits = sum(corpus.count(w) for w in ("bearish", "sell", "short", "underperform", "hike", "tighten"))
        if fade_hits > max(esc_hits, bull_hits, bear_hits) and fade_hits > 0:
            return "fading"
        if esc_hits > max(bull_hits, bear_hits) and esc_hits > 0:
            return "escalating"
        if bull_hits > bear_hits and bull_hits > 0:
            return "bullish"
        if bear_hits > bull_hits and bear_hits > 0:
            return "bearish"
        return "neutral"

    def build_themes_digest(
        self,
        window_days: int = 10,
        reference_date: Optional[datetime | date] = None,
    ) -> List[MacroThemeDigest]:
        """
        Builds cross-dealer synthesis for the 9 macro themes strictly within
        ``[reference_date - window_days, reference_date]``.
        """
        if reference_date is None:
            ref_d = datetime.now().date()
        elif isinstance(reference_date, datetime):
            ref_d = reference_date.date()
        else:
            ref_d = reference_date
        eff_window = max(0, int(window_days))
        cutoff_d = ref_d - timedelta(days=eff_window)

        all_docs = self.sidecar_store.list_documents()
        window_docs = []
        for doc_summary in all_docs:
            pub_d = _parse_doc_date(doc_summary.get("publication_date"))
            if pub_d is None:
                continue
            if cutoff_d <= pub_d <= ref_d:
                window_docs.append(doc_summary)

        digests: List[MacroThemeDigest] = []

        for theme in CORE_MACRO_THEMES:
            contributing_dealers = set()
            quotes: List[Dict[str, str]] = []
            mentions = 0
            theme_keywords = [
                w.lower()
                for w in theme.replace("(", "").replace(")", "").replace("&", "").replace(",", "").split()
                if len(w) > 3
            ]

            for doc_summary in window_docs:
                doc_data = self.sidecar_store.get_document(doc_summary["doc_id"])
                if not doc_data:
                    continue

                source = doc_summary["source"]
                chunks = doc_data.get("chunks", [])

                for ch in chunks:
                    c_text = ch.get("content", "")
                    low = c_text.lower()
                    if sum(1 for kw in theme_keywords if kw in low) >= 2:
                        mentions += 1
                        contributing_dealers.add(source)
                        snippet = c_text[:220].strip()
                        if len(c_text.strip()) > 220:
                            snippet += "..."
                        quotes.append({
                            "source": source,
                            "date": str(doc_summary.get("publication_date", "")),
                            "text": snippet,
                        })
                        break

            dealers_list = sorted(contributing_dealers)
            if mentions == 0:
                sentiment = "neutral"
                summary_text = (
                    f"No dealer commentary matched '{theme}' within the trailing "
                    f"{eff_window}-day window ending {ref_d.isoformat()}."
                )
            else:
                sentiment = self._infer_consensus_sentiment(quotes)
                summary_text = (
                    f"{len(dealers_list)} dealer(s) ({', '.join(dealers_list[:3])}) commented on {theme} "
                    f"({mentions} matched document(s) in the {eff_window}-day window ending {ref_d.isoformat()})."
                )

            digests.append(MacroThemeDigest(
                theme_name=theme,
                mention_count=mentions,
                consensus_sentiment=sentiment,
                dealers_contributing=dealers_list,
                recent_quotes=quotes[:3],
                synthesis_summary=summary_text,
            ))

        return digests
