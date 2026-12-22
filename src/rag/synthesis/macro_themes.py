"""
Rolling Macro Themes Aggregator.
Implements Stream B: Tracking 16 dashboard-aligned institutional investment themes
across all sell-side dealer & Vanda research over rolling 10-day analytical windows.
"""

from dataclasses import dataclass
from datetime import date, datetime, timedelta
import re
from typing import List, Dict, Optional
from .sidecar_store import SidecarStore


# 16 Institutional Investment Themes aligned to Pikachu Dashboard Desks
CORE_MACRO_THEMES: List[str] = [
    "US Fiscal Deficit & Treasury Supply Absorption",
    "Central Bank Policy Divergence (Fed vs ECB vs BoE vs BoJ)",
    "Disinflation Path, Shelter Lag & Supercore Services",
    "US Labor Market Cooling, NFP Nowcast & Wage Growth",
    "Yield Curve Steepeners, Term Premium & Swap Spreads",
    "Quantitative Tightening (QT), Bank Reserves & Repo Liquidity",
    "Cross-Currency Basis (XCCY), Futures Basis & Rates RV",
    "Singapore MAS S$NEER Policy & SORA Interbank Liquidity",
    "Korea FX Flows, BPM6 Balance of Payments, NPS & KTB",
    "India RBI Liquidity (MIBOR/TREPS), IGB & FAR Inflows",
    "China Stimulus, PBoC RRR/LPR, CFETS & Property Spillover",
    "FX Carry, Volatility Skew, BFIX & Yen Intervention Risk",
    "CTA Trend Positioning, CFTC Crowding & Retail Flows",
    "Commodities Dislocations: Oil, Gold, Copper & Agri Weather",
    "Equity Earnings, AI Capex, Semiconductors & Factor Rotation",
    "Geopolitical Fragmentation, Tariffs, Private Credit & CRE",
]

# Specific theme match keywords (used for accurate, non-noisy chunk hits)
_THEME_MATCH_KEYWORDS: Dict[str, tuple[str, ...]] = {
    CORE_MACRO_THEMES[0]: ("fiscal deficit", "treasury supply", "refunding", "qra", "auction", "issuance", "deficit"),
    CORE_MACRO_THEMES[1]: ("fomc", "ecb", "boe", "boj", "policy divergence", "rate cut", "rate hike", "central bank"),
    CORE_MACRO_THEMES[2]: ("disinflation", "shelter", "oer", "supercore", "core cpi", "core pce", "breakeven", "hicp"),
    CORE_MACRO_THEMES[3]: ("nonfarm payrolls", "nfp", "jolts", "unemployment", "eci", "labor market", "wage growth"),
    CORE_MACRO_THEMES[4]: ("steepener", "flattener", "2s10s", "5s30s", "term premium", "swap spread", "asset swap"),
    CORE_MACRO_THEMES[5]: ("quantitative tightening", "bank reserves", "rrp", "reverse repo", "tga", "repo", "balance sheet"),
    CORE_MACRO_THEMES[6]: ("xccy", "cross-currency basis", "futures basis", "ctd", "box trade", "relative value", "invoice spread"),
    CORE_MACRO_THEMES[7]: ("s$neer", "sneer", "mas policy", "sora", "singapore", "sgs", "usdsgd"),
    CORE_MACRO_THEMES[8]: ("usdkrw", "korea", "krw", "ktb", "nps", "bpm6", "bok", "kospi"),
    CORE_MACRO_THEMES[9]: ("rbi", "mibor", "treps", "igb", "usdinr", "inr", "india rates", "far"),
    CORE_MACRO_THEMES[10]: ("pboc", "china stimulus", "cfets", "cnh", "cgb", "dr007", "lpr", "rrr", "lgfv", "stock connect"),
    CORE_MACRO_THEMES[11]: ("carry trade", "fx volatility", "risk reversal", "bfix", "usdjpy", "fx intervention", "skew", "ndf"),
    CORE_MACRO_THEMES[12]: ("cta", "positioning", "crowding", "crowded", "cftc", "cot", "retail flow", "vandatrack", "deleveraging"),
    CORE_MACRO_THEMES[13]: ("wti", "brent", "crude oil", "opec", "gold", "silver", "copper", "iron ore", "natural gas", "corn", "soybeans"),
    CORE_MACRO_THEMES[14]: ("earnings", "eps", "ai capex", "semiconductor", "factor rotation", "sector rotation", "s&p 500", "nasdaq", "buyback"),
    CORE_MACRO_THEMES[15]: ("tariff", "tariffs", "geopolit", "sanction", "private credit", "commercial real estate", "cre", "refinancing"),
}

