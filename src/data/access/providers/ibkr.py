# -*- coding: utf-8 -*-
"""Read-Only Interactive Brokers (TWS / IB Gateway) Futures & Options Provider.

Provides governed, strictly read-only ingestion for the 5 major liquid macro
futures & options-on-futures (``FOP``) markets:
  - ``ES1`` (CME ``ES``, E-Mini S&P 500, mult=50, CFTC ``13874A``)
  - ``NQ1`` (CME ``NQ``, E-Mini Nasdaq-100, mult=20, CFTC ``209742``)
  - ``TY1`` (CBOT ``ZN``, 10Y US Treasury Note, mult=1000, CFTC ``043602``)
  - ``FV1`` (CBOT ``ZF``, 5Y US Treasury Note, mult=1000, CFTC ``044601``)
  - ``TU1`` (CBOT ``ZT``, 2Y US Treasury Note, mult=2000, CFTC ``042601``)

Design principles:
  - Strictly ``readonly=True`` — never submits, modifies, or cancels orders.
  - Respects IBKR's 100 concurrent market-data lines cap by batching FOP
    requests in chunks of ``<= 45`` contracts and cancelling immediately.
  - Strictly Zero-Mock: missing Open Interest stays ``NULL`` (never fabricated).
    When ``modelGreeks`` is absent on frozen/delayed feeds but a valid option
    settlement ``close`` price exists, exact Black-76 IV/Delta/Gamma are solved
    deterministically from ``(F, K, T, r, option_close)``.
"""
from __future__ import annotations

import datetime as dt
import logging
import math
import os
import socket
import threading
from typing import Any, Dict, List, Optional, Sequence, Tuple

from scipy.optimize import brentq
from scipy.special import ndtr
from sqlalchemy import text

from src.data import dao

logger = logging.getLogger(__name__)

_IBKR_LOCK = threading.Lock()
_DEFAULT_PORTS: Tuple[int, ...] = (7496, 7497, 4001, 4002)

FUTURES_SPECS: Dict[str, Dict[str, Any]] = {
    "ES1": {
        "market_key": "ES1",
        "label": "E-Mini S&P 500",
        "ib_symbol": "ES",
        "exchange": "CME",
        "fop_trading_class": "ES",
        "multiplier": 50.0,
        "asset_class": "equity_index",
        "cot_code": "13874A",
        "bbg_symbol": "ES1 Index",
        "mod_duration": None,
        "strike_window_pct": 0.08,
    },
    "NQ1": {
        "market_key": "NQ1",
        "label": "E-Mini Nasdaq-100",
        "ib_symbol": "NQ",
        "exchange": "CME",
        "fop_trading_class": "NQ",
        "multiplier": 20.0,
        "asset_class": "equity_index",
        "cot_code": "209742",
        "bbg_symbol": "NQ1 Index",
        "mod_duration": None,
        "strike_window_pct": 0.08,
    },
    "TY1": {
        "market_key": "TY1",
        "label": "10Y US Treasury Note",
        "ib_symbol": "ZN",
        "exchange": "CBOT",
        "fop_trading_class": "OZN",
        "multiplier": 1000.0,
        "asset_class": "rates",
        "cot_code": "043602",
        "bbg_symbol": "TY1 Comdty",
        "mod_duration": 6.5,
        "strike_window_pct": 0.04,
    },
    "FV1": {
        "market_key": "FV1",
        "label": "5Y US Treasury Note",
        "ib_symbol": "ZF",
        "exchange": "CBOT",
        "fop_trading_class": "OZF",
        "multiplier": 1000.0,
        "asset_class": "rates",
        "cot_code": "044601",
        "bbg_symbol": "FV1 Comdty",
        "mod_duration": 4.2,
        "strike_window_pct": 0.03,
    },
    "TU1": {
        "market_key": "TU1",
        "label": "2Y US Treasury Note",
        "ib_symbol": "ZT",
        "exchange": "CBOT",
        "fop_trading_class": "OZT",
        "multiplier": 2000.0,
        "asset_class": "rates",
        "cot_code": "042601",
        "bbg_symbol": "TU1 Comdty",
        "mod_duration": 1.85,
        "strike_window_pct": 0.02,
    },
}


