"""
Metadata Builder & Whitelist Normalizer.
Extracts and normalizes document publication metadata from file paths, headers, and email logs.
"""

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
import re
from typing import Optional
from src.rag.schemas.dealer_report import KNOWN_DEALER_WHITELIST, RegionLiteral, MacroTopic


@dataclass
class DocumentMetadata:
    """Standardized metadata for an ingested dealer research document."""
    doc_id: str
    doc_name: str
    file_path: str
    source: str
    authors: str
    publication_date: str
    region: RegionLiteral
    topic: MacroTopic
    file_size_bytes: int
    page_count: int

    def to_dict(self) -> dict:
        return {
            "doc_id": self.doc_id,
            "doc_name": self.doc_name,
            "file_path": self.file_path,
            "source": self.source,
            "authors": self.authors,
            "publication_date": self.publication_date,
            "region": self.region,
            "topic": self.topic,
            "file_size_bytes": self.file_size_bytes,
            "page_count": self.page_count,
        }


PORTAL_TO_DEALER = {
    "jpmm": "J.P. Morgan",
    "jpm": "J.P. Morgan",
    "jpmorgan": "J.P. Morgan",
    "jpm_markets": "J.P. Morgan",
    "citi": "Citi",
    "citi_velocity": "Citi",
    "citivelocity": "Citi",
    "gs": "Goldman Sachs",
    "gs_marquee": "Goldman Sachs",
    "goldman": "Goldman Sachs",
    "goldman_sachs": "Goldman Sachs",
    "bnp": "BNP Paribas",
    "bnp_paribas": "BNP Paribas",
    "bnpparibas": "BNP Paribas",
    "markets360": "BNP Paribas",
    "bnp_markets360": "BNP Paribas",
    "db": "Deutsche Bank",
    "deutsche": "Deutsche Bank",
    "deutsche_bank": "Deutsche Bank",
    "dbresearch": "Deutsche Bank",
    "db_research": "Deutsche Bank",
    "autobahn": "Deutsche Bank",
    "ms": "Morgan Stanley",
    "morgan_stanley": "Morgan Stanley",
    "morganstanley": "Morgan Stanley",
    "ms_matrix": "Morgan Stanley",
    "ms_research": "Morgan Stanley",
    "matrix": "Morgan Stanley",
}

_PUB_DATE_FORMATS = (
    "%Y-%m-%d",
    "%Y/%m/%d",
    "%d %b, %Y",
    "%d %B, %Y",
    "%d %b %Y",
    "%d %B %Y",
    "%b %d, %Y",
    "%B %d, %Y",
    "%b %d %Y",
    "%B %d %Y",
    "%d-%b-%Y",
    "%d-%B-%Y",
    "%m/%d/%Y",
)


def _has_leading_boundary_token(text: str, token: str) -> bool:
    """Match *token* only when not preceded by an ASCII letter or digit.

    Prevents substrings like ``gs_`` from matching inside ``Holdings_285A`` or
    ``ms_`` inside ``Terms_of_Trade``.
    """
    return bool(re.search(rf"(?<![a-z0-9]){re.escape(token)}", text))


