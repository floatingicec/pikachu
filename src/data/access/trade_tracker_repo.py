# -*- coding: utf-8 -*-
"""Governed MariaDB Trade Tracker repository (accessed via Unified DAO).

Persists scanned & backtested trade ideas in ``tracked_trade_ideas`` on the
canonical SQL store (eliminating local DuckDB write-lock contention) and
computes live mark-to-market P&L against ``unified_dao.market`` under the
Strict Zero-Mock Policy.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import json
import logging
import math
from typing import Any, Dict, List, Mapping, Optional, Sequence

import numpy as np
import pandas as pd
from sqlalchemy import text

from src.core.trade_ticket import TradeTicket

logger = logging.getLogger(__name__)

TRACKER_STATUSES: tuple[str, ...] = (
    "Idea",
    "Backtested",
    "Watching",
    "Live",
    "Closed",
    "Rejected",
)

_CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS tracked_trade_ideas (
    ticket_id VARCHAR(64) PRIMARY KEY,
    created_at VARCHAR(40) NOT NULL,
    updated_at VARCHAR(40) NOT NULL,
    status VARCHAR(24) NOT NULL DEFAULT 'Idea',
    source_tab VARCHAR(64) NOT NULL DEFAULT 'unknown',
    symbol VARCHAR(64) NOT NULL,
    canonical_ticker VARCHAR(80) NOT NULL,
    asset_class VARCHAR(32) NOT NULL DEFAULT 'fx',
    instrument_type VARCHAR(32) NOT NULL DEFAULT 'spot',
    secondary_symbol VARCHAR(64) NULL,
    direction VARCHAR(16) NOT NULL DEFAULT 'LONG',
    notional DOUBLE NOT NULL DEFAULT 10000000.0,
    entry_level DOUBLE NULL,
    stop_loss DOUBLE NULL,
    take_profit DOUBLE NULL,
    exit_level DOUBLE NULL,
    horizon_days INT NOT NULL DEFAULT 90,
    strategy VARCHAR(128) NOT NULL DEFAULT 'discretionary',
    conviction DOUBLE NULL,
    rationale TEXT NULL,
    review_note TEXT NULL,
    option_spec_json TEXT NULL,
    backtest_target VARCHAR(32) NOT NULL DEFAULT 'strategy',
    backtest_params_json TEXT NULL,
    signal_snapshot_json TEXT NULL,
    backtest_summary_json TEXT NULL
)
"""


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _clean_float(val: Any) -> Optional[float]:
    if val is None or val == "" or isinstance(val, bool):
        return None
    try:
        f = float(val)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def _dumps_json(obj: Any) -> str:
    if not obj:
        return "{}"
    return json.dumps(obj, default=str)


def _loads_json(raw: Any) -> Dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if not raw or not isinstance(raw, str):
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


def ensure_tracked_ideas_table(data_access: Any) -> None:
    """Idempotently ensure ``tracked_trade_ideas`` exists in canonical SQL."""
    with data_access.canonical_transaction() as conn:
        conn.execute(text(_CREATE_TABLE_SQL))


def _resolve_live_entry_price(data_access: Any, canonical_ticker: str) -> Optional[float]:
    """Best-effort live close lookup from canonical DAO (allow_ingest=False, Zero-Mock)."""
    market = getattr(data_access, "market", None)
    if market is None or not canonical_ticker:
        return None
    try:
        end_d = date.today()
        start_d = end_d - timedelta(days=14)
        if hasattr(market, "ensure_history"):
            res = market.ensure_history(
                symbols=(canonical_ticker,),
                start=start_d,
                end=end_d,
                fields=("close_price",),
                allow_ingest=False,
            )
        else:
            res = market.history(symbols=(canonical_ticker,), start=start_d, end=end_d, fields=("close_price",))
        df = getattr(res, "data", None)
        if isinstance(df, pd.DataFrame) and not df.empty:
            if isinstance(df.columns, pd.MultiIndex) and "close_price" in df.columns.get_level_values(-1):
                df = df.xs("close_price", axis=1, level=-1)
            col = canonical_ticker if canonical_ticker in df.columns else df.columns[0]
            ser = pd.to_numeric(df[col], errors="coerce").dropna()
            if not ser.empty:
                val = float(ser.iloc[-1])
                return val if math.isfinite(val) else None
    except Exception as exc:
        logger.debug("Live entry price lookup skipped for %s: %s", canonical_ticker, exc)
    return None


