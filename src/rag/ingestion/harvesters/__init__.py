"""
Polymorphic Research Harvester Fleet.
Exposes BasePortalHarvester, DiscoveredReport, dealer-specific harvesters
(JPMMHarvester, CitiVelocityHarvester, GSMarqueeHarvester), and the get_harvester() factory.
"""

from typing import Optional, Union
from pathlib import Path

from src.rag.ingestion.harvesters.base import BasePortalHarvester, DiscoveredReport
from src.rag.ingestion.harvesters.jpmm import JPMMHarvester
from src.rag.ingestion.harvesters.citi_velocity import CitiVelocityHarvester
from src.rag.ingestion.harvesters.gs_marquee import GSMarqueeHarvester
from src.rag.ingestion.harvesters.bnp_markets360 import BNPParibasHarvester
from src.rag.ingestion.harvesters.deutsche_bank import DeutscheBankHarvester
from src.rag.ingestion.harvesters.morgan_stanley import MorganStanleyHarvester
from src.rag.ingestion.harvesters.ubs_neo import UBSNeoHarvester
from src.rag.ingestion.harvesters.vanda_research import VandaResearchHarvester
from src.rag.ingestion.harvesters.recipe_engine import PortalRecipe, RecipeExecutor, RecipeStore
from src.rag.ingestion.harvesters.session_recorder import (
    NavigationRecorder,
    RecipeCompiler,
    teach_portal_navigation,
)
from src.rag.ingestion.portal_auth import PortalAuthManager
from src.rag.ingestion.rules_engine import HarvesterRulesEngine
from src.rag.ingestion.manifest_store import ManifestStore
from src.rag.audit.audit_logger import ExternalSourceAuditLogger

PORTAL_HARVESTER_MAP = {
    "jpmm": JPMMHarvester,
    "jpm": JPMMHarvester,
    "jpmorgan": JPMMHarvester,
    "jpm_markets": JPMMHarvester,
    "citi": CitiVelocityHarvester,
    "citi_velocity": CitiVelocityHarvester,
    "citivelocity": CitiVelocityHarvester,
    "gs": GSMarqueeHarvester,
    "gs_marquee": GSMarqueeHarvester,
    "marquee": GSMarqueeHarvester,
    "goldman": GSMarqueeHarvester,
    "goldman_sachs": GSMarqueeHarvester,
    "bnp": BNPParibasHarvester,
    "bnp_paribas": BNPParibasHarvester,
    "bnpparibas": BNPParibasHarvester,
    "markets360": BNPParibasHarvester,
    "bnp_markets360": BNPParibasHarvester,
    "db": DeutscheBankHarvester,
    "deutsche": DeutscheBankHarvester,
    "deutsche_bank": DeutscheBankHarvester,
    "dbresearch": DeutscheBankHarvester,
    "db_research": DeutscheBankHarvester,
    "autobahn": DeutscheBankHarvester,
    "ms": MorganStanleyHarvester,
    "morgan_stanley": MorganStanleyHarvester,
    "morganstanley": MorganStanleyHarvester,
    "ms_matrix": MorganStanleyHarvester,
    "ms_research": MorganStanleyHarvester,
    "matrix": MorganStanleyHarvester,
    "ubs": UBSNeoHarvester,
    "ubs_neo": UBSNeoHarvester,
    "ubsneo": UBSNeoHarvester,
    "neo": UBSNeoHarvester,
    "ubs_research": UBSNeoHarvester,
    "vanda": VandaResearchHarvester,
    "vanda_research": VandaResearchHarvester,
    "vandaresearch": VandaResearchHarvester,
    "vanda_analytics": VandaResearchHarvester,
    "launchpad": VandaResearchHarvester,
}


def get_harvester(
    portal: str,
    auth_manager: Optional[PortalAuthManager] = None,
    rules_engine: Optional[HarvesterRulesEngine] = None,
    manifest_store: Optional[ManifestStore] = None,
    audit_logger: Optional[ExternalSourceAuditLogger] = None,
    output_dir: Optional[Union[str, Path]] = None,
) -> BasePortalHarvester:
    """
    Factory function resolving institutional dealer portals to concrete harvester implementations.
    Accepts portal identifiers or aliases ('jpmm', 'citi', 'gs', 'citi_velocity', 'gs_marquee').
    Raises ValueError for unrecognized portal names.
    """
    clean = portal.strip().lower().replace("-", "_").replace(" ", "_")
    harvester_cls = PORTAL_HARVESTER_MAP.get(clean)
    if not harvester_cls:
        valid_keys = ", ".join(
            sorted(set(["jpmm", "citi", "gs", "bnp", "db", "ms", "citi_velocity", "gs_marquee", "markets360", "dbresearch", "ms_matrix"]))
        )
        raise ValueError(f"Unknown portal: '{portal}'. Supported portals: {valid_keys}")

    return harvester_cls(
        auth_manager=auth_manager,
        rules_engine=rules_engine,
        manifest_store=manifest_store,
        audit_logger=audit_logger,
        output_dir=output_dir,
    )


__all__ = [
    "BasePortalHarvester",
    "DiscoveredReport",
    "JPMMHarvester",
    "CitiVelocityHarvester",
    "GSMarqueeHarvester",
    "BNPParibasHarvester",
    "DeutscheBankHarvester",
    "MorganStanleyHarvester",
    "PortalRecipe",
    "RecipeStore",
    "RecipeExecutor",
    "NavigationRecorder",
    "RecipeCompiler",
    "teach_portal_navigation",
    "get_harvester",
]