# ---------------------------------------------------------------------------
# MariaDB DDL (Idempotent)
# ---------------------------------------------------------------------------


def ensure_ibkr_futures_tables(data_access=None) -> None:
    """Create ``futures_daily_oi`` and ``futures_options_chain_eod`` if absent."""
    da = data_access or dao
    ddl_oi = """
        CREATE TABLE IF NOT EXISTS futures_daily_oi (
            trade_date DATE NOT NULL,
            market_key VARCHAR(16) NOT NULL,
            ib_symbol VARCHAR(16) NOT NULL,
            local_symbol VARCHAR(32) NULL,
            expiry_date DATE NULL,
            open_price DOUBLE NULL,
            high_price DOUBLE NULL,
            low_price DOUBLE NULL,
            close_price DOUBLE NOT NULL,
            volume DOUBLE NULL,
            open_interest DOUBLE NULL,
            source VARCHAR(32) NOT NULL DEFAULT 'ibkr_tws',
            updated_at DATETIME NOT NULL,
            PRIMARY KEY (trade_date, market_key),
            KEY idx_fut_oi_mkt_dt (market_key, trade_date)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """
    ddl_opt = """
        CREATE TABLE IF NOT EXISTS futures_options_chain_eod (
            as_of_date DATE NOT NULL,
            market_key VARCHAR(16) NOT NULL,
            ib_symbol VARCHAR(16) NOT NULL,
            trading_class VARCHAR(16) NULL,
            local_symbol VARCHAR(32) NOT NULL,
            expiry_date DATE NOT NULL,
            strike DOUBLE NOT NULL,
            right_cp CHAR(1) NOT NULL,
            multiplier DOUBLE NOT NULL,
            underlying_price DOUBLE NULL,
            option_close DOUBLE NULL,
            bid DOUBLE NULL,
            ask DOUBLE NULL,
            open_interest DOUBLE NULL,
            iv DOUBLE NULL,
            delta DOUBLE NULL,
            gamma DOUBLE NULL,
            source VARCHAR(32) NOT NULL DEFAULT 'ibkr_tws',
            updated_at DATETIME NOT NULL,
            PRIMARY KEY (as_of_date, market_key, expiry_date, strike, right_cp),
            KEY idx_fop_mkt_dt (market_key, as_of_date)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """
    with da.canonical_transaction() as conn:
        conn.execute(text(ddl_oi))
        conn.execute(text(ddl_opt))


# ---------------------------------------------------------------------------
# Deterministic Black-76 Helpers (for frozen-feed fallback IV/Gamma)
# ---------------------------------------------------------------------------


def _norm_pdf(x: float) -> float:
    return math.exp(-0.5 * x * x) / math.sqrt(2.0 * math.pi)


def black76_price_greeks(
    F: float,
    K: float,
    T: float,
    r: float,
    sigma: float,
    is_call: bool,
) -> Tuple[float, float, float]:
    """Return exact Black-76 ``(price, delta, gamma)`` per unit underlying."""
    t_eff = max(float(T), 1.0 / 365.0)
    vol = max(float(sigma), 1e-5)
    sqrt_t = math.sqrt(t_eff)
    st = vol * sqrt_t
    df = math.exp(-float(r) * t_eff)
    d1 = (math.log(F / K) + 0.5 * vol * vol * t_eff) / st
    d2 = d1 - st
    if is_call:
        px = df * (F * float(ndtr(d1)) - K * float(ndtr(d2)))
        delta = df * float(ndtr(d1))
    else:
        px = df * (K * float(ndtr(-d2)) - F * float(ndtr(-d1)))
        delta = -df * float(ndtr(-d1))
    gamma = df * _norm_pdf(d1) / (F * st)
    return px, delta, gamma


