from __future__ import annotations

import json
import logging
import os
import re
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_STORAGE_DIR = PROJECT_ROOT / "data" / "copilot_sessions"


class CopilotSessionManager:
    """Manages persistent multi-session Copilot conversation histories in JSON files."""

    def __init__(self, storage_dir: Optional[Path] = None):
        self.storage_dir = Path(storage_dir) if storage_dir else DEFAULT_STORAGE_DIR
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self.index_file = self.storage_dir / "index.json"
        self._ensure_index()

    def _ensure_index(self) -> None:
        if not self.index_file.exists():
            self._write_json(self.index_file, [])

    def _write_json(self, path: Path, data: Any) -> None:
        """Atomic write using temporary file to avoid corruption."""
        path.parent.mkdir(parents=True, exist_ok=True)
        temp_dir = path.parent
        with tempfile.NamedTemporaryFile("w", dir=temp_dir, delete=False, encoding="utf-8") as tf:
            json.dump(data, tf, indent=2, ensure_ascii=False)
            temp_name = tf.name
        os.replace(temp_name, path)

    def _read_json(self, path: Path, default: Any = None) -> Any:
        if not path.exists():
            return default
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as exc:
            logger.warning("Error reading JSON from %s: %s", path, exc)
            return default

    @staticmethod
    def derive_title_from_prompt(prompt: str, max_chars: int = 32) -> str:
        """Generate a clean title from the user's initial prompt."""
        cleaned = re.sub(r"\s+", " ", (prompt or "").strip())
        if not cleaned:
            return "New Chat"
        if len(cleaned) <= max_chars:
            return cleaned
        return cleaned[:max_chars].rstrip() + "..."

    def create_session(
        self,
        initial_title: Optional[str] = None,
        context: Optional[Dict[str, Any]] = None,
    ) -> str:
        """Create a new session record and update master index."""
        now = time.time()
        rand_suffix = os.urandom(2).hex()
        timestamp_str = time.strftime("%Y%m%d-%H%M%S", time.localtime(now))
        session_id = f"copilot-{timestamp_str}-{rand_suffix}"

        title = initial_title or "New Chat"
        session_payload = {
            "session_id": session_id,
            "title": title,
            "created_at": now,
            "updated_at": now,
            "context": context or {},
            "messages": [],
        }

        # Save session file
        session_path = self.storage_dir / f"{session_id}.json"
        self._write_json(session_path, session_payload)

        # Update index
        index = self._read_json(self.index_file, default=[])
        if not isinstance(index, list):
            index = []
        index.insert(0, {
            "session_id": session_id,
            "title": title,
            "created_at": now,
            "updated_at": now,
            "message_count": 0,
        })
        index.sort(key=lambda x: x.get("updated_at", 0), reverse=True)
        self._write_json(self.index_file, index)
        return session_id

    def save_session(
        self,
        session_id: str,
        messages: List[Dict[str, Any]],
        title: Optional[str] = None,
    ) -> None:
        """Update messages in a session and auto-derive title if appropriate."""
        session_path = self.storage_dir / f"{session_id}.json"
        now = time.time()

        existing = self._read_json(session_path)
        if not existing:
            existing = {
                "session_id": session_id,
                "title": title or "New Chat",
                "created_at": now,
                "updated_at": now,
                "context": {},
                "messages": [],
            }

        existing["messages"] = messages
        existing["updated_at"] = now

        if title:
            existing["title"] = title
        elif existing.get("title") in ("New Chat", "", None) and messages:
            for m in messages:
                if m.get("role") == "user" and m.get("content"):
                    existing["title"] = self.derive_title_from_prompt(m["content"])
                    break

        self._write_json(session_path, existing)

        # Update index
        index = self._read_json(self.index_file, default=[])
        if not isinstance(index, list):
            index = []
        updated_index = []
        found = False
        for item in index:
            if item.get("session_id") == session_id:
                item["title"] = existing["title"]
                item["updated_at"] = now
                item["message_count"] = len(messages)
                updated_index.append(item)
                found = True
            else:
                updated_index.append(item)

        if not found:
            updated_index.insert(0, {
                "session_id": session_id,
                "title": existing["title"],
                "created_at": existing.get("created_at", now),
                "updated_at": now,
                "message_count": len(messages),
            })

        # Keep sorted by updated_at descending
        updated_index.sort(key=lambda x: x.get("updated_at", 0), reverse=True)
        self._write_json(self.index_file, updated_index)

    def load_session(self, session_id: str) -> Optional[Dict[str, Any]]:
        """Load full session record from disk."""
        session_path = self.storage_dir / f"{session_id}.json"
        return self._read_json(session_path, default=None)

    def list_sessions(self, limit: int = 30) -> List[Dict[str, Any]]:
        """List session summaries sorted by most recently updated."""
        index = self._read_json(self.index_file, default=[])
        if not isinstance(index, list):
            return []
        sorted_index = sorted(index, key=lambda x: x.get("updated_at", 0), reverse=True)
        return sorted_index[:limit]

    def delete_session(self, session_id: str) -> bool:
        """Delete session file and remove from index."""
        session_path = self.storage_dir / f"{session_id}.json"
        if session_path.exists():
            try:
                session_path.unlink()
            except Exception as exc:
                logger.warning("Could not remove session file %s: %s", session_path, exc)

        index = self._read_json(self.index_file, default=[])
        if not isinstance(index, list):
            index = []
        new_index = [s for s in index if s.get("session_id") != session_id]
        self._write_json(self.index_file, new_index)
        return True

    def clear_session(self, session_id: str) -> bool:
        """Clear all messages from an active session."""
        session = self.load_session(session_id)
        if session is not None:
            self.save_session(session_id, [], title="New Chat")
            return True
        return False
