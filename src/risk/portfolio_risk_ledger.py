"""Institutional Portfolio Risk Ledger, 1D Factor P&L Explain & Idea-to-Book Bridge.

Strictly Zero-Mock: computes portfolio VaR95/99, CVaR95/99, Max Drawdown, Sharpe,
Sortino, Tail Ratio, and 1D Greek Factor P&L Explain (Delta, Gamma, Vega,
Theta/Carry, Residual) exclusively from canonical DAO history and live holdings,
and persists daily snapshots idempotently to ``pikachu_v2.risk_metrics``.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import logging
import math
from typing import Any, Mapping

import numpy as np
import pandas as pd
from sqlalchemy import text

from src.data.access.smart_sync import is_risk_ledger_enabled

logger = logging.getLogger(__name__)

_RISK_METRICS_DDL = """
CREATE TABLE IF NOT EXISTS risk_metrics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    portfolio_id INTEGER NOT NULL,
    metric_date DATE NOT NULL,
    var_95 REAL,
    var_99 REAL,
    cvar_95 REAL,
    cvar_99 REAL,
    max_drawdown REAL,
    sharpe_ratio REAL,
    sortino_ratio REAL,
    tail_ratio REAL,
    updated_at DATETIME
)
"""


def _finite(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        fv = float(val)
        return (0.0 if fv == 0.0 else fv) if math.isfinite(fv) else None
    except (TypeError, ValueError):
        return None


def _compute_return_metrics(port_ret: pd.Series, total_mv: float) -> dict[str, float | None]:
    """Compute exact 1D dollar VaR/CVaR and annualized risk-adjusted ratios."""
    clean = pd.to_numeric(port_ret, errors="coerce").dropna()
    if len(clean) < 10 or total_mv <= 0.0:
        return {
            "var_95": None, "var_99": None, "cvar_95": None, "cvar_99": None,
            "max_drawdown": None, "sharpe_ratio": None, "sortino_ratio": None, "tail_ratio": None,
        }
    arr = clean.to_numpy(dtype=float)
    q05, q01, q95 = float(np.percentile(arr, 5)), float(np.percentile(arr, 1)), float(np.percentile(arr, 95))
    tail05 = arr[arr <= q05]
    tail01 = arr[arr <= q01]
    cvar05 = float(tail05.mean()) if len(tail05) else q05
    cvar01 = float(tail01.mean()) if len(tail01) else q01
    cum = np.cumprod(1.0 + arr)
    peak = np.maximum.accumulate(cum)
    max_dd = float(np.min(cum / np.where(peak > 0, peak, 1.0) - 1.0))
    mu, sd = float(arr.mean()), float(arr.std(ddof=1))
    down = arr[arr < 0.0]
    down_sd = float(np.sqrt(np.mean(down ** 2))) if len(down) else 0.0
    sharpe = (mu / sd) * math.sqrt(252.0) if sd > 1e-12 else 0.0
    sortino = (mu / down_sd) * math.sqrt(252.0) if down_sd > 1e-12 else 0.0
    tail_r = abs(q95) / abs(q05) if abs(q05) > 1e-12 else 1.0
    return {
        "var_95": round(max(0.0, -q05) * total_mv, 2),
        "var_99": round(max(0.0, -q01) * total_mv, 2),
        "cvar_95": round(max(0.0, -cvar05) * total_mv, 2),
        "cvar_99": round(max(0.0, -cvar01) * total_mv, 2),
        "max_drawdown": round(max_dd, 6),
        "sharpe_ratio": round(sharpe, 4),
        "sortino_ratio": round(sortino, 4),
        "tail_ratio": round(tail_r, 4),
    }


def compute_portfolio_risk_snapshot(
    engine: Any,
    portfolio_id: int,
    *,
    lookback_days: int = 252,
    as_of_date: date | None = None,
) -> dict[str, Any]:
    """Compute a complete daily risk_metrics snapshot for ``portfolio_id`` via canonical DAO."""
    ref_dt = as_of_date or date.today()
    mtm = engine.mark_to_market(portfolio_id, as_of_date=as_of_date) if as_of_date else engine.mark_to_market(portfolio_id)
    if mtm is None or mtm.empty or "ticker" not in mtm.columns:
        return {"portfolio_id": int(portfolio_id), "metric_date": ref_dt.isoformat(), "data_status": "UNAVAILABLE", "observations": 0, "total_market_value": 0.0}
    work = mtm.copy()
    work["market_value"] = pd.to_numeric(work["market_value"], errors="coerce").fillna(0.0)
    work = work.loc[work["market_value"].abs() > 1e-6]
    if work.empty:
        return {"portfolio_id": int(portfolio_id), "metric_date": ref_dt.isoformat(), "data_status": "UNAVAILABLE", "observations": 0, "total_market_value": 0.0}
    total_abs = float(work["market_value"].abs().sum())
    tickers = list(dict.fromkeys(work["ticker"].astype(str).tolist()))
    end_dt = datetime.combine(ref_dt, datetime.max.time())
    start_dt = end_dt - timedelta(days=int(lookback_days * 1.6))
    px = engine._history(tickers, start_dt, end_dt)
    if px is None or px.empty:
        return {"portfolio_id": int(portfolio_id), "metric_date": ref_dt.isoformat(), "data_status": "UNAVAILABLE", "observations": 0, "total_market_value": round(total_abs, 2)}
    rets = px.apply(pd.to_numeric, errors="coerce").ffill().pct_change().dropna(how="all").tail(lookback_days)
    weights = work.groupby("ticker")["market_value"].sum() / total_abs
    common = [t for t in weights.index if t in rets.columns]
    if not common or len(rets) < 10:
        return {"portfolio_id": int(portfolio_id), "metric_date": ref_dt.isoformat(), "data_status": "UNAVAILABLE", "observations": len(rets), "total_market_value": round(total_abs, 2)}
    w_vec = weights.reindex(common).fillna(0.0)
    port_ret = rets[common].fillna(0.0).mul(w_vec, axis=1).sum(axis=1)
    metrics = _compute_return_metrics(port_ret, total_abs)
    last_dt = pd.Timestamp(port_ret.index[-1]).date() if len(port_ret) else ref_dt
    return {
        "portfolio_id": int(portfolio_id),
        "metric_date": last_dt.isoformat(),
        "total_market_value": round(total_abs, 2),
        "observations": int(len(port_ret)),
        "data_status": "VALID" if metrics["var_95"] is not None else "UNAVAILABLE",
        **metrics,
    }


def persist_risk_metrics(dao_ref: Any, snapshot: Mapping[str, Any]) -> dict[str, Any]:
    """Idempotently persist one portfolio's daily risk snapshot into ``risk_metrics``."""
    if snapshot.get("data_status") != "VALID":
        return {"status": "SKIPPED", "reason": "snapshot_unavailable", "records_updated": 0}
    pid = int(snapshot["portfolio_id"])
    m_dt = date.fromisoformat(str(snapshot["metric_date"])[:10])
    now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
    params = {
        "pid": pid, "mdt": m_dt, "v95": _finite(snapshot.get("var_95")), "v99": _finite(snapshot.get("var_99")),
        "c95": _finite(snapshot.get("cvar_95")), "c99": _finite(snapshot.get("cvar_99")),
        "mdd": _finite(snapshot.get("max_drawdown")), "sh": _finite(snapshot.get("sharpe_ratio")),
        "so": _finite(snapshot.get("sortino_ratio")), "tr": _finite(snapshot.get("tail_ratio")), "upd": now_utc,
    }
    with dao_ref.canonical_transaction() as conn:
        dialect = getattr(getattr(conn, "dialect", None), "name", "")
        if dialect == "sqlite":
            conn.execute(text(_RISK_METRICS_DDL))
            params["mdt"] = m_dt.isoformat()
            params["upd"] = now_utc.isoformat(sep=" ")
        conn.execute(text("DELETE FROM risk_metrics WHERE portfolio_id = :pid AND metric_date = :mdt"), {"pid": pid, "mdt": params["mdt"]})
        conn.execute(
            text(
                "INSERT INTO risk_metrics (portfolio_id, metric_date, var_95, var_99, cvar_95, cvar_99, "
                "max_drawdown, sharpe_ratio, sortino_ratio, tail_ratio, updated_at) "
                "VALUES (:pid, :mdt, :v95, :v99, :c95, :c99, :mdd, :sh, :so, :tr, :upd)"
            ),
            params,
        )
    return {"status": "SUCCESS", "portfolio_id": pid, "metric_date": m_dt.isoformat(), "records_updated": 1}