def solve_black76_iv(
    price: float,
    F: float,
    K: float,
    T: float,
    r: float,
    is_call: bool,
) -> Optional[float]:
    """Invert Black-76 option price to annualized decimal IV (returns None if out of bounds)."""
    if not (price and F and K and T and price > 0 and F > 0 and K > 0 and T > 0):
        return None
    df = math.exp(-float(r) * float(T))
    intrinsic = df * (max(F - K, 0.0) if is_call else max(K - F, 0.0))
    if price <= intrinsic + 1e-8:
        return None
    try:
        def _obj(sig: float) -> float:
            p, _, _ = black76_price_greeks(F, K, T, r, sig, is_call)
            return p - price

        lo, hi = 0.002, 2.50
        if _obj(lo) * _obj(hi) > 0:
            return None
        iv = float(brentq(_obj, lo, hi, xtol=1e-6, maxiter=60))
        return iv if math.isfinite(iv) and iv > 0 else None
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Connection Helpers
# ---------------------------------------------------------------------------


def detect_ibkr_endpoint(
    host: Optional[str] = None,
    port: Optional[int] = None,
) -> Tuple[str, Optional[int]]:
    """Resolve IBKR host/port from env vars or probe standard localhost TWS/Gateway ports."""
    h = (host or os.environ.get("IBKR_HOST") or "127.0.0.1").strip()
    env_p = os.environ.get("IBKR_PORT")
    candidates: List[int] = []
    if port is not None:
        candidates.append(int(port))
    elif env_p and env_p.strip().isdigit():
        candidates.append(int(env_p.strip()))
    for p in _DEFAULT_PORTS:
        if p not in candidates:
            candidates.append(p)

    for p in candidates:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(0.6)
        try:
            if s.connect_ex((h, p)) == 0:
                return h, p
        finally:
            s.close()
    return h, None


def _connect_readonly(
    host: Optional[str] = None,
    port: Optional[int] = None,
    client_id: int = 21,
    timeout: float = 8.0,
):
    """Open a strictly read-only ``ib_async.IB`` connection."""
    import asyncio
    from ib_async import IB

    try:
        asyncio.get_event_loop()
    except RuntimeError:
        asyncio.set_event_loop(asyncio.new_event_loop())

    h, p = detect_ibkr_endpoint(host=host, port=port)
    if p is None:
        raise ConnectionError(
            f"IBKR TWS / IB Gateway is not reachable on {h} (checked ports {_DEFAULT_PORTS}). "
            "Ensure TWS is running with API Socket enabled."
        )
    ib = IB()
    ib.connect(h, p, clientId=int(client_id), timeout=timeout, readonly=True)
    # Type 4 = Delayed-Frozen (auto-uses Live if subscribed & open, else Frozen/Delayed)
    ib.reqMarketDataType(4)
    return ib, h, p


def _safe_float(val: Any) -> Optional[float]:
    if val is None:
        return None
    try:
        f = float(val)
        return f if (math.isfinite(f) and f != -1.0) else None
    except (TypeError, ValueError):
        return None


def _parse_yyyymmdd(s: str) -> Optional[dt.date]:
    raw = str(s or "").strip()
    if len(raw) >= 8 and raw[:8].isdigit():
        return dt.date(int(raw[:4]), int(raw[4:6]), int(raw[6:8]))
    return None


def _resolve_active_front_future(ib, spec: Dict[str, Any], roll_days: int = 15):
    """Select the liquid active front-month Future (expiry >= today + roll_days)."""
    from ib_async import Future

    details = ib.reqContractDetails(
        Future(symbol=spec["ib_symbol"], exchange=spec["exchange"], currency="USD")
    )
    if not details:
        return None
    cands = sorted(details, key=lambda d: d.contract.lastTradeDateOrContractMonth)
    cutoff = (dt.date.today() + dt.timedelta(days=int(roll_days))).strftime("%Y%m%d")
    active = [d for d in cands if d.contract.lastTradeDateOrContractMonth >= cutoff]
    return (active[0] if active else cands[-1]).contract


# ---------------------------------------------------------------------------
# Public Read-Only Ingestion & Live Quote Functions
# ---------------------------------------------------------------------------