def upsert_tracked_idea(
    data_access: Any,
    ticket: TradeTicket | Mapping[str, Any],
    *,
    status: Optional[str] = None,
    review_note: Optional[str] = None,
) -> Dict[str, Any]:
    """Insert or update a TradeTicket inside ``tracked_trade_ideas``."""
    ensure_tracked_ideas_table(data_access)
    tk = ticket if isinstance(ticket, TradeTicket) else TradeTicket.from_dict(dict(ticket))
    eff_status = status if status in TRACKER_STATUSES else tk.tracker_status
    if eff_status not in TRACKER_STATUSES:
        eff_status = "Idea"
    canon = tk.canonical_ticker()
    entry_lvl = tk.entry_level
    if entry_lvl is None:
        entry_lvl = _resolve_live_entry_price(data_access, canon)
    now_iso = _now_iso()

    params = {
        "ticket_id": tk.ticket_id,
        "created_at": tk.created_at or now_iso,
        "updated_at": now_iso,
        "status": eff_status,
        "source_tab": tk.source_tab,
        "symbol": tk.symbol,
        "canonical_ticker": canon,
        "asset_class": tk.asset_class,
        "instrument_type": tk.instrument_type,
        "secondary_symbol": tk.secondary_symbol,
        "direction": tk.direction,
        "notional": float(tk.notional),
        "entry_level": _clean_float(entry_lvl),
        "stop_loss": _clean_float(tk.stop_loss),
        "take_profit": _clean_float(tk.take_profit),
        "exit_level": None,
        "horizon_days": int(tk.horizon_days),
        "strategy": tk.strategy,
        "conviction": _clean_float(tk.conviction),
        "rationale": tk.rationale or "",
        "review_note": (review_note or "").strip(),
        "option_spec_json": _dumps_json(tk.option_spec),
        "backtest_target": tk.backtest_target,
        "backtest_params_json": _dumps_json(tk.backtest_params),
        "signal_snapshot_json": _dumps_json(tk.signal_snapshot),
        "backtest_summary_json": _dumps_json(tk.backtest_summary),
    }

    with data_access.canonical_transaction() as conn:
        exists = conn.execute(
            text("SELECT 1 FROM tracked_trade_ideas WHERE ticket_id = :tid"),
            {"tid": tk.ticket_id},
        ).fetchone()
        if exists:
            conn.execute(
                text(
                    """
                    UPDATE tracked_trade_ideas
                    SET updated_at = :updated_at,
                        status = :status,
                        entry_level = COALESCE(:entry_level, entry_level),
                        stop_loss = COALESCE(:stop_loss, stop_loss),
                        take_profit = COALESCE(:take_profit, take_profit),
                        conviction = COALESCE(:conviction, conviction),
                        rationale = CASE WHEN :rationale <> '' THEN :rationale ELSE rationale END,
                        review_note = CASE WHEN :review_note <> '' THEN :review_note ELSE review_note END,
                        option_spec_json = CASE WHEN :option_spec_json <> '{}' THEN :option_spec_json ELSE option_spec_json END,
                        backtest_params_json = CASE WHEN :backtest_params_json <> '{}' THEN :backtest_params_json ELSE backtest_params_json END,
                        signal_snapshot_json = CASE WHEN :signal_snapshot_json <> '{}' THEN :signal_snapshot_json ELSE signal_snapshot_json END,
                        backtest_summary_json = CASE WHEN :backtest_summary_json <> '{}' THEN :backtest_summary_json ELSE backtest_summary_json END
                    WHERE ticket_id = :ticket_id
                    """
                ),
                params,
            )
        else:
            conn.execute(
                text(
                    """
                    INSERT INTO tracked_trade_ideas (
                        ticket_id, created_at, updated_at, status, source_tab,
                        symbol, canonical_ticker, asset_class, instrument_type, secondary_symbol,
                        direction, notional, entry_level, stop_loss, take_profit, exit_level,
                        horizon_days, strategy, conviction, rationale, review_note,
                        option_spec_json, backtest_target, backtest_params_json,
                        signal_snapshot_json, backtest_summary_json
                    ) VALUES (
                        :ticket_id, :created_at, :updated_at, :status, :source_tab,
                        :symbol, :canonical_ticker, :asset_class, :instrument_type, :secondary_symbol,
                        :direction, :notional, :entry_level, :stop_loss, :take_profit, :exit_level,
                        :horizon_days, :strategy, :conviction, :rationale, :review_note,
                        :option_spec_json, :backtest_target, :backtest_params_json,
                        :signal_snapshot_json, :backtest_summary_json
                    )
                    """
                ),
                params,
            )
    return params


