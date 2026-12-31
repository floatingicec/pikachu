"""Database persistence layer for Trade Idea Candidates."""

from contextlib import contextmanager
import datetime
import json
import logging
import threading
import time
import duckdb
import pandas as pd
from src.core.config import RISKV_DUCKDB_PATH

from src.analytics.engines.trade_idea_funnel_engine import CANDIDATE_COLUMNS

logger = logging.getLogger(__name__)

_DB_LOCK = threading.RLock()
_DB_INITIALIZED = False
_LOCK_RETRY_ATTEMPTS = 4
_LOCK_RETRY_BASE_SEC = 0.08


def _is_duckdb_lock_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return (
        "cannot open file" in msg
        or "being used by another process" in msg
        or "could not set lock" in msg
        or "conflicting lock" in msg
    )


def _connect_with_retry(
    read_only: bool = True,
    retries: int = _LOCK_RETRY_ATTEMPTS,
    base_delay: float = _LOCK_RETRY_BASE_SEC,
):
    """Connect to RISKV_DUCKDB_PATH with bounded exponential backoff on lock errors."""
    last_exc: Exception | None = None
    attempts = max(1, int(retries))
    for attempt in range(attempts):
        try:
            return duckdb.connect(str(RISKV_DUCKDB_PATH), read_only=read_only)
        except Exception as exc:
            last_exc = exc
            if attempt + 1 < attempts and _is_duckdb_lock_error(exc):
                time.sleep(base_delay * (2 ** attempt))
                continue
            raise
    raise last_exc  # pragma: no cover


def get_duckdb(read_only: bool = True):
    """Open the governed local trade-idea store with bounded lock retry.

    Kept as a small module-level seam for callers/tests that provide a managed
    connection; callers should always close the returned connection in a
    ``finally`` block.
    """
    return _connect_with_retry(read_only=read_only)


@contextmanager
def _managed_duckdb(read_only: bool = True):
    """Context manager guaranteeing deterministic DuckDB connection close."""
    with _DB_LOCK:
        con = get_duckdb(read_only=read_only)
        try:
            yield con
        finally:
            if con is not None and hasattr(con, "close"):
                try:
                    con.close()
                except Exception:
                    pass


def _ensure_initialized() -> None:
    """Lazily initialize schema once per process (avoids import-time write locks)."""
    global _DB_INITIALIZED
    if _DB_INITIALIZED:
        return
    with _DB_LOCK:
        if not _DB_INITIALIZED:
            init_db()


ACTION_AUDIT_COLUMNS = ["Action ID", "Created At", "Candidate", "Priority", "Action", "Route", "Open", "Summary", "Status", "Review Note"]
ACTION_AUDIT_STATUSES = {"Staged", "Reviewing", "Validated", "Monitoring", "Rejected"}

def _schema_exists_readonly() -> bool:
    """Check via read_only=True whether required tables & review_note column already exist."""
    if not RISKV_DUCKDB_PATH.exists():
        return False
    try:
        with _managed_duckdb(read_only=True) as con:
            tables = {
                row[0]
                for row in con.execute(
                    "SELECT table_name FROM information_schema.tables "
                    "WHERE table_name IN ('trade_idea_candidates', 'trade_idea_action_audit')"
                ).fetchall()
            }
            if tables != {"trade_idea_candidates", "trade_idea_action_audit"}:
                return False
            cols = {
                row[0]
                for row in con.execute(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_name = 'trade_idea_action_audit'"
                ).fetchall()
            }
            return "review_note" in cols
    except Exception:
        return False


def init_db() -> None:
    """Initialize the trade_idea_candidates & audit tables if they don't exist."""
    global _DB_INITIALIZED
    try:
        # Fast read-only pre-check avoids acquiring an exclusive write lock when schema exists.
        if _schema_exists_readonly():
            _DB_INITIALIZED = True
            return
        with _managed_duckdb(read_only=False) as con:
            con.execute("""
                CREATE TABLE IF NOT EXISTS trade_idea_candidates (
                    id VARCHAR PRIMARY KEY,
                    created_at TIMESTAMP,
                    candidate VARCHAR,
                    asset_class VARCHAR,
                    source VARCHAR,
                    expression VARCHAR,
                    priority VARCHAR,
                    evidence VARCHAR,
                    status VARCHAR
                )
            """)
            con.execute("""
                CREATE TABLE IF NOT EXISTS trade_idea_action_audit (
                    id VARCHAR PRIMARY KEY,
                    created_at TIMESTAMP,
                    candidate VARCHAR,
                    priority VARCHAR,
                    evidence VARCHAR,
                    action_label VARCHAR,
                    route VARCHAR,
                    href VARCHAR,
                    summary VARCHAR,
                    payload_json VARCHAR,
                    status VARCHAR,
                    review_note VARCHAR
                )
            """)
            con.execute("ALTER TABLE trade_idea_action_audit ADD COLUMN IF NOT EXISTS review_note VARCHAR")
        _DB_INITIALIZED = True
    except Exception as e:
        if _is_duckdb_lock_error(e):
            logger.warning("Deferred trade_idea_candidates table init due to DuckDB lock contention: %s", e)
        else:
            logger.error(f"Failed to initialize trade_idea_candidates table: {e}")

