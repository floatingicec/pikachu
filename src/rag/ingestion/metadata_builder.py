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


class MetadataBuilder:
    """Infers and cleans document metadata based on document properties and whitelists."""

    @staticmethod
    def detect_dealer_source(text_or_filename: str) -> str:
        """Matches string against known dealer whitelists."""
        lowered = text_or_filename.lower()
        for dealer in KNOWN_DEALER_WHITELIST:
            if dealer.lower() in lowered:
                return dealer

        # Specific shorthand patterns
        if "bnp" in lowered or "paribas" in lowered:
            return "BNP Paribas"
        if "goldman" in lowered or "@gs.com" in lowered or "gs.com" in lowered:
            return "Goldman Sachs"
        if "morgan stanley" in lowered or "@ms.com" in lowered or "morganstanley" in lowered:
            return "Morgan Stanley"
        if "jpmorgan" in lowered or "j.p. morgan" in lowered or "@jpmorgan.com" in lowered:
            return "J.P. Morgan"
        if "barclays" in lowered or "@barclays.com" in lowered:
            return "Barclays"
        if "citigroup" in lowered or "citi research" in lowered or "@citi.com" in lowered:
            return "Citi"
        if "deutsche bank" in lowered or "@db.com" in lowered:
            return "Deutsche Bank"
        if "bofa" in lowered or "bank of america" in lowered or "@bofa.com" in lowered:
            return "Bank of America"
        if "ubs" in lowered or "@ubs.com" in lowered:
            return "UBS"
        if "nomura" in lowered or "@nomura.com" in lowered:
            return "Nomura"
        if "wrightson" in lowered:
            return "Wrightson ICAP"
        if "exante" in lowered:
            return "Exante Data"
        if "cicc" in lowered:
            return "CICC"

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
    def build_metadata(cls, file_path: Path, sample_text: str, page_count: int) -> DocumentMetadata:
        """Builds standardized document metadata."""
        file_path = Path(file_path)
        doc_id = f"doc_{re.sub(r'[^a-zA-Z0-9_]', '_', file_path.stem)}_{datetime.now().strftime('%Y%m%d%H%M%S')}"
        source = cls.detect_dealer_source(f"{file_path.name} {sample_text}")
        authors = cls.extract_authors(sample_text, file_path.name)
        region = cls.detect_region(f"{file_path.name} {sample_text[:3000]}")
        topic = cls.detect_topic(f"{file_path.name} {sample_text[:3000]}")

        # Attempt to parse date from filename or modification time
        date_match = re.search(r'(\d{4}[-_]\d{2}[-_]\d{2})', file_path.stem)
        pub_date = date_match.group(1).replace('_', '-') if date_match else datetime.fromtimestamp(file_path.stat().st_mtime).strftime("%Y-%m-%d")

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