def update_tracked_idea(
    data_access: Any,
    ticket_id: str,
    *,
    status: Optional[str] = None,
    stop_loss: Optional[float] = None,
    take_profit: Optional[float] = None,
    entry_level: Optional[float] = None,
    exit_level: Optional[float] = None,
    review_note: Optional[str] = None,
    backtest_summary: Optional[Mapping[str, Any]] = None,
) -> bool:
    """Patch mutable lifecycle / risk / backtest fields for a tracked idea."""
    ensure_tracked_ideas_table(data_access)
    sets: List[str] = ["updated_at = :updated_at"]
    params: Dict[str, Any] = {"ticket_id": str(ticket_id).strip(), "updated_at": _now_iso()}
    if status is not None and status in TRACKER_STATUSES:
        sets.append("status = :status")
        params["status"] = status
    if stop_loss is not None:
        sets.append("stop_loss = :stop_loss")
        params["stop_loss"] = _clean_float(stop_loss)
    if take_profit is not None:
        sets.append("take_profit = :take_profit")
        params["take_profit"] = _clean_float(take_profit)
    if entry_level is not None:
        sets.append("entry_level = :entry_level")
        params["entry_level"] = _clean_float(entry_level)
    if exit_level is not None:
        sets.append("exit_level = :exit_level")
        params["exit_level"] = _clean_float(exit_level)
    if review_note is not None:
        sets.append("review_note = :review_note")
        params["review_note"] = str(review_note).strip()
    if backtest_summary is not None:
        sets.append("backtest_summary_json = :backtest_summary_json")
        params["backtest_summary_json"] = _dumps_json(dict(backtest_summary))

    with data_access.canonical_transaction() as conn:
        res = conn.execute(
            text(f"UPDATE tracked_trade_ideas SET {', '.join(sets)} WHERE ticket_id = :ticket_id"),
            params,
        )
        return bool(getattr(res, "rowcount", 1) > 0)


def delete_tracked_idea(data_access: Any, ticket_id: str) -> bool:
    """Remove a tracked idea by ticket_id."""
    ensure_tracked_ideas_table(data_access)
    with data_access.canonical_transaction() as conn:
        res = conn.execute(
            text("DELETE FROM tracked_trade_ideas WHERE ticket_id = :ticket_id"),
            {"ticket_id": str(ticket_id).strip()},
        )
        return bool(getattr(res, "rowcount", 0) > 0)