def save_candidates(df: pd.DataFrame) -> None:
    """Save new candidates to the database. Updates existing candidates by candidate + source."""
    if df.empty:
        return
        
    required = set(CANDIDATE_COLUMNS)
    if not required.issubset(df.columns):
        logger.warning(f"Cannot save candidates: missing required columns. Got {df.columns}")
        return

    try:
        _ensure_initialized()
        # Prepare data
        insert_df = df.copy()
        
        # Generate stable IDs based on Candidate and Source
        insert_df["id"] = insert_df["Candidate"] + "_" + insert_df["Source"]
        # Replace spaces and special characters in ID for safety, though DuckDB handles it
        insert_df["id"] = insert_df["id"].str.replace(" ", "_").str.replace("-", "_")
        
        insert_df["created_at"] = datetime.datetime.now()
        insert_df["status"] = "Active"
        
        # Rename columns to match DB schema
        db_cols = {
            "Candidate": "candidate",
            "Asset Class": "asset_class",
            "Source": "source",
            "Expression": "expression",
            "Priority": "priority",
            "Evidence": "evidence"
        }
        insert_df = insert_df.rename(columns=db_cols)
        
        # Select only the DB columns
        final_cols = ["id", "created_at", "candidate", "asset_class", "source", "expression", "priority", "evidence", "status"]
        insert_df = insert_df[final_cols]
        
        # Insert using ON CONFLICT DO UPDATE and expire superseded rows per refreshed source
        refreshed_sources: dict[str, list[str]] = {}
        for src, grp in insert_df.groupby("source"):
            refreshed_sources[str(src)] = [str(x) for x in grp["id"].dropna().unique().tolist()]

        with _managed_duckdb(read_only=False) as con:
            con.register('df_view', insert_df)
            con.execute("""
                INSERT INTO trade_idea_candidates
                SELECT * FROM df_view
                ON CONFLICT (id) DO UPDATE SET
                    created_at = EXCLUDED.created_at,
                    priority = EXCLUDED.priority,
                    evidence = EXCLUDED.evidence,
                    status = 'Active'
            """)
            for src, active_ids in refreshed_sources.items():
                if not active_ids:
                    continue
                placeholders = ", ".join(["?"] * len(active_ids))
                con.execute(
                    f"""
                    UPDATE trade_idea_candidates
                    SET status = 'Expired'
                    WHERE source = ? AND status = 'Active' AND id NOT IN ({placeholders})
                    """,
                    [src, *active_ids],
                )
    except Exception as e:
        logger.error(f"Failed to save candidates to DB: {e}")

def load_active_candidates() -> pd.DataFrame:
    """Load all active candidates from the database."""
    try:
        with _managed_duckdb(read_only=True) as con:
            tables = con.execute("SELECT table_name FROM information_schema.tables WHERE table_name='trade_idea_candidates'").fetchall()
            if not tables:
                return pd.DataFrame(columns=CANDIDATE_COLUMNS)

            df = con.execute("SELECT * FROM trade_idea_candidates WHERE status = 'Active' ORDER BY created_at DESC").df()
        
        if df.empty:
            return pd.DataFrame(columns=CANDIDATE_COLUMNS)
            
        # Map back to UI columns
        ui_cols = {
            "candidate": "Candidate",
            "asset_class": "Asset Class",
            "source": "Source",
            "expression": "Expression",
            "priority": "Priority",
            "evidence": "Evidence"
        }
        df = df.rename(columns=ui_cols)
        
        # Return only the expected UI columns
        return df[CANDIDATE_COLUMNS]
    except Exception as e:
        logger.error(f"Failed to load candidates from DB: {e}")
        return pd.DataFrame(columns=CANDIDATE_COLUMNS)


def _safe_id(value: str) -> str:
    import re

    return re.sub(r"[^A-Za-z0-9_]+", "_", str(value).strip()).strip("_") or "record"


