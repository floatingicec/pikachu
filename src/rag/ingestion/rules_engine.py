"""
Harvester Rules Engine.
Configurable institutional research discovery and filtering engine based on YAML rules.
Evaluates research publications against author watchlists, keyword matchers,
institutional research categories, and lookback windows across dealer portals.
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
import logging
from pathlib import Path
import re
from typing import Dict, List, Optional, Union, Any
import yaml
from dateutil import parser as date_parser

logger = logging.getLogger(__name__)

# Canonical portal mapping
PORTAL_ALIASES: Dict[str, str] = {
    "jpmm": "jpmm",
    "jpm": "jpmm",
    "jpmorgan": "jpmm",
    "jpm_markets": "jpmm",
    "citi": "citi",
    "citi_velocity": "citi",
    "citivelocity": "citi",
    "gs": "gs",
    "gs_marquee": "gs",
    "goldman": "gs",
    "goldman_sachs": "gs",
    "bnp": "bnp",
    "bnp_paribas": "bnp",
    "bnpparibas": "bnp",
    "markets360": "bnp",
    "bnp_markets360": "bnp",
    "db": "db",
    "deutsche": "db",
    "deutsche_bank": "db",
    "dbresearch": "db",
    "db_research": "db",
    "autobahn": "db",
    "ms": "ms",
    "morgan_stanley": "ms",
    "morganstanley": "ms",
    "ms_matrix": "ms",
    "ms_research": "ms",
    "matrix": "ms",
    "ubs": "ubs",
    "ubs_neo": "ubs",
    "ubsneo": "ubs",
    "neo": "ubs",
    "ubs_research": "ubs",
    "vanda": "vanda",
    "vanda_research": "vanda",
    "vandaresearch": "vanda",
    "vanda_analytics": "vanda",
    "launchpad": "vanda",
}


@dataclass
class PortalRuleConfig:
    """Strongly-typed rule configuration for an individual institutional portal."""
    enabled: bool = True
    name: str = ""
    login_url: str = ""
    research_url: str = ""
    min_download_interval_sec: float = 35.0
    max_download_interval_sec: float = 180.0
    categories: List[str] = field(default_factory=list)
    author_watchlist: List[str] = field(default_factory=list)
    keyword_watchlist: List[str] = field(default_factory=list)
    extra_research_urls: List[str] = field(default_factory=list)
    search_url_template: str = ""
    enable_watchlist_search: bool = True
    max_search_queries: int = 3
    max_lookback_days: int = 7
    max_downloads_per_run: int = 20
    exclude_single_stock: bool = True
    min_relevance_score: int = 50

    @classmethod
    def from_dict(cls, data: Dict[str, Any], default_name: str = "") -> "PortalRuleConfig":
        """Instantiate PortalRuleConfig from a dictionary, safely handling missing or extra keys."""
        if not isinstance(data, dict):
            return cls(enabled=False, name=default_name)

        return cls(
            enabled=bool(data.get("enabled", True)),
            name=str(data.get("name", default_name)),
            login_url=str(data.get("login_url", "")),
            research_url=str(data.get("research_url", "")),
            min_download_interval_sec=float(data.get("min_download_interval_sec", 35.0)),
            max_download_interval_sec=float(data.get("max_download_interval_sec", 180.0)),
            categories=list(data.get("categories") or []),
            author_watchlist=list(data.get("author_watchlist") or []),
            keyword_watchlist=list(data.get("keyword_watchlist") or []),
            extra_research_urls=list(data.get("extra_research_urls") or []),
            search_url_template=str(data.get("search_url_template", "")),
            enable_watchlist_search=bool(data.get("enable_watchlist_search", True)),
            max_search_queries=int(data.get("max_search_queries", 3)),
            max_lookback_days=int(data.get("max_lookback_days", 7)),
            max_downloads_per_run=int(data.get("max_downloads_per_run", 20)),
            exclude_single_stock=bool(data.get("exclude_single_stock", True)),
            min_relevance_score=int(data.get("min_relevance_score", 50)),
        )


def _keyword_matches(keyword: str, text_lower: str) -> bool:
    """
    Matches a watchlist keyword against lowercased text.
    Uses word boundaries for short acronyms (<= 4 alphanumeric chars, e.g. 'FX', 'QT', 'AI',
    'MAS', 'SORA', 'CTA', 'COT', 'BFIX') to prevent false-positive substring hits.
    """
    k_norm = (keyword or "").strip().lower()
    if not k_norm or not text_lower:
        return False
    # Short plain alphanumeric tokens require boundary matching
    if len(k_norm) <= 4 and re.fullmatch(r"[a-z0-9]+", k_norm):
        return bool(re.search(rf"(?<![a-z0-9]){re.escape(k_norm)}(?![a-z0-9])", text_lower))
    return k_norm in text_lower


# Macro / cross-asset / index / equity-strategy titles that must NEVER be flagged as single-stock
_MACRO_STRATEGY_EXEMPT_RE = re.compile(
    r"\b(?:"
    r"macro\s+strategy|global\s+macro|macro\s+at\s+a\s+glance|macro\s+themes?|macro\s+outlook|"
    r"macro\s+quant|early\s+morning\s+reid|equity\s+strategy|index\s+strategy|tactical\s+equity|"
    r"equity\s+positioning|strategy\s+in\s+style|portfolio\s+strategy|cross[\s-]asset|"
    r"asset\s+allocation|tactical\s+allocation|weekly\s+warm[\s-]up|quant\s+matters|marfa|"
    r"global\s+data\s+watch|economic\s+notes|economics\s+weekly|economic\s+briefing|"
    r"economics\s+analyst|daily\s+economic|fomc|monetary\s+policy|central\s+bank|"
    r"yield\s+curve|rates\s+strategy|rates\s+trader|fx\s+strategy|fx\s+options|fx\s+vol|"
    r"credit\s+snapshot|credit\s+strategy|credit\s+trader|credit\s+derivatives|cmbs|agency\s+mbs|"
    r"cta\s+tracker|risk\s+premium|retail\s+etf\s+flows?|retail\s+flows?|fund\s+flows?|"
    r"s&p\s*500|stoxx|topix|nikkei|kospi|hang\s+seng|csi\s*300|msci\s+em|taiex|nifty\s*50|"
    r"chartbook|data\s+trackers|balance\s+of\s+payments|fiscal\s+deficit|treasury\s+supply|"
    r"global\s+metals|commodit(?:y|ies)\s+strategy|emerging\s+markets\s+strategy|holt\s+emerging"
    r")\b",
    re.IGNORECASE,
)

# Parenthesized acronyms that are macro/market concepts, NOT single-stock tickers
_NON_TICKER_ACRONYMS = {
    "US", "USA", "UK", "EU", "EA", "EZ", "EM", "DM", "FX", "QT", "QE", "AI", "ML",
    "CPI", "PCE", "PPI", "GDP", "PMI", "ISM", "NFP", "ECI", "OER", "JOLTS",
    "FOMC", "FED", "ECB", "BOE", "BOJ", "RBI", "MAS", "BOK", "RBA", "RBNZ", "PBOC", "SNB", "BOC", "CNB",
    "CTA", "COT", "CFTC", "XCCY", "SORA", "SOFR", "ESTR", "SONIA", "TONA", "MIBOR", "TREPS", "RRP", "TGA",
    "CRE", "IG", "HY", "CLO", "MBS", "CMBS", "ABS", "ETF", "ETFS", "NAV", "EPS", "PE", "ERP", "TAA", "RV",
    "SPX", "NDX", "RTY", "SX5E", "NKY", "TPX", "HSI", "VIX", "MOVE", "DXY", "WTI", "OPEC", "LNG", "XAU",
    "G10", "G7", "G20", "AXJ", "EMEA", "CEEMEA", "LATAM", "ASEAN", "APAC", "MENA", "EU27",
    "USD", "EUR", "JPY", "GBP", "CHF", "AUD", "NZD", "CAD", "CNY", "CNH", "RMB", "SGD", "KRW", "INR", "TWD", "HKD", "MXN", "BRL",
    "KTB", "IGB", "CGB", "JGB", "UST", "SGS", "BTP", "OAT", "YCC", "RRR", "LPR", "MLF", "LGFV", "NPS", "BPM6", "CFETS",
    "BFIX", "NDF", "ATM", "OTM", "ITM", "IV", "RV", "VOL", "VAR", "XVA", "CVA", "FVA", "MVA", "Basel", "SACCR",
    "Q1", "Q2", "Q3", "Q4", "1Q", "2Q", "3Q", "4Q", "FY", "YOY", "QOQ", "MOM", "SAAR", "SA", "NSA",
    "BUY", "SELL", "HOLD", "NEW", "OLD", "ALL", "NET", "EX", "VS", "PDF", "PPT", "USD",
}

# Exchange-qualified equity ticker (dot or underscore separated): e.g. APP.O, NKE.N, 0081.HK, 6465.T, 285A.T, NOVN.S, ABEV3.SA, 300308.SZ
_EXCHANGE_TICKER_RE = re.compile(
    r"(?:^|[\s(_:/-])(?:"
    r"[A-Z]{2,5}[._](?:O|N|K|S|HK|T|L|PA|DE|AS|MI|SW|TO|AX|KS|KQ|NS|BO|SS|SZ|TW|SI|ST|BR|SA|MC|CO|HE|OL|VI|WA)"
    r"|[A-Z]{2,5}\d[._](?:SA|MX|HK|T)"
    r"|\d{3,6}[A-Z]?[._](?:HK|T|KS|KQ|TW|SS|SZ|SI)"
    r")(?:$|[\s)_:/,-])"
)

# Parenthesized equity ticker: e.g. (DIS), (ARQT), (VTRS), (AXON), (CARS), (SGRY), (CCL), (HEI), (SPCX)
_PAREN_TICKER_RE = re.compile(r"\(([A-Z]{2,5}(?:\.[A-Z]{1,2})?|\d{3,6}[A-Z]?\.[A-Z]{1,2})\)")

# Explicit single-stock dealer series / action templates
_SINGLE_STOCK_TEMPLATE_RE = re.compile(
    r"(?:"
    r"\bubs\s+fast\s+take\b|\bfirst\s+read\b|\bmodel\s+update\b|\bpost\s+10[\s-][qk]\b|"
    r"\breiterate\s+(?:buy|sell|neutral|overweight|underweight)\b|"
    r"\binitiating\s+coverage\b|\braising\s+estimates\s+and\s+price\s+target\b|"
    r"\bupdating\s+estimates\s+after\s+earnings\b|\bprofit\s+warning\b|"
    r"\bpatent\s+litigation\b|\bfda\s+(?:clears|approves|approval)\b|\bphase\s+[123]\s+trial\b|"
    r"\bannounces\s+buyback\s+program\b|\bshare\s+placement\b|\bto\s+be\s+acquired\s+by\b|"
    r"\bf?[1-4]q\d{2}\s+(?:preview|review|results)\b|"
    r"\b(?:upgrade|downgrade)\s+to\s+(?:buy|sell|neutral|outperform|underperform)\b|"
    r"\bmgmt\s+commentaries\b|\bprice\s+target\s+(?:to|at|raised|cut)\b|\bnew\s+h[\s-]share\s+incentive\s+plan\b|"
    r"\bupdating\s+models\b"
    r")",
    re.IGNORECASE,
)

# Company legal entity suffix followed by ticker or colon/company action
_CORP_ENTITY_RE = re.compile(
    r"\b(?:Inc\.?|Corp\.?|Corporation|Ltd\.?|Limited|PLC|SpA|PJSC|Biotherapeutics|Pharmaceuticals|Therapeutics|Enterprises)\b"
    r"|(?<!Core\s)\bHoldings\b(?=\s+(?:[A-Z0-9]{2,6}\b|announces|reports|limited|ltd|inc|corp|:))",
    re.IGNORECASE,
)
_CORP_ACTION_RE = re.compile(
    r"(?::|\b(?:buy|sell|neutral|preview|review|results|earnings|guidance|ebit|ebitda|revenue|margin|margins|"
    r"lfl|orders|approval|approved|acquires|acquisition|proxy|broadband|litigation|trial|dividend|buyback|"
    r"incentive|placement|target|estimates|quarter|fy\d{2}e?|1q\d{2}|2q\d{2}|3q\d{2}|4q\d{2})\b)",
    re.IGNORECASE,
)
_SINGLE_STOCK_CATEGORIES = (
    "company research",
    "single stock",
    "single-stock",
    "company update",
    "company note",
    "corporate research",
    "stock research",
    "company flash",
    "first read",
    "fast take",
)

# 5-Layer AI Cake Bellwether Allowlist (Energy/Power -> Chips/HBM/Optical -> Cloud/Hyperscalers/Space -> Models -> AI Apps)
# Single-stock research on these AI-cycle bellwethers is macro-relevant and intentionally preserved.
AI_CHAIN_TICKERS = {
    # Layer 1: Power, Grid, Nuclear & Cooling
    "CEG", "VST", "GEV", "VRT", "ETN", "TLN", "OKLO", "CCJ", "NRG", "SMR",
    # Layer 2: Silicon, Foundry, Semicap, HBM/Memory & Optical/Networking
    "NVDA", "TSM", "AVGO", "AMD", "MRVL", "ARM", "INTC", "ASML", "MU",
    "AMAT", "LRCX", "KLAC", "ANET", "COHR", "ALAB", "CRDO", "SMCI", "SNPS", "CDNS",
    # Layer 3: Hyperscalers, Cloud, Data Centers & Orbital/Connectivity
    "MSFT", "GOOG", "GOOGL", "AMZN", "META", "ORCL", "SPCX", "CRWV", "NBIS", "EQIX", "DLR", "BABA", "BIDU",
    # Layer 5: Frontier Enterprise & Physical AI Applications
    "AAPL", "TSLA", "PLTR", "NOW", "CRM", "SNOW", "CRWD", "PANW", "SAP",
}

_AI_CHAIN_EXCHANGE_TICKER_RE = re.compile(
    r"(?:^|[\s(_:/-])(?:"
    r"2330[._]TW|000660[._]KS|005930[._]KS|285A[._]T|8035[._]T|6857[._]T|"
    r"300308[._]SZ|3308[._]HK|688825[._]SS|2317[._]TW|2382[._]TW|9988[._]HK|0700[._]HK|"
    r"SU[._]PA|ENR[._]DE|ASML[._](?:AS|O)|MU[._]O|NVDA[._]O|MSFT[._]O|GOOG[._]O|GOOGL[._]O|"
    r"AMZN[._]O|META[._]O|ORCL[._]N|AVGO[._]O|AMD[._]O|MRVL[._]O|ARM[._]O|TSM[._]N|"
    r"ANET[._]N|VRT[._]N|CEG[._]O|VST[._]N|GEV[._]N|PLTR[._]O|TSLA[._]O|AAPL[._]O"
    r")(?:$|[\s)_:/,-])",
    re.IGNORECASE,
)

_AI_CHAIN_NAME_RE = re.compile(
    r"\b(?:"
    # Layer 1: Power / Grid / Cooling
    r"constellation\s+energy|vistra|ge\s+vernova|vertiv|schneider\s+electric|siemens\s+energy|talen\s+energy|oklo|cameco|"
    # Layer 2: Chips / Foundry / Semicap / Memory / Optical
    r"nvidia|tsmc|taiwan\s+semiconductor|broadcom|marvell|asml|micron|sk\s+hynix|samsung\s+electronics|"
    r"kioxia|cxmt|changxin|applied\s+materials|lam\s+research|tokyo\s+electron|advantest|"
    r"arista\s+networks|innolight|astera\s+labs|credo\s+technology|super\s+micro|hon\s+hai|foxconn|quanta\s+computer|"
    # Layer 3: Hyperscalers / Cloud / Orbital / Data Centers
    r"microsoft|alphabet|amazon\s+web\s+services|oracle|spacex|space\s+exploration\s+technologies|"
    r"coreweave|nebius|equinix|digital\s+realty|alibaba|tencent|bytedance|baidu|"
    # Layer 4: Frontier AI Labs / Models
    r"openai|anthropic|deepseek|xai\b|mistral\s+ai|"
    # Layer 5: Enterprise & Physical AI
    r"palantir|servicenow|snowflake|databricks|tesla|apple\s+inc"
    r")\b",
    re.IGNORECASE,
)


def is_ai_chain_bellwether(
    title: str,
    tags: Optional[List[str]] = None,
    summary: str = "",
) -> bool:
    """
    Returns True if a report focuses on a 5-Layer AI Cake bellwether company
    (Power/Cooling, Chips/Foundry/HBM/Optical, Hyperscalers/Cloud/SpaceX, Frontier Models, AI Apps).
    """
    raw = (title or "").strip()
    if not raw:
        return False
    clean = re.sub(r"^(?:jpmm|citi|gs|bnp|db|ms|ubs|vanda)[_\s]+[A-Za-z0-9\-]+[_\s]+", "", raw, flags=re.IGNORECASE)
    space = clean.replace("_", " ")

    if _AI_CHAIN_NAME_RE.search(space):
        return True
    if _AI_CHAIN_EXCHANGE_TICKER_RE.search(clean) or _AI_CHAIN_EXCHANGE_TICKER_RE.search(space):
        return True
    # Check parenthesized or standalone uppercase ticker tokens (case-sensitive so 'arm'/'now'/'meta' words don't false-match)
    for m in re.finditer(r"(?:^|[\s(_:/-])([A-Z]{2,5})(?:\.[A-Z]{1,2})?(?:$|[\s)_:/,-])", clean):
        if m.group(1) in AI_CHAIN_TICKERS:
            return True
    if tags:
        tag_str = " ".join(str(t) for t in tags if t)
        if _AI_CHAIN_NAME_RE.search(tag_str) or _AI_CHAIN_EXCHANGE_TICKER_RE.search(tag_str):
            return True
    return False


def is_single_stock_research(
    title: str,
    category: str = "",
    tags: Optional[List[str]] = None,
    summary: str = "",
) -> bool:
    """
    Returns True when a report appears to be single-company / single-stock equity research
    rather than macro, cross-asset, index, equity-strategy, or 5-Layer AI Cake bellwether research.
    """
    raw_title = (title or "").strip()
    if not raw_title:
        return False

    # Normalize underscores from filenames into spaces while keeping original for ticker checks
    clean_title = re.sub(r"^(?:jpmm|citi|gs|bnp|db|ms|ubs|vanda)[_\s]+[A-Za-z0-9\-]+[_\s]+", "", raw_title, flags=re.IGNORECASE)
    space_title = clean_title.replace("_", " ")

    # 1. Never block genuine macro / cross-asset / equity-strategy / index reports
    if _MACRO_STRATEGY_EXEMPT_RE.search(space_title):
        return False

    # 1b. Preserve 5-Layer AI Cake bellwether single stocks (NVDA, GOOG, MSFT, ORCL, SPCX, TSM, MU, VRT, CEG, etc.)
    if is_ai_chain_bellwether(raw_title, tags=tags, summary=summary):
        return False

    # 2. Explicit single-stock portal category
    cat_low = (category or "").strip().lower()
    if cat_low and any(sc in cat_low for sc in _SINGLE_STOCK_CATEGORIES):
        return True

    # 3. Exchange-qualified ticker in title (e.g. APP.O, NKE.N, 0081.HK, 6465.T, NOVN.S, ABEV3.SA)
    if _EXCHANGE_TICKER_RE.search(clean_title) or _EXCHANGE_TICKER_RE.search(space_title):
        return True

    # 4. Parenthesized single-stock ticker like (DIS), (ARQT), (VTRS), (AXON), (CARS), (COST)
    for m in _PAREN_TICKER_RE.finditer(space_title):
        tok = m.group(1).upper()
        if "." in tok:
            return True
        if tok not in _NON_TICKER_ACRONYMS:
            return True

    # 5. Dealer single-stock note templates (UBS Fast Take, First Read, Model Update, 4Q26 preview, etc.)
    if _SINGLE_STOCK_TEMPLATE_RE.search(space_title):
        return True

    # 6. Company legal suffix + ticker-like uppercase token (e.g. "Walt Disney Co DIS", "Heico Corp HEI")
    if re.search(r"\b(?:Inc|Corp|Co|Holdings|Ltd|PLC|Group|Enterprises|Biotherapeutics|Pharmaceuticals|Therapeutics|Bank|PJSC)\.?\s+([A-Z]{2,5})\b", space_title):
        m_tk = re.search(r"\b(?:Inc|Corp|Co|Holdings|Ltd|PLC|Group|Enterprises|Biotherapeutics|Pharmaceuticals|Therapeutics|Bank|PJSC)\.?\s+([A-Z]{2,5})\b", space_title)
        if m_tk and m_tk.group(1) not in _NON_TICKER_ACRONYMS:
            return True

    # 7. Company legal entity suffix paired with company-specific action/colon framing (or explicit PLC/Biotherapeutics)
    if _CORP_ENTITY_RE.search(space_title) and (
        _CORP_ACTION_RE.search(space_title)
        or bool(re.search(r"\b(?:plc|biotherapeutics|therapeutics|pjsc|spa)\b", space_title, re.IGNORECASE))
    ):
        return True

    # 8. Check tags for explicit single-stock markers when title isn't macro-exempt
    if tags:
        tag_joined = " ".join(str(t) for t in tags if t).lower()
        if any(sc in tag_joined for sc in _SINGLE_STOCK_CATEGORIES):
            return True

    return False


# =============================================================================
# PRE-DOWNLOAD MACRO / STRATEGY / AI-5-LAYER RELEVANCE SCORER (0 - 100)
# =============================================================================

_REL_CORE_MACRO_RE = re.compile(
    r"\b(?:"
    r"fomc|federal\s+reserve|fed\b|ecb\b|boe\b|boj\b|pboc|rbi\b|mas\b|bok\b|rba\b|rbnz|snb\b|boc\b|selic|mpc\b|"
    r"cpi\b|pce\b|core\s+pce|ppi\b|hicp|inflation|disinflation|shelter|oer\b|supercore|"
    r"gdp\b|real\s+gdp|pmis?\b|flash\s+pmis?|ism\b|nfp\b|payrolls|jolts|eci\b|labor\s+market|unemployment|"
    r"fiscal|budget\s+plan|spending\s+expansion|deficit|treasury\s+supply|bond\s+issuance|refunding|qra\b|"
    r"qt\b|quantitative\s+tightening|rrp\b|reverse\s+repo|repo\b|bank\s+reserves|tga\b|liquidity|"
    r"yield\s+curve|steepener|flattener|2s10s|5s30s|term\s+premium|swap\s+spread|xccy|cross[\s-]currency\s+basis|"
    r"sofr\b|estr\b|sonia\b|tona\b|sora\b|s\$neer|sneer|cfets|mibor|treps|dr007|lpr\b|rrr\b|ktb\b|igb\b|cgb\b|jgb\b|"
    r"balance\s+of\s+payments|current\s+account|terms\s+of\s+trade|capital\s+flows?|tariff|tariffs|"
    r"macro\s+at\s+a\s+glance|economics?\s+analyst|economic\s+notes|economics\s+weekly|global\s+macro|"
    r"global\s+data\s+watch|early\s+morning\s+reid|data\s+trackers|economic\s+strength|economic\s+surprise|"
    r"monetary\s+easing|monetary\s+policy|rate\s+cut|rate\s+hike|hawkish|dovish|neutral\s+rate|"
    r"4q\s+growth|1q\s+growth|core\s+inflation|yen\b|dollar\b|dxy\b|currency|currencies"
    r")\b",
    re.IGNORECASE,
)

_REL_MARKETS_STRATEGY_RE = re.compile(
    r"\b(?:"
    r"macro\s+strategy|equity\s+strategy|cross[\s-]asset|asset\s+allocation|tactical\s+allocation|"
    r"tactical\s+equity|index\s+strategy|portfolio\s+strategy|strategy\s+in\s+style|weekly\s+warm[\s-]up|"
    r"quant\s+matters|chartbook|marfa|flow\s+matters|10\s+questions|15\s+lessons|2018\s+analog|"
    r"positioning|ctas?\b|cftc|cot\b|crowded\s+shorts?|retail\s+flows?|etf\s+flows?|fund\s+flows?|bond\s+funds?|"
    r"risk\s+premium|equity\s+risk\s+premium|stock[\s-]bond\s+correlation|market\s+breadth|factor\s+rotation|sector\s+rotation|"
    r"fx\b|fx\s+options|strike\s+maps?|fx\s+macro|fx\s+quant|fx\s+carry|carry\s+trade|dividend\s+signals?|"
    r"volatility|risk\s+reversal|skew\b|gamma\b|options\s+demand|vix\b|bfix|ndf\b|"
    r"s&p\s*500|spx\b|nasdaq|ndx\b|stoxx|sx5e|topix|nikkei|kospi|hang\s+seng|csi\s*300|msci\s+em|index\s+roundup|"
    r"covered\s+bonds|ssa\b|credit\s+growth|credit\s+snapshot|credit\s+strategy|credit\s+trader|credit\s+derivatives|"
    r"investment\s+grade|leveraged\s+loans|cmbs|agency\s+mbs|sovereign\s+debt|local\s+debt|rates\s+strategy|rates\b|"
    r"global\s+metals|metals\s*&?\s*mining|commodit(?:y|ies)|crude\s+oil|brent\b|wti\b|opec|gold\b|silver\b|copper\b|iron\s+ore|lng\b|"
    r"eurusd|usdjpy|gbpusd|usdkrw|usdcnh|usdsgd|usdinr|global\s+rates|eur\b|usd\b|krw\b|jpy\b|cnh\b"
    r")\b",
    re.IGNORECASE,
)

_REL_AI_CYCLE_RE = re.compile(
    r"\b(?:"
    r"ai\s+price|ai\s+capex|ai\s+infrastructure|ai\s+data\s+center|scaling\s+intelligence|"
    r"anthropic|openai|deepseek|nvidia|nvda|semiconductors?|semis\b|chip\s+bill|cowos|hbm\b|gpu\b|blackwell|"
    r"power\s+transformer|grid\s+tech|data\s+center\s+power|nuclear\s+ppa|liquid\s+cooling|"
    r"spacex|spcx|smart\s+driving|autonomous\s+vehicles?|robotics|humanoid|hyperscalers?|foundry|tsmc|micron|kioxia|innolight|cxmt"
    r")\b",
    re.IGNORECASE,
)

# Narrow micro-subsector / single-industry / untickered company-noise patterns to penalize heavily
_REL_MICRO_NICHE_NOISE_RE = re.compile(
    r"\b(?:"
    r"hy\s+building\s+products|hy\s+chemicals|hy\s+industrials|hy\s+other\s+industrials|hy\s+packaging|"
    r"hy\s+gaming|hy\s+lodging|hy\s+retail\s+consumer|hy\s+healthcare|hy\s+autos|hy\s+media|hy\s+telecom|"
    r"the\s+weekly\s+shop|the\s+weekly\s+spin|daily\s+fibre|eu\s+telcos|vod\s+vega|wsale\s+fibre|"
    r"weekly\s+capacity\s+monitor|airline\s+schedulers|airline\s+earnings|airline\s+retirement|japan\s+transportation|"
    r"insurance\s+mgas|business\s+information\s+services|internet\s+comps|on\s+the\s+radar|"
    r"the\s+kitchen\s+sink|convenience\s+stores|food\s+producers|food\s+manufacturers|food\s*&?\s*beverages\s+clippings|"
    r"auto\s+manufacturers\s+data\s+flash|latin\s+america\s+financials.*daily\s+statement|"
    r"sportswear\s+industry|diesel\s+subsidy|obesity\s+prescription|eli\s+lilly|"
    r"jenoptik|disposal\s+under\s+the\s+ceo|merlin\s+entertainments|prio\s+hat[\s-]trick|"
    r"gaming\s+lodging\s+and\s+leisure|building\s+products\s+weekly"
    r")\b",
    re.IGNORECASE,
)

_REL_MINOR_EM_ONLY_RE = re.compile(
    r"\b(?:ecuador|paraguay|uruguay|bolivia|guatemala|costa\s+rica|el\s+salvador|kenya|ghana|zambia|sri\s+lanka)\b",
    re.IGNORECASE,
)


def score_report_relevance(
    title: str,
    category: str = "",
    authors: Optional[List[str]] = None,
    tags: Optional[List[str]] = None,
    summary: str = "",
    watched_authors: Optional[List[str]] = None,
    from_subscription: bool = False,
) -> tuple[int, List[str]]:
    """
    Computes a deterministic 0-100 relevance score for a candidate research report
    aligned to Macro, Central Banks, Rates/FX/Credit/Commodities, Cross-Asset & Equity Strategy,
    and 5-Layer AI Cake bellwethers. Penalizes non-AI single stocks and narrow micro-subsector noise.
    """
    raw_title = (title or "").strip()
    if not raw_title:
        return 0, ["empty_title"]

    clean_title = re.sub(
        r"^(?:jpmm|citi|gs|bnp|db|ms|ubs|vanda)[_\s]+[A-Za-z0-9\-]+[_\s]+",
        "",
        raw_title,
        flags=re.IGNORECASE,
    ).replace("_", " ")
    meta_text = " ".join(
        part for part in (
            " ".join(str(t) for t in (tags or []) if t),
            (summary or "")[:600],
        )
        if part
    )

    ai_bell = is_ai_chain_bellwether(raw_title, tags=tags, summary=summary)
    single_stk = is_single_stock_research(raw_title, category=category, tags=tags, summary=summary)

    t_macro = len(set(m.group(0).lower() for m in _REL_CORE_MACRO_RE.finditer(clean_title)))
    t_mkt = len(set(m.group(0).lower() for m in _REL_MARKETS_STRATEGY_RE.finditer(clean_title)))
    t_ai = len(set(m.group(0).lower() for m in _REL_AI_CYCLE_RE.finditer(clean_title)))

    m_macro = len(set(m.group(0).lower() for m in _REL_CORE_MACRO_RE.finditer(meta_text))) if meta_text else 0
    m_mkt = len(set(m.group(0).lower() for m in _REL_MARKETS_STRATEGY_RE.finditer(meta_text))) if meta_text else 0
    m_ai = len(set(m.group(0).lower() for m in _REL_AI_CYCLE_RE.finditer(meta_text))) if meta_text else 0

    niche_hits = sorted(set(m.group(0).lower() for m in _REL_MICRO_NICHE_NOISE_RE.finditer(clean_title)))

    score = 22
    reasons: List[str] = []

    if t_macro:
        score += min(48, 28 + t_macro * 10)
        reasons.append(f"macro_title({t_macro})")
    if t_mkt:
        score += min(44, 24 + t_mkt * 9)
        reasons.append(f"mkt_strat_title({t_mkt})")
    if t_ai or ai_bell:
        score += min(64, 38 + max(t_ai, 1) * 7 + (8 if ai_bell else 0))
        reasons.append(f"ai_5layer({max(t_ai, 1)})")

    if m_macro or m_mkt or m_ai:
        meta_pts = min(32, m_macro * 14 + m_mkt * 14 + m_ai * 16)
        score += meta_pts
        reasons.append(f"meta_signal({m_macro + m_mkt + m_ai})")

    # Specific macro/strategy category boost (never for bare 'Equity' or 'Research')
    cat_low = (category or "").strip().lower()
    if any(
        k in cat_low
        for k in (
            "macro", "economic", "rates", "fixed income", "fx", "foreign exchange",
            "cross-asset", "asset allocation", "equity strategy", "quantitative strategy",
            "positioning", "volatility", "commodit", "credit strategy", "emerging markets",
        )
    ):
        score += 12
        reasons.append("macro_cat")

    # Watched strategist/economist bonus
    if authors and watched_authors:
        for a in authors:
            a_norm = (a or "").strip().lower()
            if not a_norm:
                continue
            if any(
                (w_norm := w.strip().lower())
                and (a_norm == w_norm or w_norm in a_norm or (len(a_norm) >= 3 and a_norm in w_norm))
                for w in watched_authors
            ):
                score += 18
                reasons.append("watched_author")
                break

    # Modest subscription tie-breaker (only when NOT flagged as noise/single-stock)
    if from_subscription and not niche_hits and not single_stk:
        score += 6
        reasons.append("subscription")

    # Penalties for non-AI single stock, narrow micro-subsector noise, and minor EM-only notes
    if single_stk and not ai_bell:
        score -= 60
        reasons.append("PENALTY:single_stock")
    if niche_hits and not ai_bell:
        score -= 55
        reasons.append(f"PENALTY:micro_niche({','.join(niche_hits[:2])})")
    if _REL_MINOR_EM_ONLY_RE.search(clean_title) and t_mkt == 0 and not ai_bell:
        score -= 22
        reasons.append("PENALTY:minor_em_only")

    score = max(0, min(100, int(round(score))))
    return score, reasons


class HarvesterRulesEngine:
    """
    Configurable rules engine for multi-dealer research ingestion.
    Evaluates portal enable flags, author watchlists, category filters,
    keyword matches, and publication age lookback limits.
    """

    def __init__(self, config_path: Optional[Union[str, Path]] = None):
        """
        Initializes the rules engine.
        Defaults to HARVESTER_RULES_PATH (config/harvester_rules.yaml under project root).
        """
        if config_path is not None:
            self.config_path: Path = Path(config_path)
        else:
            try:
                from src.core.config import HARVESTER_RULES_PATH
                self.config_path = HARVESTER_RULES_PATH
            except Exception:
                self.config_path = Path("config/harvester_rules.yaml")
        self._portal_configs: Dict[str, PortalRuleConfig] = {}
        self.browser_config: Dict[str, Any] = {}
        self._raw_config: Dict[str, Any] = {}
        self.load_config()

    @staticmethod
    def normalize_portal_name(portal: str) -> str:
        """Normalizes portal names and aliases to canonical identifiers."""
        p_clean = portal.strip().lower().replace("-", "_").replace(" ", "_")
        return PORTAL_ALIASES.get(p_clean, p_clean)

    def load_config(self) -> None:
        """Loads and parses the YAML configuration file."""
        if not self.config_path.exists():
            logger.warning(f"Harvester rules config file not found at: {self.config_path}")
            return

        try:
            with open(self.config_path, "r", encoding="utf-8") as f:
                content = yaml.safe_load(f) or {}
                self._raw_config = content
        except Exception as e:
            logger.error(f"Failed to read harvester rules config {self.config_path}: {e}")
            return

        # Parse browser settings
        self.browser_config = dict(content.get("browser") or {})

        # Parse portal configurations
        for key, val in content.items():
            if key == "browser" or not isinstance(val, dict):
                continue
            canonical = self.normalize_portal_name(key)
            self._portal_configs[canonical] = PortalRuleConfig.from_dict(val, default_name=key)

    def is_portal_enabled(self, portal: str) -> bool:
        """Returns True if the specified portal is configured and enabled."""
        canonical = self.normalize_portal_name(portal)
        cfg = self._portal_configs.get(canonical)
        return bool(cfg and cfg.enabled)

    def get_portal_config(self, portal: str) -> Optional[PortalRuleConfig]:
        """Returns the PortalRuleConfig for the specified portal or None if not found."""
        canonical = self.normalize_portal_name(portal)
        return self._portal_configs.get(canonical)

    def save_portal_config(self, portal: str, **kwargs: Any) -> PortalRuleConfig:
        """
        Atomically updates the configuration for a specific portal in the YAML file
        and hot-reloads the configuration in memory.
        """
        canonical = self.normalize_portal_name(portal)

        # Determine the key to use in _raw_config
        target_key = canonical
        for existing_key in self._raw_config.keys():
            if self.normalize_portal_name(existing_key) == canonical:
                target_key = existing_key
                break

        if target_key not in self._raw_config:
            self._raw_config[target_key] = {}

        portal_dict = self._raw_config[target_key]

        # Update fields with appropriate typing
        for field_name, value in kwargs.items():
            if field_name in ["author_watchlist", "keyword_watchlist", "categories"]:
                portal_dict[field_name] = [str(x).strip() for x in value if str(x).strip()] if value else []
            elif field_name in ["min_download_interval_sec", "max_download_interval_sec"]:
                portal_dict[field_name] = float(value)
            elif field_name in ["max_lookback_days", "max_downloads_per_run"]:
                portal_dict[field_name] = int(value)
            elif field_name == "enabled":
                portal_dict[field_name] = bool(value)
            elif field_name in ["name", "login_url", "research_url"]:
                portal_dict[field_name] = str(value)
            else:
                portal_dict[field_name] = value

        # Atomic file write
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_file = self.config_path.with_suffix(".tmp")
        with open(tmp_file, "w", encoding="utf-8") as f:
            yaml.dump(self._raw_config, f, default_flow_style=False, sort_keys=False)
        tmp_file.replace(self.config_path)

        # Hot-reload in memory
        self.load_config()
        cfg = self.get_portal_config(canonical)
        if cfg is None:
            raise ValueError(f"Failed to reload config for portal {canonical}")
        return cfg

    def list_enabled_portals(self) -> List[str]:
        """Returns a list of all currently enabled canonical portal identifiers."""
        return [p for p, cfg in self._portal_configs.items() if cfg.enabled]

    def is_within_lookback(self, portal: str, pub_date: Optional[str] = None) -> bool:
        """Returns True if portal is enabled and pub_date (when parseable) is within max_lookback_days."""
        cfg = self.get_portal_config(portal)
        if not cfg or not cfg.enabled:
            return False
        if not pub_date:
            return True
        try:
            dt = date_parser.parse(pub_date)
            if dt.tzinfo is not None:
                now = datetime.now(timezone.utc)
            else:
                now = datetime.now(timezone.utc).replace(tzinfo=None)
            age_days = (now - dt).total_seconds() / 86400.0
            return age_days <= cfg.max_lookback_days
        except Exception as e:
            logger.debug(f"Could not parse pub_date '{pub_date}', bypassing date check: {e}")
            return True

    def score_report(
        self,
        portal: str,
        title: str,
        authors: Optional[List[str]] = None,
        category: str = "",
        tags: Optional[List[str]] = None,
        summary: str = "",
        from_subscription: bool = False,
    ) -> tuple[int, List[str]]:
        """Scores a candidate report (0-100) using portal author watchlist and macro/AI relevance rules."""
        cfg = self.get_portal_config(portal)
        watched_authors = cfg.author_watchlist if cfg else None
        return score_report_relevance(
            title=title,
            category=category,
            authors=authors,
            tags=tags,
            summary=summary,
            watched_authors=watched_authors,
            from_subscription=from_subscription,
        )

    def should_harvest(
        self,
        portal: str,
        title: str,
        authors: List[str],
        category: str,
        pub_date: Optional[str] = None,
        tags: Optional[List[str]] = None,
        summary: str = "",
        from_subscription: bool = False,
    ) -> bool:
        """
        Determines whether a candidate research document should be harvested.
        Returns True if:
        1. The portal is configured and enabled.
        2. pub_date is within max_lookback_days (if pub_date is provided).
        3. Not excluded as non-AI single-stock research and meets min_relevance_score (default 50).
        4. Matches AI 5-Layer Cake bellwether, author_watchlist, keyword_watchlist, category, or subscription.
        """
        cfg = self.get_portal_config(portal)
        if not cfg or not cfg.enabled:
            return False

        # 1. Date Lookback Check
        if not self.is_within_lookback(portal, pub_date):
            return False

        # 1b. Single-Stock / Company-Specific Exclusion Gate (keep macro, cross-asset, equity strategy & 5-Layer AI Cake bellwethers)
        if is_ai_chain_bellwether(title=title, tags=tags, summary=summary):
            return True
        if getattr(cfg, "exclude_single_stock", True) and is_single_stock_research(
            title=title,
            category=category,
            tags=tags,
            summary=summary,
        ):
            return False

        # 1c. Relevance Score Gate (blocks narrow micro-subsector noise & untickered company notes even from subscriptions)
        min_rel = int(getattr(cfg, "min_relevance_score", 50) or 0)
        if min_rel > 0:
            rel_score, _ = self.score_report(
                portal=portal,
                title=title,
                authors=authors,
                category=category,
                tags=tags,
                summary=summary,
                from_subscription=from_subscription,
            )
            if rel_score < min_rel:
                return False

        if from_subscription:
            return True

        # 2. Author Watchlist Check
        author_matched = False
        if authors and cfg.author_watchlist:
            for author in authors:
                if not author:
                    continue
                a_norm = author.strip().lower()
                for watched in cfg.author_watchlist:
                    w_norm = watched.strip().lower()
                    if not w_norm:
                        continue
                    if a_norm == w_norm or w_norm in a_norm or (len(a_norm) >= 3 and a_norm in w_norm):
                        author_matched = True
                        break
                if author_matched:
                    break

        if author_matched:
            return True

        # 3. Keyword Watchlist Check (against title + optional tags & summary)
        keyword_matched = False
        if cfg.keyword_watchlist:
            parts: List[str] = []
            if title:
                parts.append(title)
            if tags:
                parts.extend(str(t) for t in tags if t)
            if summary:
                parts.append(summary)
            if parts:
                t_norm = " ".join(parts).lower()
                for kw in cfg.keyword_watchlist:
                    if _keyword_matches(kw, t_norm):
                        keyword_matched = True
                        break

        if keyword_matched:
            return True

        # 4. Category Check (one-way match so bare 'Equity' or 'Research' cannot match 'Equity Strategy' / 'Economic Research')
        category_matched = False
        if category and cfg.categories:
            c_norm = category.strip().lower()
            for cat in cfg.categories:
                watched_cat_norm = cat.strip().lower()
                if watched_cat_norm and (
                    c_norm == watched_cat_norm
                    or watched_cat_norm in c_norm
                ):
                    category_matched = True
                    break

        return category_matched