def fetch_live_futures_quotes(
    markets: Sequence[str] = ("ES1", "NQ1", "TY1", "FV1", "TU1"),
    *,
    host: Optional[str] = None,
    port: Optional[int] = None,
    client_id: int = 23,
) -> Dict[str, Dict[str, Any]]:
    """Lightweight 5-line quote poll returning live/frozen spot, vol, and futures OI."""
    with _IBKR_LOCK:
        ib, h, p = _connect_readonly(host=host, port=port, client_id=client_id)
        try:
            resolved: Dict[str, Any] = {}
            for mk in markets:
                spec = FUTURES_SPECS.get(mk.upper())
                if not spec:
                    continue
                fut = _resolve_active_front_future(ib, spec)
                if fut is not None:
                    resolved[mk.upper()] = fut

            ticks = {
                mk: ib.reqMktData(fut, genericTickList="588", snapshot=False)
                for mk, fut in resolved.items()
            }
            ib.sleep(2.5)
            out: Dict[str, Dict[str, Any]] = {}
            for mk, t in ticks.items():
                spot = _safe_float(t.last) or _safe_float(t.close) or _safe_float(t.marketPrice())
                out[mk] = {
                    "market_key": mk,
                    "local_symbol": t.contract.localSymbol,
                    "expiry": t.contract.lastTradeDateOrContractMonth,
                    "spot": spot,
                    "close": _safe_float(t.close),
                    "bid": _safe_float(t.bid),
                    "ask": _safe_float(t.ask),
                    "volume": _safe_float(t.volume),
                    "futures_oi": _safe_float(t.futuresOpenInterest),
                    "endpoint": f"{h}:{p}",
                }
                ib.cancelMktData(t.contract)
            return out
        finally:
            ib.disconnect()


