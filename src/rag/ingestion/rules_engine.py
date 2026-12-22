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

    def should_harvest(
        self,
        portal: str,
        title: str,
        authors: List[str],
        category: str,
        pub_date: Optional[str] = None,
        tags: Optional[List[str]] = None,
        summary: str = "",
    ) -> bool:
        """
        Determines whether a candidate research document should be harvested.
        Returns True if:
        1. The portal is configured and enabled.
        2. pub_date is within max_lookback_days (if pub_date is provided).
        3. At least one match condition is met:
           - Any author matches author_watchlist
           - Any keyword matches title, tags, or summary (boundary-safe for short acronyms)
           - Category matches categories
        """
        cfg = self.get_portal_config(portal)
        if not cfg or not cfg.enabled:
            return False

        # 1. Date Lookback Check
        if not self.is_within_lookback(portal, pub_date):
            return False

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

        # 4. Category Check
        category_matched = False
        if category and cfg.categories:
            c_norm = category.strip().lower()
            for cat in cfg.categories:
                watched_cat_norm = cat.strip().lower()
                if watched_cat_norm and (
                    c_norm == watched_cat_norm
                    or watched_cat_norm in c_norm
                    or c_norm in watched_cat_norm
                ):
                    category_matched = True
                    break

        return category_matched