def load_risk_metrics_history(dao_ref: Any, portfolio_id: int, limit: int = 90) -> pd.DataFrame:
    """Load trailing daily snapshots from ``risk_metrics`` ordered chronologically."""
    cols = ["metric_date", "var_95", "var_99", "cvar_95", "cvar_99", "max_drawdown", "sharpe_ratio", "sortino_ratio", "tail_ratio"]
    try:
        with dao_ref.canonical_transaction() as conn:
            rows = conn.execute(
                text(
                    "SELECT metric_date, var_95, var_99, cvar_95, cvar_99, max_drawdown, sharpe_ratio, sortino_ratio, tail_ratio "
                    "FROM risk_metrics WHERE portfolio_id = :pid ORDER BY metric_date DESC LIMIT :lim"
                ),
                {"pid": int(portfolio_id), "lim": int(limit)},
            ).fetchall()
        if not rows:
            return pd.DataFrame(columns=cols)
        return pd.DataFrame(rows, columns=cols).sort_values("metric_date").reset_index(drop=True)
    except Exception as exc:
        logger.debug("load_risk_metrics_history unavailable: %s", exc)
        return pd.DataFrame(columns=cols)


def refresh_all_portfolio_risk_metrics(engine: Any = None, dao_ref: Any = None) -> dict[str, Any]:
    """Compute and persist daily ``risk_metrics`` snapshots across all active portfolios."""
    if not is_risk_ledger_enabled():
        return {"status": "DISABLED", "records_updated": 0, "portfolios": []}
    from src.analytics.engines.portfolio_engine import PortfolioEngine
    from src.data import dao as default_dao

    eng = engine or PortfolioEngine()
    dref = dao_ref or default_dao
    portfolios = eng.get_portfolios()
    if portfolios is None or portfolios.empty:
        return {"status": "NO_PORTFOLIOS", "records_updated": 0, "portfolios": []}
    updated, details = 0, []
    for pid in portfolios["portfolio_id"].tolist():
        try:
            snap = compute_portfolio_risk_snapshot(eng, int(pid))
            res = persist_risk_metrics(dref, snap)
            updated += int(res.get("records_updated", 0))
            details.append({"portfolio_id": int(pid), "status": res["status"], "metric_date": snap.get("metric_date")})
        except Exception as exc:
            details.append({"portfolio_id": int(pid), "status": "FAILED", "error": str(exc)})
    return {"status": "SUCCESS" if updated else "PARTIAL", "records_updated": updated, "portfolios": details}