def sync_futures_oi_and_history(
    markets: Sequence[str] = ("ES1", "NQ1", "TY1", "FV1", "TU1"),
    *,
    duration_str: str = "90 D",
    host: Optional[str] = None,
    port: Optional[int] = None,
    client_id: int = 21,
    data_access=None,
) -> Dict[str, Any]:
    """Pull daily OHLCV history + current Futures OI (`tick 588`) from TWS into MariaDB."""
    da = data_access or dao
    ensure_ibkr_futures_tables(da)
    now_utc = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    summary: Dict[str, Any] = {"markets": {}, "rows_oi": 0, "rows_daily_prices": 0}

    with _IBKR_LOCK:
        ib, h, p = _connect_readonly(host=host, port=port, client_id=client_id)
        summary["endpoint"] = f"{h}:{p}"
        try:
            resolved: Dict[str, Any] = {}
            for mk in markets:
                spec = FUTURES_SPECS.get(mk.upper())
                if not spec:
                    continue
                fut = _resolve_active_front_future(ib, spec)
                if fut is not None:
                    resolved[mk.upper()] = fut

            # 1. Request current quotes + Futures OI (tick 588) for all 5 contracts simultaneously
            f_ticks = {
                mk: ib.reqMktData(fut, genericTickList="588", snapshot=False)
                for mk, fut in resolved.items()
            }
            ib.sleep(3.0)
            live_snap: Dict[str, Dict[str, Any]] = {}
            for mk, t in f_ticks.items():
                live_snap[mk] = {
                    "spot": _safe_float(t.last) or _safe_float(t.close),
                    "close": _safe_float(t.close),
                    "volume": _safe_float(t.volume),
                    "oi": _safe_float(t.futuresOpenInterest),
                }
                ib.cancelMktData(t.contract)

            # 2. Pull daily historical bars & upsert into futures_daily_oi + daily_prices
            oi_rows: List[Dict[str, Any]] = []
            dp_rows: List[Dict[str, Any]] = []
            for mk, fut in resolved.items():
                spec = FUTURES_SPECS[mk]
                exp_dt = _parse_yyyymmdd(fut.lastTradeDateOrContractMonth)
                bars = ib.reqHistoricalData(
                    fut,
                    endDateTime="",
                    durationStr=duration_str,
                    barSizeSetting="1 day",
                    whatToShow="TRADES",
                    useRTH=False,
                )
                snap = live_snap.get(mk, {})
                latest_bar_date: Optional[dt.date] = None
                for i, b in enumerate(bars or []):
                    b_dt = b.date if isinstance(b.date, dt.date) else _parse_yyyymmdd(str(b.date))
                    if b_dt is None:
                        continue
                    is_last = i == len(bars) - 1
                    latest_bar_date = b_dt
                    oi_val = snap.get("oi") if is_last else None
                    oi_rows.append({
                        "trade_date": b_dt,
                        "market_key": mk,
                        "ib_symbol": spec["ib_symbol"],
                        "local_symbol": fut.localSymbol,
                        "expiry_date": exp_dt,
                        "open_price": _safe_float(b.open),
                        "high_price": _safe_float(b.high),
                        "low_price": _safe_float(b.low),
                        "close_price": float(b.close),
                        "volume": _safe_float(b.volume),
                        "open_interest": oi_val,
                        "source": "ibkr_tws",
                        "updated_at": now_utc,
                    })
                    dp_rows.append({
                        "symbol": spec["bbg_symbol"],
                        "trade_date": b_dt,
                        "open_price": _safe_float(b.open),
                        "high_price": _safe_float(b.high),
                        "low_price": _safe_float(b.low),
                        "close_price": float(b.close),
                        "volume": _safe_float(b.volume),
                        "available_at": now_utc,
                    })

                summary["markets"][mk] = {
                    "local_symbol": fut.localSymbol,
                    "bars": len(bars or []),
                    "latest_date": latest_bar_date.isoformat() if latest_bar_date else None,
                    "spot": snap.get("spot"),
                    "futures_oi": snap.get("oi"),
                }

            if oi_rows:
                sql_oi = text("""
                    INSERT INTO futures_daily_oi (
                        trade_date, market_key, ib_symbol, local_symbol, expiry_date,
                        open_price, high_price, low_price, close_price, volume,
                        open_interest, source, updated_at
                    ) VALUES (
                        :trade_date, :market_key, :ib_symbol, :local_symbol, :expiry_date,
                        :open_price, :high_price, :low_price, :close_price, :volume,
                        :open_interest, :source, :updated_at
                    )
                    ON DUPLICATE KEY UPDATE
                        local_symbol = VALUES(local_symbol),
                        expiry_date = VALUES(expiry_date),
                        open_price = VALUES(open_price),
                        high_price = VALUES(high_price),
                        low_price = VALUES(low_price),
                        close_price = VALUES(close_price),
                        volume = VALUES(volume),
                        open_interest = COALESCE(VALUES(open_interest), open_interest),
                        source = VALUES(source),
                        updated_at = VALUES(updated_at)
                """)
                sql_dp = text("""
                    INSERT INTO daily_prices (
                        symbol, trade_date, open_price, high_price, low_price,
                        close_price, volume, available_at
                    ) VALUES (
                        :symbol, :trade_date, :open_price, :high_price, :low_price,
                        :close_price, :volume, :available_at
                    )
                    ON DUPLICATE KEY UPDATE
                        open_price = COALESCE(VALUES(open_price), open_price),
                        high_price = COALESCE(VALUES(high_price), high_price),
                        low_price = COALESCE(VALUES(low_price), low_price),
                        close_price = VALUES(close_price),
                        volume = COALESCE(VALUES(volume), volume),
                        available_at = COALESCE(available_at, VALUES(available_at))
                """)
                with da.canonical_transaction() as conn:
                    conn.execute(sql_oi, oi_rows)
                    conn.execute(sql_dp, dp_rows)
                summary["rows_oi"] = len(oi_rows)
                summary["rows_daily_prices"] = len(dp_rows)
        finally:
            ib.disconnect()

    return summary