def _action_pack_rows(packs: list[dict]) -> pd.DataFrame:
    rows = []
    now = datetime.datetime.now()
    for pack in packs or []:
        candidate = str(pack.get("candidate", ""))
        priority = str(pack.get("priority", ""))
        evidence = str(pack.get("evidence", ""))
        for action in pack.get("actions", []) or []:
            label = str(action.get("label", ""))
            rows.append(
                {
                    "id": _safe_id(f"{candidate}_{label}"),
                    "created_at": now,
                    "candidate": candidate,
                    "priority": priority,
                    "evidence": evidence,
                    "action_label": label,
                    "route": str(action.get("route", "")),
                    "href": str(action.get("href", action.get("route", ""))),
                    "summary": str(action.get("summary", "")),
                    "payload_json": json.dumps(action.get("payload", {}), separators=(",", ":"), sort_keys=True),
                    "status": "Staged",
                    "review_note": "",
                }
            )
    return pd.DataFrame(
        rows,
        columns=[
            "id",
            "created_at",
            "candidate",
            "priority",
            "evidence",
            "action_label",
            "route",
            "href",
            "summary",
            "payload_json",
            "status",
            "review_note",
        ],
    )


def save_action_packs(packs: list[dict]) -> None:
    """Persist workflow handoffs created from top Trade Idea Funnel action packs."""
    insert_df = _action_pack_rows(packs)
    if insert_df.empty:
        return

    try:
        _ensure_initialized()
        with _managed_duckdb(read_only=False) as con:
            con.register("action_pack_view", insert_df)
            con.execute("""
                INSERT INTO trade_idea_action_audit
                SELECT * FROM action_pack_view
                ON CONFLICT (id) DO UPDATE SET
                    created_at = EXCLUDED.created_at,
                    priority = EXCLUDED.priority,
                    evidence = EXCLUDED.evidence,
                    route = EXCLUDED.route,
                    href = EXCLUDED.href,
                    summary = EXCLUDED.summary,
                    payload_json = EXCLUDED.payload_json
            """)
    except Exception as e:
        logger.error(f"Failed to save action packs to DB: {e}")


def load_action_audit(limit: int = 50) -> pd.DataFrame:
    """Load recent action-pack handoffs as a PM-readable audit table."""
    try:
        with _managed_duckdb(read_only=True) as con:
            tables = con.execute("SELECT table_name FROM information_schema.tables WHERE table_name='trade_idea_action_audit'").fetchall()
            if not tables:
                return pd.DataFrame(columns=ACTION_AUDIT_COLUMNS)

            df = con.execute(
                """
                SELECT id, created_at, candidate, priority, action_label, route, href, summary, status, review_note
                FROM trade_idea_action_audit
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (int(limit),),
            ).df()
        if df.empty:
            return pd.DataFrame(columns=ACTION_AUDIT_COLUMNS)

        df["open_link"] = df["href"].apply(lambda href: f"[Open]({href})" if href else "")
        return df.rename(
            columns={
                "id": "Action ID",
                "created_at": "Created At",
                "candidate": "Candidate",
                "priority": "Priority",
                "action_label": "Action",
                "route": "Route",
                "open_link": "Open",
                "summary": "Summary",
                "status": "Status",
                "review_note": "Review Note",
            }
        )[ACTION_AUDIT_COLUMNS]
    except Exception as e:
        logger.error(f"Failed to load action audit from DB: {e}")
        return pd.DataFrame(columns=ACTION_AUDIT_COLUMNS)


def update_action_audit_status(action_id: str, status: str, review_note: str = "") -> None:
    """Move an audited workflow handoff through the PM review lifecycle."""
    if status not in ACTION_AUDIT_STATUSES:
        logger.warning("Ignoring unsupported action audit status: %s", status)
        return

    try:
        _ensure_initialized()
        with _managed_duckdb(read_only=False) as con:
            con.execute(
                "UPDATE trade_idea_action_audit SET status = ?, review_note = ? WHERE id = ?",
                (status, review_note or "", action_id),
            )
    except Exception as e:
        logger.error(f"Failed to update action audit status for {action_id}: {e}")

def archive_candidate(candidate_id: str) -> None:
    """Archive a candidate so it no longer shows up in the active queue."""
    try:
        _ensure_initialized()
        with _managed_duckdb(read_only=False) as con:
            con.execute("UPDATE trade_idea_candidates SET status = 'Archived' WHERE id = ?", (candidate_id,))
    except Exception as e:
        logger.error(f"Failed to archive candidate {candidate_id}: {e}")
