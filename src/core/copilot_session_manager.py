from __future__ import annotations

import json
import logging
import os
import re
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_STORAGE_DIR = PROJECT_ROOT / "data" / "copilot_sessions"

_LOCKS_GUARD = threading.Lock()
_DIR_LOCKS: Dict[str, threading.RLock] = {}


def _get_dir_lock(directory: Path) -> threading.RLock:
    key = str(directory.resolve())
    with _LOCKS_GUARD:
        lock = _DIR_LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _DIR_LOCKS[key] = lock
        return lock


def _sanitize_namespace(raw: Optional[str]) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9._-]", "_", str(raw or "").strip())
    return cleaned[:64] or "default"


class CopilotSessionManager:
    """Manages persistent, user-namespaced, thread-safe Copilot conversation histories in JSON files."""

    def __init__(
        self,
        storage_dir: Optional[Path] = None,
        user_id: Optional[str] = None,
        client_id: Optional[str] = None,
    ):
        base_dir = Path(storage_dir) if storage_dir else DEFAULT_STORAGE_DIR
        ns_raw = user_id if user_id is not None else client_id
        self.namespace = _sanitize_namespace(ns_raw) if ns_raw else "default"
        # Preserve legacy flat directory layout for default namespace; isolate named users/clients
        self.storage_dir = base_dir if self.namespace == "default" else (base_dir / "users" / self.namespace)
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self._lock = _get_dir_lock(self.storage_dir)
        self.index_file = self.storage_dir / "index.json"
        self._ensure_index()

    def _ensure_index(self) -> None:
        with self._lock:
            if not self.index_file.exists():
                self._write_json(self.index_file, [])

    def _write_json(self, path: Path, data: Any) -> None:
        """Thread-safe atomic write using temporary file + os.replace to prevent corruption."""
        with self._lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            temp_name: Optional[str] = None
            try:
                with tempfile.NamedTemporaryFile(
                    "w", dir=path.parent, delete=False, encoding="utf-8", suffix=".tmp"
                ) as tf:
                    json.dump(data, tf, indent=2, ensure_ascii=False)
                    tf.flush()
                    os.fsync(tf.fileno())
                    temp_name = tf.name
                os.replace(temp_name, path)
            except Exception:
                if temp_name and os.path.exists(temp_name):
                    try:
                        os.unlink(temp_name)
                    except OSError:
                        pass
                raise

    def _read_json(self, path: Path, default: Any = None) -> Any:
        with self._lock:
            if not path.exists():
                return default
            try:
                with open(path, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception as exc:
                logger.warning("Error reading JSON from %s: %s", path, exc)
                return default

    def _safe_session_path(self, session_id: str) -> Path:
        safe_id = _sanitize_namespace(session_id)
        return self.storage_dir / f"{safe_id}.json"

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
        """Create a new session record and update master index atomically."""
        with self._lock:
            now = time.time()
            rand_suffix = os.urandom(4).hex()
            timestamp_str = time.strftime("%Y%m%d-%H%M%S", time.localtime(now))
            session_id = f"copilot-{timestamp_str}-{rand_suffix}"

            title = initial_title or "New Chat"
            session_payload = {
                "session_id": session_id,
                "namespace": self.namespace,
                "title": title,
                "created_at": now,
                "updated_at": now,
                "context": context or {},
                "messages": [],
            }

            session_path = self._safe_session_path(session_id)
            self._write_json(session_path, session_payload)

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
        """Update messages in a session and auto-derive title atomically."""
        with self._lock:
            session_path = self._safe_session_path(session_id)
            now = time.time()

            existing = self._read_json(session_path)
            if not existing:
                existing = {
                    "session_id": session_id,
                    "namespace": self.namespace,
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

            updated_index.sort(key=lambda x: x.get("updated_at", 0), reverse=True)
            self._write_json(self.index_file, updated_index)

    def load_session(self, session_id: str) -> Optional[Dict[str, Any]]:
        """Load full session record from disk."""
        with self._lock:
            session_path = self._safe_session_path(session_id)
            return self._read_json(session_path, default=None)

    def list_sessions(self, limit: int = 30) -> List[Dict[str, Any]]:
        """List session summaries sorted by most recently updated."""
        with self._lock:
            index = self._read_json(self.index_file, default=[])
            if not isinstance(index, list):
                return []
            sorted_index = sorted(index, key=lambda x: x.get("updated_at", 0), reverse=True)
            return sorted_index[:limit]

    def delete_session(self, session_id: str) -> bool:
        """Delete session file and remove from index atomically."""
        with self._lock:
            session_path = self._safe_session_path(session_id)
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
        with self._lock:
            session = self.load_session(session_id)
            if session is not None:
                self.save_session(session_id, [], title="New Chat")
                return True
            return False