def sync_futures_options_chains(
    markets: Sequence[str] = ("ES1", "NQ1", "TY1", "FV1", "TU1"),
    *,
    max_expiries: int = 2,
    strikes_around_atm: int = 14,
    batch_size: int = 44,
    wait_sec: float = 3.8,
    risk_free_rate: float = 0.042,
    host: Optional[str] = None,
    port: Optional[int] = None,
    client_id: int = 22,
    data_access=None,
) -> Dict[str, Any]:
    """Snapshot near-ATM FOP option chains (OI, Close, IV, Delta, Gamma) from TWS into MariaDB."""
    from ib_async import FuturesOption

    da = data_access or dao
    ensure_ibkr_futures_tables(da)
    as_of = dt.date.today()
    now_utc = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    summary: Dict[str, Any] = {"as_of_date": as_of.isoformat(), "markets": {}, "total_rows": 0}

    with _IBKR_LOCK:
        ib, h, p = _connect_readonly(host=host, port=port, client_id=client_id)
        summary["endpoint"] = f"{h}:{p}"
        try:
            all_rows: List[Dict[str, Any]] = []
            today_s = as_of.strftime("%Y%m%d")

            for mk_raw in markets:
                mk = mk_raw.upper()
                spec = FUTURES_SPECS.get(mk)
                if not spec:
                    continue
                fut = _resolve_active_front_future(ib, spec)
                if fut is None:
                    summary["markets"][mk] = {"status": "UNAVAILABLE", "rows": 0, "oi_rows": 0}
                    continue

                # Get current underlying spot
                ft = ib.reqMktData(fut, genericTickList="", snapshot=False)
                ib.sleep(1.5)
                spot = _safe_float(ft.last) or _safe_float(ft.close) or _safe_float(ft.marketPrice())
                ib.cancelMktData(fut)
                if spot is None or spot <= 0:
                    bars = ib.reqHistoricalData(
                        fut, endDateTime="", durationStr="3 D", barSizeSetting="1 day",
                        whatToShow="TRADES", useRTH=False,
                    )
                    spot = float(bars[-1].close) if bars else None
                if spot is None or spot <= 0:
                    summary["markets"][mk] = {"status": "UNAVAILABLE", "rows": 0, "oi_rows": 0}
                    continue

                chains = ib.reqSecDefOptParams(fut.symbol, fut.exchange, "FUT", fut.conId)
                if not chains:
                    summary["markets"][mk] = {"status": "UNAVAILABLE", "rows": 0, "oi_rows": 0}
                    continue

                pref_tc = spec["fop_trading_class"]
                best_ch = next(
                    (c for c in chains if c.tradingClass == pref_tc and any(e >= today_s for e in c.expirations)),
                    None,
                )
                if best_ch is None:
                    best_ch = max(chains, key=lambda c: len(c.strikes))

                exps = sorted(e for e in best_ch.expirations if e >= today_s)[: int(max_expiries)]
                mkt_contracts: List[Any] = []
                for exp_s in exps:
                    fop_det = ib.reqContractDetails(
                        FuturesOption(
                            symbol=spec["ib_symbol"],
                            lastTradeDateOrContractMonth=exp_s,
                            exchange=spec["exchange"],
                            currency="USD",
                            tradingClass=best_ch.tradingClass,
                        )
                    )
                    valid_c = [d.contract for d in fop_det if d.contract.conId]
                    uniq_k = sorted({float(c.strike) for c in valid_c}, key=lambda k: abs(k - spot))[: int(strikes_around_atm)]
                    chosen_k = set(uniq_k)
                    mkt_contracts.extend([c for c in valid_c if float(c.strike) in chosen_k])

                mkt_rows = 0
                mkt_oi_rows = 0
                # Batch in chunks <= batch_size to respect IBKR 100-line cap
                for start_i in range(0, len(mkt_contracts), int(batch_size)):
                    chunk = mkt_contracts[start_i : start_i + int(batch_size)]
                    oticks = [ib.reqMktData(c, genericTickList="101", snapshot=False) for c in chunk]
                    ib.sleep(float(wait_sec))

                    for ot in oticks:
                        c = ot.contract
                        exp_d = _parse_yyyymmdd(c.lastTradeDateOrContractMonth)
                        if exp_d is None:
                            ib.cancelMktData(c)
                            continue
                        is_call = str(c.right).upper() == "C"
                        raw_oi = _safe_float(ot.callOpenInterest if is_call else ot.putOpenInterest)
                        if raw_oi is not None and raw_oi < 0:
                            raw_oi = None

                        opt_close = _safe_float(ot.close)
                        bid = _safe_float(ot.bid)
                        ask = _safe_float(ot.ask)
                        mg = ot.modelGreeks or ot.lastGreeks or ot.bidGreeks or ot.askGreeks
                        iv = _safe_float(getattr(mg, "impliedVol", None))
                        delta = _safe_float(getattr(mg, "delta", None))
                        gamma = _safe_float(getattr(mg, "gamma", None))

                        # Deterministic Black-76 IV/Gamma fallback from settlement close if modelGreeks absent
                        tau_y = max((exp_d - as_of).days / 365.0, 1.0 / 365.0)
                        if (iv is None or gamma is None) and opt_close is not None and opt_close > 0:
                            ref_px = (0.5 * (bid + ask)) if (bid and ask and bid > 0 and ask > 0) else opt_close
                            iv_solved = iv if (iv and iv > 0) else solve_black76_iv(
                                ref_px, spot, float(c.strike), tau_y, risk_free_rate, is_call
                            )
                            if iv_solved is not None and iv_solved > 0:
                                _, d_calc, g_calc = black76_price_greeks(
                                    spot, float(c.strike), tau_y, risk_free_rate, iv_solved, is_call
                                )
                                iv = iv_solved
                                delta = delta if delta is not None else d_calc
                                gamma = gamma if gamma is not None else g_calc

                        all_rows.append({
                            "as_of_date": as_of,
                            "market_key": mk,
                            "ib_symbol": spec["ib_symbol"],
                            "trading_class": c.tradingClass or best_ch.tradingClass,
                            "local_symbol": c.localSymbol or f"{spec['ib_symbol']}_{exp_d}_{c.strike}_{c.right}",
                            "expiry_date": exp_d,
                            "strike": float(c.strike),
                            "right_cp": "C" if is_call else "P",
                            "multiplier": float(c.multiplier or spec["multiplier"]),
                            "underlying_price": float(spot),
                            "option_close": opt_close,
                            "bid": bid,
                            "ask": ask,
                            "open_interest": raw_oi,
                            "iv": iv,
                            "delta": delta,
                            "gamma": gamma,
                            "source": "ibkr_tws",
                            "updated_at": now_utc,
                        })
                        mkt_rows += 1
                        if raw_oi is not None and raw_oi > 0:
                            mkt_oi_rows += 1
                        ib.cancelMktData(c)

                summary["markets"][mk] = {
                    "status": "VALID" if mkt_rows > 0 else "UNAVAILABLE",
                    "spot": spot,
                    "expiries": exps,
                    "rows": mkt_rows,
                    "oi_rows": mkt_oi_rows,
                }

            if all_rows:
                sql_opt = text("""
                    INSERT INTO futures_options_chain_eod (
                        as_of_date, market_key, ib_symbol, trading_class, local_symbol,
                        expiry_date, strike, right_cp, multiplier, underlying_price,
                        option_close, bid, ask, open_interest, iv, delta, gamma,
                        source, updated_at
                    ) VALUES (
                        :as_of_date, :market_key, :ib_symbol, :trading_class, :local_symbol,
                        :expiry_date, :strike, :right_cp, :multiplier, :underlying_price,
                        :option_close, :bid, :ask, :open_interest, :iv, :delta, :gamma,
                        :source, :updated_at
                    )
                    ON DUPLICATE KEY UPDATE
                        local_symbol = VALUES(local_symbol),
                        underlying_price = VALUES(underlying_price),
                        option_close = COALESCE(VALUES(option_close), option_close),
                        bid = COALESCE(VALUES(bid), bid),
                        ask = COALESCE(VALUES(ask), ask),
                        open_interest = COALESCE(VALUES(open_interest), open_interest),
                        iv = COALESCE(VALUES(iv), iv),
                        delta = COALESCE(VALUES(delta), delta),
                        gamma = COALESCE(VALUES(gamma), gamma),
                        source = VALUES(source),
                        updated_at = VALUES(updated_at)
                """)
                with da.canonical_transaction() as conn:
                    conn.execute(sql_opt, all_rows)
                summary["total_rows"] = len(all_rows)
        finally:
            ib.disconnect()

    return summary


def refresh_all_ibkr_gamma_and_oi(
    markets: Sequence[str] = ("ES1", "NQ1", "TY1", "FV1", "TU1"),
    *,
    host: Optional[str] = None,
    port: Optional[int] = None,
    data_access=None,
) -> Dict[str, Any]:
    """Convenience full sync: daily futures OHLCV + OI + near-ATM FOP option chains."""
    oi_res = sync_futures_oi_and_history(markets=markets, host=host, port=port, data_access=data_access)
    opt_res = sync_futures_options_chains(markets=markets, host=host, port=port, data_access=data_access)
    return {"futures_oi": oi_res, "options_chains": opt_res}