_BULLISH_TERMS = ("rally", "upside", "bullish", "strong", "surge", "beat", "outperform", "easing", "stimulus", "inflow", "tailwind")
_BEARISH_TERMS = ("selloff", "downside", "bearish", "weak", "slowdown", "miss", "underperform", "headwind", "outflow", "stress", "risk")
_ESCALATING_TERMS = ("escalat", "tariff", "deficit", "surge", "accelerat", "crowded", "widening", "tension", "spike")


def _parse_doc_date(raw: object) -> Optional[date]:
    """Parse common ISO / date publication_date values into a ``datetime.date``."""
    if raw is None:
        return None
    if isinstance(raw, datetime):
        return raw.date()
    if isinstance(raw, date):
        return raw
    txt = str(raw).strip()
    if not txt:
        return None
    head = txt[:10]
    try:
        return date.fromisoformat(head)
    except ValueError:
        pass
    for fmt in ("%Y/%m/%d", "%d %b %Y", "%d %B %Y", "%b %d, %Y", "%B %d, %Y"):
        try:
            return datetime.strptime(txt, fmt).date()
        except ValueError:
            continue
    return None


def _match_term(term: str, text_low: str) -> bool:
    if len(term) <= 4 and re.fullmatch(r"[a-z0-9]+", term):
        return bool(re.search(rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])", text_low))
    return term in text_low


def _infer_sentiment(snippets: List[str]) -> str:
    if not snippets:
        return "neutral"
    joined = " ".join(snippets).lower()
    bull = sum(joined.count(t) for t in _BULLISH_TERMS)
    bear = sum(joined.count(t) for t in _BEARISH_TERMS)
    esc = sum(joined.count(t) for t in _ESCALATING_TERMS)
    if esc >= max(2, bull, bear):
        return "escalating"
    if bull > bear + 1:
        return "bullish"
    if bear > bull + 1:
        return "bearish"
    return "neutral"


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
    Aggregates extracted themes from sidecars across a rolling 10-day horizon.
    """

    def __init__(self, sidecar_store: SidecarStore):
        self.sidecar_store = sidecar_store

    def build_themes_digest(self, window_days: int = 10, reference_date: Optional[datetime] = None) -> List[MacroThemeDigest]:
        """
        Builds cross-dealer synthesis for the 16 dashboard-aligned macro/investment themes
        over the specified rolling window.
        """
        ref_date = reference_date or datetime.now()
        cutoff = (ref_date - timedelta(days=max(1, int(window_days)))).strftime("%Y-%m-%d")
        all_docs = self.sidecar_store.list_documents()

        # Prefer documents inside the rolling window; fall back to full corpus only if window has none
        recent_docs = [d for d in all_docs if (d.get("publication_date") or "") >= cutoff]
        docs = recent_docs if recent_docs else all_docs

        # Preload document chunks once for speed
        loaded_docs = []
        for doc_summary in docs:
            doc_id = doc_summary.get("doc_id")
            if not doc_id:
                continue
            doc_data = self.sidecar_store.get_document(doc_id)
            if doc_data:
                loaded_docs.append((doc_summary, doc_data.get("chunks", [])))

        digests: List[MacroThemeDigest] = []

        for theme in CORE_MACRO_THEMES:
            contributing_dealers = set()
            quotes: List[Dict[str, str]] = []
            snippet_texts: List[str] = []
            mentions = 0
            kws = _THEME_MATCH_KEYWORDS.get(theme) or tuple(
                w.lower() for w in theme.replace("(", "").replace(")", "").replace("&", "").split() if len(w) > 3
            )

            for doc_summary, chunks in loaded_docs:
                source = doc_summary.get("source", "Unknown")
                for ch in chunks:
                    c_text = ch.get("content", "")
                    low = c_text.lower()
                    hit_count = sum(1 for kw in kws if _match_term(kw, low))
                    if hit_count >= 2 or (len(kws) <= 4 and hit_count >= 1):
                        mentions += 1
                        contributing_dealers.add(source)
                        snippet = c_text[:240].strip()
                        snippet_texts.append(snippet)
                        quotes.append({
                            "source": source,
                            "date": doc_summary.get("publication_date", ""),
                            "text": snippet + ("..." if len(c_text) > 240 else ""),
                        })
                        break

            dealers_list = sorted(contributing_dealers)
            sentiment = _infer_sentiment(snippet_texts)
            if dealers_list:
                summary_text = (
                    f"{mentions} report(s) from {len(dealers_list)} source(s) ({', '.join(dealers_list[:4])}) "
                    f"addressed this theme (tone: {sentiment})."
                )
            else:
                summary_text = "No matching dealer reports in the current rolling window."

            digests.append(MacroThemeDigest(
                theme_name=theme,
                mention_count=mentions,
                consensus_sentiment=sentiment,
                dealers_contributing=dealers_list,
                recent_quotes=quotes[:3],
                synthesis_summary=summary_text,
            ))

        digests.sort(key=lambda d: d.mention_count, reverse=True)
        return digests