class MetadataBuilder:
    """Infers and cleans document metadata based on document properties and whitelists."""

    @staticmethod
    def resolve_source_override(source_override: Optional[str]) -> Optional[str]:
        """Map canonical portal codes (e.g. 'citi', 'gs', 'jpmm') to display dealer names."""
        raw = (source_override or "").strip()
        if not raw:
            return None
        key = raw.lower().replace("-", "_").replace(" ", "_")
        return PORTAL_TO_DEALER.get(key, raw)

    @staticmethod
    def normalize_publication_date(raw_date: Optional[str]) -> Optional[str]:
        """Normalize common portal publication date strings to ISO ``YYYY-MM-DD``."""
        text = (raw_date or "").strip()
        if not text:
            return None
        iso_head = re.match(r"^(\d{4})[-_/](\d{2})[-_/](\d{2})(?:[T\s].*)?$", text)
        if iso_head:
            candidate = f"{iso_head.group(1)}-{iso_head.group(2)}-{iso_head.group(3)}"
            try:
                datetime.strptime(candidate, "%Y-%m-%d")
                return candidate
            except ValueError:
                return None
        cleaned = re.sub(r"\s+", " ", text)
        for fmt in _PUB_DATE_FORMATS:
            try:
                return datetime.strptime(cleaned, fmt).strftime("%Y-%m-%d")
            except ValueError:
                continue
        return None

    @staticmethod
    def detect_dealer_source(
        text_or_filename: str,
        *,
        sample_text: str = "",
        source_override: Optional[str] = None,
    ) -> str:
        """Deterministically identify publishing dealer from override, portal/filename prefix, email, then header text."""
        resolved_override = MetadataBuilder.resolve_source_override(source_override)
        if resolved_override:
            return resolved_override

        raw_primary = (text_or_filename or "").strip()
        primary = raw_primary.lower()
        header = (sample_text or "")[:2000].lower()
        combined_fallback = f"{primary}\n{header}"

        # 1a. Highest priority: explicit filename prefix or parent portal directory
        if raw_primary:
            p_obj = Path(raw_primary.replace("\\", "/"))
            fname = p_obj.name.lower()
            prefix_rules = (
                (("jpmm_", "jpmm-", "jpm_", "jpm-"), "J.P. Morgan"),
                (("citi_", "citi-"), "Citi"),
                (("gs_", "gs-"), "Goldman Sachs"),
                (("bnp_", "bnp-", "bnp "), "BNP Paribas"),
                (("ms_", "ms-"), "Morgan Stanley"),
                (("db_", "db-"), "Deutsche Bank"),
                (("ubs_", "ubs-", "ubs "), "UBS"),
                (("sg_", "sg-"), "Societe Generale"),
            )
            for prefixes, dealer_name in prefix_rules:
                if fname.startswith(prefixes):
                    return dealer_name
            for part in reversed(p_obj.parts[:-1]):
                mapped = PORTAL_TO_DEALER.get(part.strip().lower())
                if mapped:
                    return mapped

        # 1b. Explicit filename / path cues with leading word/delimiter boundary
        _FILENAME_RULES = (
            (("jpmm", "jpm_", "jpm-", "jpmorgan", "j.p. morgan", "jp morgan"), "J.P. Morgan"),
            (("citi_", "citi-", "citivelocity", "citigroup", "citi research"), "Citi"),
            (("gs_", "gs-", "marquee", "goldman", "abecasis"), "Goldman Sachs"),
            (("bnp_", "bnp-", "bnp ", "paribas"), "BNP Paribas"),
            (("ms_", "ms-", "morgan_stanley", "morgan stanley"), "Morgan Stanley"),
            (("barclays",), "Barclays"),
            (("deutsche", "db_"), "Deutsche Bank"),
            (("bofa", "bank of america", "merrill"), "Bank of America"),
            (("ubs_", "ubs-", "ubs "), "UBS"),
            (("nomura",), "Nomura"),
            (("socgen", "societe generale", "sg_"), "Societe Generale"),
            (("hsbc",), "HSBC"),
            (("wrightson",), "Wrightson ICAP"),
            (("exante",), "Exante Data"),
            (("cicc",), "CICC"),
        )
        for tokens, dealer_name in _FILENAME_RULES:
            if any(_has_leading_boundary_token(primary, tok) for tok in tokens):
                return dealer_name

        # 2. Second priority: author email domain in document header/body
        _EMAIL_RULES = (
            (("@jpmorgan.com", "@jpmchase.com"), "J.P. Morgan"),
            (("@gs.com", "goldmansachs.com"), "Goldman Sachs"),
            (("@morganstanley.com", "@ms.com"), "Morgan Stanley"),
            (("@bnpparibas.com",), "BNP Paribas"),
            (("@citi.com", "@citigroup.com"), "Citi"),
            (("@barclays.com",), "Barclays"),
            (("@db.com",), "Deutsche Bank"),
            (("@bofa.com", "@baml.com"), "Bank of America"),
            (("@ubs.com",), "UBS"),
            (("@nomura.com",), "Nomura"),
            (("@socgen.com", "@sgcib.com"), "Societe Generale"),
        )
        email_scope = f"{primary}\n{(sample_text or '')[:6000].lower()}"
        for domains, dealer_name in _EMAIL_RULES:
            if any(dom in email_scope for dom in domains):
                return dealer_name

        # 3. Third priority: deterministic word-boundary match on header text only (never page-35 peer mentions)
        ordered_dealers = sorted(KNOWN_DEALER_WHITELIST, key=len, reverse=True)
        for dealer in ordered_dealers:
            if re.search(rf"\b{re.escape(dealer.lower())}\b", combined_fallback):
                return dealer

        # 4. Shorthand header fallback (boundary-safe)
        for tokens, dealer_name in _FILENAME_RULES:
            if any(_has_leading_boundary_token(header, tok) for tok in tokens):
                return dealer_name

        return "External Research"

    @staticmethod
    def extract_authors(text: str, filename: str) -> str:
        """Extracts primary authors formatted as 'Smith' or 'Smith, et al.'."""
        # 1. Check known strategist profiles
        from src.rag.schemas.strategists import STRATEGIST_REGISTRY
        combined = f"{filename} {text[:2000]}".lower()
        for prof in STRATEGIST_REGISTRY.values():
            for alias in prof.aliases:
                if alias.lower() in combined:
                    return prof.name

        # Check filename for author pattern e.g. (Abecasis_Hill)
        match_fn = re.search(r'\(([^)]+)\)', filename)
        if match_fn:
            authors_str = match_fn.group(1).replace('_', ', ')
            return authors_str

        # Scan text for email headers or author blocks
        email_matches = re.findall(r'([A-Za-z]+)\.([A-Za-z]+)@(gs|ms|jpmorgan|barclays|citi|db|bofa|ubs)\.com', text)
        if email_matches:
            first_author_last = email_matches[0][1].capitalize()
            if len(email_matches) > 1:
                return f"{first_author_last}, et al."
            return first_author_last

        return "Research Team"

    @staticmethod
    def detect_region(text: str) -> RegionLiteral:
        """Infers macro region from text cues."""
        low = text.lower()
        if any(w in low for w in ["federal reserve", "fomc", "treasury", "ust", "usd", "sofr", "cpi", "us economy", "core pce"]):
            return "US"
        if any(w in low for w in ["bank of england", "boe", "mpc", "gilt", "sonia", "uk"]):
            return "UK"
        if any(w in low for w in ["ecb", "bund", "oat", "btp", "eur", "eurozone", "lagarde"]):
            return "Euro"
        if any(w in low for w in ["bank of japan", "boj", "jgb", "jpy", "tona", "ueda"]):
            return "Japan"
        if any(w in low for w in ["pboc", "cny", "cnh", "china", "shanghai"]):
            return "China"
        if any(w in low for w in ["rba", "rbnz", "aud", "nzd"]):
            return "Australia/NZ"
        if any(w in low for w in ["em", "brazil", "mexico", "south africa", "india"]):
            return "EM"
        return "Global"

    @staticmethod
    def detect_topic(text: str) -> MacroTopic:
        """Infers macro topic category."""
        low = text.lower()
        if any(w in low for w in ["cpi", "pce", "inflation", "tips", "breakeven", "disinflation"]):
            return "Inflation"
        if any(w in low for w in ["yield curve", "swap", "rates", "duration", "steepener", "flattener", "fly"]):
            return "Rates"
        if any(w in low for w in ["fx", "currency", "volatility", "risk reversal", "eurusd", "usdjpy"]):
            return "FX"
        if any(w in low for w in ["fomc", "ecb", "hike", "cut", "central bank", "hawk", "dove", "rate decision"]):
            return "Monetary Policy"
        if any(w in low for w in ["deficit", "debt ceiling", "issuance", "supply", "refunding", "fiscal"]):
            return "Fiscal Policy"
        if any(w in low for w in ["repo", "reverse repo", "rrp", "t-bill", "money market", "liquidity"]):
            return "Money Markets"
        if any(w in low for w in ["credit", "high yield", "investment grade", "cdx", "itrx"]):
            return "Credit"
        return "Macro"

    @classmethod
    def build_metadata(
        cls,
        file_path: Path,
        sample_text: str,
        page_count: int,
        *,
        source_override: Optional[str] = None,
        publication_date_override: Optional[str] = None,
    ) -> DocumentMetadata:
        """Builds standardized document metadata."""
        file_path = Path(file_path)
        doc_id = f"doc_{re.sub(r'[^a-zA-Z0-9_]', '_', file_path.stem)}_{datetime.now().strftime('%Y%m%d%H%M%S')}"
        source = cls.detect_dealer_source(
            str(file_path),
            sample_text=sample_text,
            source_override=source_override,
        )
        authors = cls.extract_authors(sample_text, file_path.name)
        region = cls.detect_region(f"{file_path.name} {sample_text[:3000]}")
        topic = cls.detect_topic(f"{file_path.name} {sample_text[:3000]}")

        # Prefer manifest/caller publication date override, then filename date, then mtime
        normalized_override = cls.normalize_publication_date(publication_date_override)
        date_match = re.search(r'(\d{4}[-_]\d{2}[-_]\d{2})', file_path.stem)
        if normalized_override:
            pub_date = normalized_override
        elif date_match:
            pub_date = date_match.group(1).replace('_', '-')
        else:
            pub_date = datetime.fromtimestamp(file_path.stat().st_mtime).strftime("%Y-%m-%d")

        return DocumentMetadata(
            doc_id=doc_id,
            doc_name=file_path.stem,
            file_path=str(file_path.resolve()),
            source=source,
            authors=authors,
            publication_date=pub_date,
            region=region,
            topic=topic,
            file_size_bytes=file_path.stat().st_size if file_path.exists() else 0,
            page_count=page_count,
        )
