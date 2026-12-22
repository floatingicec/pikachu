"""
Deduplication Manifest Store.
Maintains persistent audit registry of all downloaded and ingested institutional research documents.
Prevents duplicate downloads and duplicate RAG indexing via composite (portal, report_id)
and SHA-256 content hash deduplication.
"""

from datetime import datetime, timezone
import hashlib
import json
import logging
import os
from pathlib import Path
import tempfile
import threading
from typing import Dict, List, Optional, Set, Tuple, Union, Any

logger = logging.getLogger(__name__)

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


class ManifestStore:
    """
    Thread-safe persistent store tracking downloaded research PDFs.
    Ensures idempotent harvester execution and zero duplicate indexing.
    """

    def __init__(self, manifest_path: Optional[Union[str, Path]] = None):
        """
        Initializes the manifest store.
        Defaults to RAW_RESEARCH_DIR/.manifest.json (honoring PIKACHU_UNIFIED_DATA_ROOT).
        """
        if manifest_path is not None:
            self.manifest_path: Path = Path(manifest_path)
        else:
            try:
                from src.core.config import RAW_RESEARCH_DIR
                self.manifest_path = RAW_RESEARCH_DIR / ".manifest.json"
            except Exception:
                self.manifest_path = Path("data/raw_research/.manifest.json")
        self._lock = threading.Lock()
        self._portal_report_ids: Set[Tuple[str, str]] = set()
        self._sha256_set: Set[str] = set()
        self._reports: List[Dict[str, Any]] = []
        self._load()

    @staticmethod
    def normalize_portal_name(portal: str) -> str:
        """Normalizes portal names to canonical identifiers."""
        p_clean = portal.strip().lower().replace("-", "_").replace(" ", "_")
        return PORTAL_ALIASES.get(p_clean, p_clean)

    @staticmethod
    def compute_sha256(file_path: Union[str, Path]) -> str:
        """
        Computes the SHA-256 hexadecimal hash of a file on disk in 64KB chunks.
        Raises FileNotFoundError if the file does not exist.
        """
        path = Path(file_path)
        if not path.exists() or not path.is_file():
            raise FileNotFoundError(f"Cannot compute SHA-256; file not found: {file_path}")

        hasher = hashlib.sha256()
        with open(path, "rb") as f:
            while chunk := f.read(65536):
                hasher.update(chunk)
        return hasher.hexdigest().lower()

    def _load(self) -> None:
        """Loads existing manifest records from disk and populates in-memory lookup sets."""
        with self._lock:
            self._portal_report_ids.clear()
            self._sha256_set.clear()
            self._reports.clear()

            if not self.manifest_path.exists():
                return

            try:
                with open(self.manifest_path, "r", encoding="utf-8") as f:
                    data = json.load(f)

                raw_reports: List[Dict[str, Any]] = []
                if isinstance(data, list):
                    raw_reports = data
                elif isinstance(data, dict):
                    raw_reports = data.get("reports", [])

                for item in raw_reports:
                    if not isinstance(item, dict):
                        continue
                    portal_canon = self.normalize_portal_name(item.get("portal", ""))
                    report_id = str(item.get("report_id", "")).strip()
                    sha = str(item.get("sha256", "")).strip().lower()

                    if portal_canon and report_id:
                        self._portal_report_ids.add((portal_canon, report_id))
                    if sha:
                        self._sha256_set.add(sha)

                    self._reports.append(item)

                logger.debug(
                    f"Loaded {len(self._reports)} reports from manifest: {self.manifest_path}"
                )
            except Exception as e:
                logger.error(f"Error loading manifest {self.manifest_path}: {e}")

    def _save(self) -> None:
        """Persists the in-memory manifest to disk atomically."""
        self.manifest_path.parent.mkdir(parents=True, exist_ok=True)

        payload = {
            "version": "1.0",
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "total_records": len(self._reports),
            "reports": self._reports,
        }

        # Write to temporary file in the same directory then rename for atomic replacement
        temp_dir = self.manifest_path.parent
        with tempfile.NamedTemporaryFile("w", dir=temp_dir, delete=False, encoding="utf-8") as tf:
            json.dump(payload, tf, indent=2)
            temp_name = tf.name

        try:
            # os.replace handles atomic file replacement on POSIX and Windows
            os.replace(temp_name, self.manifest_path)
        except Exception:
            if os.path.exists(temp_name):
                try:
                    os.remove(temp_name)
                except OSError:
                    pass
            raise

    def is_duplicate(
        self,
        portal: str,
        report_id: str,
        sha256: Optional[str] = None
    ) -> bool:
        """
        Checks whether a document has already been harvested or indexed.
        Returns True if:
        - The (canonical_portal, report_id) pair exists in the manifest, OR
        - sha256 is provided and matches an existing document's SHA-256 hash.
        """
        portal_canon = self.normalize_portal_name(portal)
        rid = str(report_id).strip()

        with self._lock:
            # 1. Check portal + report_id
            if (portal_canon, rid) in self._portal_report_ids:
                return True

            # 2. Check sha256 content hash
            if sha256:
                sha_clean = sha256.strip().lower()
                if sha_clean in self._sha256_set:
                    return True

            return False

    def record_download(
        self,
        portal: str,
        report_id: str,
        title: str,
        authors: List[str],
        pub_date: str,
        file_path: str,
        sha256: str,
        file_size: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Records a newly downloaded research PDF into the manifest and persists it to disk.
        Returns the recorded entry dict.
        """
        portal_canon = self.normalize_portal_name(portal)
        rid = str(report_id).strip()
        sha_clean = sha256.strip().lower()

        # Compute file size if not provided
        if file_size is None:
            p = Path(file_path)
            if p.exists() and p.is_file():
                try:
                    file_size = p.stat().st_size
                except OSError:
                    file_size = None

        record: Dict[str, Any] = {
            "portal": portal_canon,
            "report_id": rid,
            "title": title,
            "authors": list(authors),
            "pub_date": pub_date,
            "file_path": str(file_path),
            "sha256": sha_clean,
            "file_size": file_size,
            "downloaded_at": datetime.now(timezone.utc).isoformat(),
        }

        with self._lock:
            self._reports.append(record)
            self._portal_report_ids.add((portal_canon, rid))
            if sha_clean:
                self._sha256_set.add(sha_clean)

            self._save()

        logger.info(
            f"Recorded download in manifest: portal={portal_canon} id={rid} title='{title}' sha256={sha_clean[:12]}..."
        )
        return record

    def get_all_reports(self, portal: Optional[str] = None) -> List[Dict[str, Any]]:
        """
        Retrieves all recorded reports, optionally filtered by portal.
        Returns a shallow copy of the report dictionaries.
        """
        with self._lock:
            if portal is None:
                return [dict(r) for r in self._reports]

            portal_canon = self.normalize_portal_name(portal)
            return [
                dict(r) for r in self._reports
                if self.normalize_portal_name(r.get("portal", "")) == portal_canon
            ]
