"""
Data Catalog Schemas & Types for Institutional Data Ingestion & RAG Routing.
Derived from Capula / MSF institutional catalog specifications.
"""

from dataclasses import dataclass, field
from enum import Enum
from typing import List, Dict, Optional, Any


class CatalogSourceCategory(str, Enum):
    MACRO_CENTRAL_BANKS = "Macro & Central Banks"
    RATES_CURVES = "Rates & Sovereign Curves"
    FLOWS_MICROSTRUCTURE = "Institutional Flows & Microstructure"
    CORPORATE_FILINGS = "Corporate Disclosures & Filings"
    DEALER_RESEARCH = "Sell-Side Dealer Research"
    NEWS_EVENTS = "News & Macro Events"


class AccessProtocol(str, Enum):
    REST_API = "REST API"
    PYTHON_DAO = "Python Unified DAO"
    SDMX_WEB_SERVICE = "SDMX Web Service"
    XBRL_API = "SEC / National XBRL"
    LOCAL_STORE = "Local DuckDB / Chroma"
    RSS_STREAM = "RSS / Wire Stream"


class UpdateCadence(str, Enum):
    REALTIME = "Real-Time / Streaming"
    INTRADAY = "Intraday (15-60m)"
    DAILY = "Daily / EOD"
    WEEKLY = "Weekly"
    MONTHLY = "Monthly"
    QUARTERLY = "Quarterly"
    ANNUAL = "Annual"


@dataclass
class DataCatalogEntry:
    """Strongly-typed institutional data catalog source entry."""
    id: str
    name: str
    category: CatalogSourceCategory
    protocol: AccessProtocol
    cadence: UpdateCadence
    auth_env: Optional[str]
    is_free: bool
    reliability_tier: str
    description: str
    key_series_or_endpoints: List[str] = field(default_factory=list)
    supported_query_types: List[str] = field(default_factory=list)
    sample_queries: List[str] = field(default_factory=list)
    documentation_url: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "category": self.category.value,
            "protocol": self.protocol.value,
            "cadence": self.cadence.value,
            "auth_env": self.auth_env,
            "is_free": self.is_free,
            "reliability_tier": self.reliability_tier,
            "description": self.description,
            "key_series_or_endpoints": self.key_series_or_endpoints,
            "supported_query_types": self.supported_query_types,
            "sample_queries": self.sample_queries,
            "documentation_url": self.documentation_url,
        }