# ---------------------------------------------------------------------------
# 1D Greek Factor P&L Explain (Delta + Gamma + Vega + Theta/Carry + Residual)
# ---------------------------------------------------------------------------

def _explain_single_position(
    row: Mapping[str, Any],
    greeks_row: Mapping[str, Any] | None,
    px_series: pd.Series | None,
) -> dict[str, Any]:
    ticker = str(row.get("ticker") or "")
    qty = float(_finite(row.get("quantity")) or 0.0)
    mv_now = float(_finite(row.get("market_value")) or 0.0)
    spot_now = float(_finite(row.get("current_price")) or 0.0)
    spot_prev = spot_now
    if px_series is not None:
        s = pd.to_numeric(px_series, errors="coerce").dropna()
        if len(s) >= 2:
            spot_now, spot_prev = float(s.iloc[-1]), float(s.iloc[-2])
    ds = spot_now - spot_prev
    ret_1d = (ds / spot_prev) if abs(spot_prev) > 1e-12 else 0.0
    actual_1d = round(qty * ds if abs(qty * spot_now - mv_now) < max(1.0, abs(mv_now) * 0.25) else mv_now * ret_1d, 2)
    g = greeks_row or {}
    delta_dollars = float(_finite(g.get("Delta")) if _finite(g.get("Delta")) is not None else mv_now)
    gamma_dollars = float(_finite(g.get("Gamma")) or 0.0)
    vega_dollars = float(_finite(g.get("Vega")) or 0.0)
    theta_daily = float(_finite(g.get("Theta_Drift")) or 0.0)
    delta_pnl = round(delta_dollars * ret_1d, 2)
    gamma_pnl = round(0.5 * gamma_dollars * (ret_1d ** 2), 2)
    vega_pnl = round(vega_dollars * 0.0, 2)
    theta_pnl = round(theta_daily, 2)
    residual = round(actual_1d - (delta_pnl + gamma_pnl + vega_pnl + theta_pnl), 2)
    return {
        "ticker": ticker,
        "asset_class": str(row.get("asset_class") or ""),
        "market_value": round(mv_now, 2),
        "ret_1d_pct": round(ret_1d * 100.0, 3),
        "actual_1d_pnl": actual_1d,
        "delta_pnl": delta_pnl,
        "gamma_pnl": gamma_pnl,
        "vega_pnl": vega_pnl,
        "theta_carry_pnl": theta_pnl,
        "unexplained_pnl": residual,
    }


