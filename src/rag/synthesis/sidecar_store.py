"""
Sidecar Store.
Provides zero-runtime-LLM document fetching by serving precomputed sidecar JSONs and chart packs.
"""

import hashlib
from pathlib import Path
import json
from typing import List, Dict, Optional, Any


class SidecarStore:
    """
    Manages precomputed document extraction sidecars and chart exhibits.
    """

    def __init__(self, processed_root: Optional[Path] = None):
        if processed_root is not None:
            self.processed_root = Path(processed_root)
        else:
            try:
                from src.core.config import PROCESSED_RESEARCH_DIR
                self.processed_root = PROCESSED_RESEARCH_DIR
            except Exception:
                self.processed_root = Path("data/processed")
        self.processed_root.mkdir(parents=True, exist_ok=True)

    def list_documents(self) -> List[Dict[str, Any]]:
        """Returns summaries of all processed documents available in the store."""
        docs = []
        for sidecar_file in self.processed_root.glob("*/*_sidecar.json"):
            try:
                with open(sidecar_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    meta = data.get("metadata", {})
                    docs.append({
                        "doc_id": meta.get("doc_id"),
                        "doc_name": meta.get("doc_name"),
                        "source": meta.get("source"),
                        "publication_date": meta.get("publication_date"),
                        "region": meta.get("region"),
                        "topic": meta.get("topic"),
                        "charts_count": len(data.get("charts", [])),
                        "chunks_count": len(data.get("chunks", [])),
                        "sidecar_path": str(sidecar_file.resolve()),
                    })
            except Exception:
                continue

        docs.sort(key=lambda x: x.get("publication_date", ""), reverse=True)
        return docs

    def get_document(self, doc_name_or_id: str) -> Optional[Dict[str, Any]]:
        """Fetches full sidecar for a specific document."""
        for sidecar_file in self.processed_root.glob("*/*_sidecar.json"):
            if doc_name_or_id in sidecar_file.name or doc_name_or_id in sidecar_file.parent.name:
                with open(sidecar_file, "r", encoding="utf-8") as f:
                    return json.load(f)
            try:
                with open(sidecar_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    meta = data.get("metadata", {})
                    if meta.get("doc_id") == doc_name_or_id or meta.get("doc_name") == doc_name_or_id:
                        return data
            except Exception:
                continue
        return None

    def save_sidecar(self, doc_name: str, sidecar_data: Dict[str, Any]) -> str:
        """Saves a structured sidecar JSON for a document (Windows MAX_PATH safe)."""
        safe_slug = (
            f"{doc_name[:60]}_{hashlib.md5(doc_name.encode('utf-8')).hexdigest()[:8]}"
            if len(doc_name) > 72
            else doc_name
        )
        doc_dir = self.processed_root / safe_slug
        doc_dir.mkdir(parents=True, exist_ok=True)
        target_path = doc_dir / f"{safe_slug}_sidecar.json"
        with open(target_path, "w", encoding="utf-8") as f:
            json.dump(sidecar_data, f, indent=2)
        return str(target_path.resolve())