def _fetch_latest_marks(data_access: Any, tickers: Sequence[str]) -> Dict[str, tuple[float, str]]:
    """Batch-fetch latest close prices & as_of dates from canonical DAO (Zero-Mock, allow_ingest=False)."""
    uniq = tuple(dict.fromkeys(str(t).strip() for t in tickers if str(t or "").strip()))
    if not uniq:
        return {}
    market = getattr(data_access, "market", None)
    if market is None:
        return {}
    try:
        end_d = date.today()
        start_d = end_d - timedelta(days=14)
        if hasattr(market, "ensure_history"):
            res = market.ensure_history(
                symbols=uniq,
                start=start_d,
                end=end_d,
                fields=("close_price",),
                allow_ingest=False,
            )
        else:
            res = market.history(symbols=uniq, start=start_d, end=end_d, fields=("close_price",))
        df = getattr(res, "data", None)
    except Exception as exc:
        logger.debug("Tracker live mark batch fetch failed: %s", exc)
        return {}
    if not isinstance(df, pd.DataFrame) or df.empty:
        return {}
    work = df.copy()
    if isinstance(work.columns, pd.MultiIndex) and "close_price" in work.columns.get_level_values(-1):
        work = work.xs("close_price", axis=1, level=-1)
    elif {"trade_date", "symbol", "close_price"}.issubset(work.columns):
        work = work.pivot_table(index="trade_date", columns="symbol", values="close_price", aggfunc="last")
    work.index = pd.to_datetime(work.index, errors="coerce")
    work = work[~work.index.isna()].sort_index()
    marks: Dict[str, tuple[float, str]] = {}
    for sym in uniq:
        if sym in work.columns:
            ser = pd.to_numeric(work[sym], errors="coerce").dropna()
            if not ser.empty:
                val = float(ser.iloc[-1])
                if math.isfinite(val):
                    marks[sym] = (val, str(ser.index[-1].date()))
    return marks


def list_tracked_ideas(
    data_access: Any,
    *,
    status: Optional[str] = None,
    source_tab: Optional[str] = None,
    limit: int = 200,
    enrich_mtm: bool = True,
) -> pd.DataFrame:
    """Load tracked ideas from canonical SQL and enrich with live DAO MTM PnL."""
    ensure_tracked_ideas_table(data_access)
    clauses: List[str] = []
    params: Dict[str, Any] = {"lim": int(max(1, min(limit, 1000)))}
    if status and status != "All":
        clauses.append("status = :status")
        params["status"] = status
    if source_tab and source_tab != "All":
        clauses.append("source_tab = :source_tab")
        params["source_tab"] = source_tab
    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = f"SELECT * FROM tracked_trade_ideas {where_sql} ORDER BY updated_at DESC LIMIT :lim"
    with data_access.canonical_connection() as conn:
        rows = conn.execute(text(sql), params).mappings().all()
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame([dict(r) for r in rows])

    marks = _fetch_latest_marks(data_access, df["canonical_ticker"].tolist()) if enrich_mtm else {}
    live_marks: List[Optional[float]] = []
    mark_dates: List[Optional[str]] = []
    pnl_pcts: List[Optional[float]] = []
    pnl_bps: List[Optional[float]] = []
    bt_labels: List[str] = []
    struct_labels: List[str] = []

    for _, r in df.iterrows():
        canon = str(r.get("canonical_ticker") or "")
        entry = _clean_float(r.get("entry_level"))
        exit_l = _clean_float(r.get("exit_level"))
        st = str(r.get("status") or "Idea")
        sign = 1.0 if str(r.get("direction") or "LONG").upper() == "LONG" else -1.0
        ac = str(r.get("asset_class") or "fx").lower()

        mk_tuple = marks.get(canon)
        mk = exit_l if (st == "Closed" and exit_l is not None) else (mk_tuple[0] if mk_tuple else None)
        mk_dt = mk_tuple[1] if mk_tuple else None
        live_marks.append(mk)
        mark_dates.append(mk_dt)

        if entry is not None and mk is not None and entry != 0.0:
            if ac == "rates":
                # Yield moves in bps; Receive (LONG) gains when yields fall
                bp = (entry - mk) * 100.0 * sign
                pnl_bps.append(round(bp, 2))
                pnl_pcts.append(round(bp / 100.0, 4))
            else:
                pct = ((mk / entry) - 1.0) * 100.0 * sign
                pnl_pcts.append(round(pct, 3))
                pnl_bps.append(round(pct * 100.0, 1))
        else:
            pnl_pcts.append(None)
            pnl_bps.append(None)

        bt = _loads_json(r.get("backtest_summary_json"))
        if bt:
            sh = _clean_float(bt.get("sharpe"))
            hr = _clean_float(bt.get("hit_rate_pct"))
            dd = _clean_float(bt.get("max_dd_pct"))
            parts = []
            if sh is not None:
                parts.append(f"SR {sh:.2f}")
            if hr is not None:
                parts.append(f"Hit {hr:.0f}%")
            if dd is not None:
                parts.append(f"DD {dd:.1f}%")
            bt_labels.append(" · ".join(parts) if parts else "Attached")
        else:
            bt_labels.append("—")

        opt = _loads_json(r.get("option_spec_json"))
        itype = str(r.get("instrument_type") or "spot")
        if opt:
            ten = opt.get("tenor") or ""
            k_lbl = opt.get("strike_label") or (f"K={opt['strike']}" if opt.get("strike") is not None else "")
            b_lbl = opt.get("barrier_label") or (f"B={opt['barrier']}" if opt.get("barrier") is not None else "")
            struct_labels.append(" ".join(x for x in (itype.upper(), str(ten), str(k_lbl), str(b_lbl)) if x).strip())
        else:
            struct_labels.append(itype.upper())

    df["live_mark"] = live_marks
    df["mark_as_of"] = mark_dates
    df["mtm_pnl_pct"] = pnl_pcts
    df["mtm_pnl_bps"] = pnl_bps
    df["backtest_badge"] = bt_labels
    df["structure_summary"] = struct_labels
    return df