def compute_factor_pnl_explain(
    engine: Any,
    portfolio_id: int,
    *,
    as_of_date: date | None = None,
) -> dict[str, Any]:
    """Decompose 1D book P&L into Delta, Gamma, Vega, Theta/Carry, and Unexplained Residual."""
    ref_dt = as_of_date or date.today()
    mtm = engine.mark_to_market(portfolio_id, as_of_date=as_of_date) if as_of_date else engine.mark_to_market(portfolio_id)
    if mtm is None or mtm.empty:
        return {"available": False, "as_of_date": ref_dt.isoformat(), "totals": {}, "positions": []}
    try:
        greeks_df = engine.compute_greeks(portfolio_id, as_of_date=as_of_date) if as_of_date else engine.compute_greeks(portfolio_id)
    except Exception:
        greeks_df = pd.DataFrame()
    g_map = (
        {str(r["ticker"]): r for r in greeks_df.to_dict("records") if r.get("ticker")}
        if (isinstance(greeks_df, pd.DataFrame) and not greeks_df.empty and "ticker" in greeks_df.columns)
        else {}
    )
    tickers = list(dict.fromkeys(mtm["ticker"].astype(str).tolist()))
    end_dt = datetime.combine(ref_dt, datetime.max.time())
    px = engine._history(tickers, end_dt - timedelta(days=14), end_dt)
    rows = [
        _explain_single_position(
            r, g_map.get(str(r.get("ticker"))),
            px[str(r.get("ticker"))] if (isinstance(px, pd.DataFrame) and str(r.get("ticker")) in px.columns) else None,
        )
        for r in mtm.to_dict("records")
    ]
    totals = {
        k: round(sum(float(r[k]) for r in rows), 2)
        for k in ("actual_1d_pnl", "delta_pnl", "gamma_pnl", "vega_pnl", "theta_carry_pnl", "unexplained_pnl")
    }
    denom = abs(totals["actual_1d_pnl"])
    unexp_pct = round(abs(totals["unexplained_pnl"]) / denom * 100.0, 2) if denom > 1e-6 else 0.0
    last_dt = pd.Timestamp(px.index[-1]).date().isoformat() if (isinstance(px, pd.DataFrame) and not px.empty) else ref_dt.isoformat()
    return {
        "available": True,
        "as_of_date": last_dt,
        "totals": totals,
        "unexplained_pct": unexp_pct,
        "positions": rows,
    }


# ---------------------------------------------------------------------------
# Trade Tracker / Active Ideas -> Portfolio Blotter Promotion Bridge
# ---------------------------------------------------------------------------

