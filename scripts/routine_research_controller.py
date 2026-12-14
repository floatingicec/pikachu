"""Routine institutional research capture controller.

Delegates end-to-end portal harvesting and RAG ingestion to ``HarvestManager``
using the unified canonical storage root (``PIKACHU_UNIFIED_DATA_ROOT``).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Optional

from src.core.config import HARVESTER_RULES_PATH, RAW_RESEARCH_DIR
from src.rag.ingestion.harvest_manager import HarvestManager
from src.rag.ingestion.rules_engine import HarvesterRulesEngine


class ResearchController:
    def __init__(self, config_path: Optional[str | Path] = None):
        self.rules_engine = HarvesterRulesEngine(config_path=config_path or HARVESTER_RULES_PATH)
        self.root_data_dir = RAW_RESEARCH_DIR
        self.manager = HarvestManager(rules_engine=self.rules_engine)

    def run_routine_capture(
        self,
        *,
        auto_ingest: bool = True,
        max_reports_per_portal: Optional[int] = None,
        headless: bool = True,
    ) -> Dict[str, Any]:
        """Run all enabled institutional research harvesters and auto-ingest into RAG."""
        result = self.manager.run_all(
            auto_ingest=auto_ingest,
            max_reports_per_portal=max_reports_per_portal,
            headless=headless,
        )
        print(json.dumps(result, indent=2, default=str))
        return result


if __name__ == "__main__":
    controller = ResearchController()
    controller.run_routine_capture()