def summarize_tracker_performance(df: pd.DataFrame) -> Dict[str, Any]:
    """Compute lifecycle counts and win-rate / avg-PnL attribution by source scanner."""
    counts = {s: 0 for s in TRACKER_STATUSES}
    if df is None or df.empty:
        return {"counts": counts, "total": 0, "scored": 0, "win_rate_pct": None, "avg_pnl_pct": None, "by_source": []}
    obs = df["status"].value_counts().to_dict()
    for s in TRACKER_STATUSES:
        counts[s] = int(obs.get(s, 0))
    active_df = df[df["status"].isin(["Watching", "Live", "Closed", "Backtested"])].copy()
    pnl_ser = pd.to_numeric(active_df.get("mtm_pnl_pct"), errors="coerce").dropna()
    win_rate = float((pnl_ser > 0).mean() * 100.0) if not pnl_ser.empty else None
    avg_pnl = float(pnl_ser.mean()) if not pnl_ser.empty else None

    by_source: List[Dict[str, Any]] = []
    if "source_tab" in df.columns:
        for src, grp in df.groupby("source_tab"):
            gp = pd.to_numeric(grp.get("mtm_pnl_pct"), errors="coerce").dropna()
            by_source.append({
                "Source Scanner": str(src),
                "Ideas": int(len(grp)),
                "Live/Closed": int(grp["status"].isin(["Live", "Closed"]).sum()),
                "Win Rate (%)": round(float((gp > 0).mean() * 100.0), 1) if not gp.empty else None,
                "Avg MTM (%)": round(float(gp.mean()), 3) if not gp.empty else None,
            })
        by_source.sort(key=lambda x: x["Ideas"], reverse=True)
    return {
        "counts": counts,
        "total": int(len(df)),
        "scored": int(len(pnl_ser)),
        "win_rate_pct": round(win_rate, 1) if win_rate is not None else None,
        "avg_pnl_pct": round(avg_pnl, 3) if avg_pnl is not None else None,
        "by_source": by_source,
    }


__all__ = [
    "TRACKER_STATUSES",
    "delete_tracked_idea",
    "ensure_tracked_ideas_table",
    "list_tracked_ideas",
    "summarize_tracker_performance",
    "update_tracked_idea",
    "upsert_tracked_idea",
]