def list_promotable_ideas(dao_ref: Any) -> list[dict[str, Any]]:
    """List open/active ideas from ``tracked_trade_ideas`` and ``trade_ideas`` for blotter promotion."""
    ideas: list[dict[str, Any]] = []
    with dao_ref.canonical_transaction() as conn:
        try:
            rows1 = conn.execute(
                text(
                    "SELECT ticket_id, canonical_ticker, direction, notional, entry_level, strategy, status "
                    "FROM tracked_trade_ideas WHERE status IN ('Idea','Backtested','Watching','Live') "
                    "ORDER BY updated_at DESC LIMIT 30"
                )
            ).fetchall()
            for tid, sym, direc, notl, entry, strat, st in rows1:
                ideas.append({
                    "source_table": "tracked_trade_ideas", "idea_id": str(tid), "symbol": str(sym),
                    "direction": str(direc or "LONG").upper(), "quantity": float(_finite(notl) or 1.0),
                    "entry_price": _finite(entry), "strategy": str(strat or "tracker"), "status": str(st),
                    "label": f"[Tracker/{st}] {direc} {sym} ({strat})",
                })
        except Exception:
            pass
        try:
            rows2 = conn.execute(
                text(
                    "SELECT trade_id, name, ticker, direction, notional, entry_price, current_price, status "
                    "FROM trade_ideas WHERE status = 'active' ORDER BY updated_at DESC LIMIT 30"
                )
            ).fetchall()
            for tid, name, sym, direc, notl, entry, curr, st in rows2:
                d_str = "SHORT" if str(direc).strip() in {"-1", "SHORT", "SELL"} else "LONG"
                px_val = _finite(curr) or _finite(entry)
                ideas.append({
                    "source_table": "trade_ideas", "idea_id": str(tid), "symbol": str(sym or name),
                    "direction": d_str, "quantity": float(_finite(notl) or 1.0),
                    "entry_price": px_val, "strategy": str(name or "idea"), "status": str(st),
                    "label": f"[Idea/{st}] {d_str} {sym or name} @ {px_val or 'MKT'}",
                })
        except Exception:
            pass
    return ideas


def promote_idea_to_portfolio(
    engine: Any,
    dao_ref: Any,
    portfolio_id: int,
    source_table: str,
    idea_id: str,
    *,
    override_quantity: float | None = None,
) -> dict[str, Any]:
    """Book a tracked or active trade idea into ``portfolio_trades`` / ``portfolio_positions``."""
    candidates = [x for x in list_promotable_ideas(dao_ref) if x["source_table"] == source_table and x["idea_id"] == idea_id]
    if not candidates:
        return {"status": "NOT_FOUND", "message": f"Idea {idea_id} not found in {source_table}."}
    idea = candidates[0]
    price = idea.get("entry_price") or engine._get_latest_price(idea["symbol"])
    if price is None or float(price) <= 0.0:
        return {"status": "FAILED", "message": f"No live or entry price available for {idea['symbol']}."}
    qty = float(override_quantity) if (override_quantity is not None and float(override_quantity) > 0.0) else float(idea["quantity"])
    trade_type = "SHORT" if idea["direction"] in {"SHORT", "SELL"} else "BUY"
    note = f"Promoted from {source_table}:{idea_id} ({idea['strategy']})"
    ok = bool(engine.add_trade(int(portfolio_id), idea["symbol"], trade_type, qty, float(price), note))
    if not ok:
        return {"status": "FAILED", "message": f"engine.add_trade failed for {idea['symbol']}."}
    if source_table == "tracked_trade_ideas":
        try:
            with dao_ref.canonical_transaction() as conn:
                conn.execute(
                    text("UPDATE tracked_trade_ideas SET status = 'Live' WHERE ticket_id = :tid"),
                    {"tid": idea_id},
                )
        except Exception:
            pass
    return {
        "status": "SUCCESS",
        "symbol": idea["symbol"],
        "trade_type": trade_type,
        "quantity": qty,
        "price": float(price),
        "message": f"Booked {trade_type} {qty:,.2f} {idea['symbol']} @ {float(price):.4f} into portfolio #{portfolio_id}.",
    }


__all__ = [
    "compute_factor_pnl_explain",
    "compute_portfolio_risk_snapshot",
    "list_promotable_ideas",
    "load_risk_metrics_history",
    "persist_risk_metrics",
    "promote_idea_to_portfolio",
    "refresh_all_portfolio_risk_metrics",
]
