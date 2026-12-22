"""Sandboxed LSE Data 3.0 Option Chain Backup Adapter for Pikachu UnifiedDAO.

Strictly backup-only: stores US equity/index option chains in an isolated table
(``lse_options_chain_backup``) and never writes to ``daily_prices``, ``vol_surfaces``,
or core canonical market tables.

Protocol: ``GET https://download.londonstrategicedge.com/v3/options/chain``
Auth: ``X-API-Key`` header from ``LSE_API_KEY`` or ``LSE_DATA_API_KEY`` env var.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
import logging
import math
import os
from pathlib import Path
import re
import threading
import time
from typing import Any, Mapping, Sequence
import uuid

import certifi
import numpy as np
import pandas as pd
import requests
from sqlalchemy import text
from sqlalchemy.engine import Engine

from ..types import DataStatus, RefreshJobResult
from ._base import (
    publish_notification,
    record_dataset_version,
    safe_float,
    safe_int,
    upsert_rows,
    write_raw_parquet,
)

logger = logging.getLogger(__name__)

LSE_V3_BASE_URL = "https://download.londonstrategicedge.com"
LSE_OPTIONS_CHAIN_ENDPOINT = f"{LSE_V3_BASE_URL}/v3/options/chain"
LSE_OPTIONS_DEFAULT_UNDERLYINGS: tuple[str, ...] = (
    "SPY",
    "QQQ",
    "IWM",
    "SPX",
    "AAPL",
    "NVDA",
    "MSFT",
)

# Rate-limit guard respecting LSE free tier (60 req/min, 1 concurrent connection)
_LSE_REQ_LOCK = threading.Lock()
_LSE_LAST_CALL_MONO: float = 0.0
_LSE_MIN_INTERVAL_SEC: float = 1.1


def resolve_lse_api_key(explicit_key: str | None = None) -> str | None:
    """Resolve LSE Data 3.0 API key from argument or environment (never hardcoded)."""
    if explicit_key and str(explicit_key).strip():
        return str(explicit_key).strip()
    for env_name in ("LSE_API_KEY", "LSE_DATA_API_KEY"):
        val = os.getenv(env_name)
        if val and val.strip():
            return val.strip()
    return None


def normalize_option_underlying(symbol: str) -> str:
    """Map Bloomberg/DAO equity or index tickers (e.g. ``SPX Index``, ``AAPL US Equity``) to LSE root."""
    s = str(symbol or "").strip().upper()
    if not s:
        return ""
    # Strip trailing Bloomberg yellow-key / exchange suffixes
    s = re.sub(r"\s+(?:US\s+)?(?:EQUITY|INDEX|CURNCY|COMDTY)$", "", s).strip()
    s = s.split()[0] if s else ""
    s = re.sub(r"[^A-Z0-9.]", "", s)
    return s[:6]


def ensure_lse_options_tables(engine: Engine) -> None:
    """Idempotently create the isolated ``lse_options_chain_backup`` table."""
    ddl = """
    CREATE TABLE IF NOT EXISTS lse_options_chain_backup (
        as_of_date DATE NOT NULL,
        underlying VARCHAR(16) NOT NULL,
        contract_ticker VARCHAR(40) NOT NULL,
        contract_type VARCHAR(8) NOT NULL,
        expiry_date DATE NOT NULL,
        strike DOUBLE PRECISION NOT NULL,
        dte INTEGER NULL,
        underlying_price DOUBLE PRECISION NULL,
        last_price DOUBLE PRECISION NULL,
        iv DOUBLE PRECISION NULL,
        delta DOUBLE PRECISION NULL,
        gamma DOUBLE PRECISION NULL,
        theta DOUBLE PRECISION NULL,
        vega DOUBLE PRECISION NULL,
        volume_today INTEGER NULL,
        premium_today DOUBLE PRECISION NULL,
        greeks_as_of VARCHAR(40) NULL,
        last_trade_at VARCHAR(40) NULL,
        source VARCHAR(32) NOT NULL,
        dataset_version VARCHAR(64) NOT NULL,
        ingested_at VARCHAR(32) NOT NULL,
        PRIMARY KEY (as_of_date, underlying, contract_ticker)
    )
    """
    with engine.begin() as conn:
        conn.execute(text(ddl))


def _throttle_lse_request() -> None:
    global _LSE_LAST_CALL_MONO
    with _LSE_REQ_LOCK:
        elapsed = time.monotonic() - _LSE_LAST_CALL_MONO
        if elapsed < _LSE_MIN_INTERVAL_SEC:
            time.sleep(_LSE_MIN_INTERVAL_SEC - elapsed)
        _LSE_LAST_CALL_MONO = time.monotonic()


def _parse_iso_date(val: Any) -> date | None:
    if isinstance(val, date) and not isinstance(val, datetime):
        return val
    if isinstance(val, datetime):
        return val.date()
    s = str(val or "").strip()
    if len(s) >= 10:
        try:
            return date.fromisoformat(s[:10])
        except ValueError:
            return None
    return None


def fetch_lse_options_chain_raw(
    underlying: str,
    *,
    api_key: str,
    contract_type: str | None = None,
    min_dte: int = 1,
    max_dte: int = 760,
    page_limit: int = 1000,
    max_pages: int = 3,
    timeout: float = 20.0,
    session: requests.Session | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Fetch paginated option chain rows for one underlying from LSE Data 3.0 ``/v3/options/chain``."""
    root = normalize_option_underlying(underlying)
    if not root:
        raise ValueError(f"Invalid option underlying: {underlying!r}")

    headers = {
        "X-API-Key": api_key,
        "User-Agent": "PikachuDAO-LSEOptionsBackup/1.0",
        "Accept": "application/json",
    }
    client = session or requests
    rows_out: list[dict[str, Any]] = []
    meta: dict[str, Any] = {"underlying": root, "pages_fetched": 0}
    step = max(1, min(5000, int(page_limit)))
    offset = 0

    for _page in range(max(1, int(max_pages))):
        params: dict[str, Any] = {
            "underlying": root,
            "min_dte": max(0, int(min_dte)),
            "max_dte": max(1, int(max_dte)),
            "limit": step,
            "offset": offset,
        }
        if contract_type and str(contract_type).lower() in {"call", "put"}:
            params["type"] = str(contract_type).lower()

        _throttle_lse_request()
        last_exc: Exception | None = None
        resp: requests.Response | None = None
        for attempt in range(3):
            try:
                resp = client.get(
                    LSE_OPTIONS_CHAIN_ENDPOINT,
                    headers=headers,
                    params=params,
                    timeout=timeout,
                    verify=certifi.where(),
                    allow_redirects=False,
                )
                # Fast fail-closed on auth/plan/withdrawn dataset errors (no retry storm)
                if resp.status_code in (401, 403, 404, 410):
                    resp.raise_for_status()
                if resp.status_code in (429, 500, 502, 503, 504) and attempt < 2:
                    retry_after = safe_float(resp.headers.get("Retry-After"))
                    wait_s = min(10.0, retry_after) if retry_after else (1.5 * (attempt + 1))
                    time.sleep(wait_s)
                    continue
                resp.raise_for_status()
                break
            except requests.HTTPError as exc:
                status = getattr(getattr(exc, "response", None), "status_code", None)
                if status in (401, 403, 404, 410) or attempt >= 2:
                    raise
                last_exc = exc
                time.sleep(1.5 * (attempt + 1))
            except Exception as exc:
                last_exc = exc
                if attempt >= 2:
                    raise
                time.sleep(1.5 * (attempt + 1))

        if resp is None:
            assert last_exc is not None
            raise last_exc

        payload = resp.json()
        if not isinstance(payload, dict):
            break
        meta["pages_fetched"] += 1
        meta["underlying_price"] = safe_float(payload.get("underlying_price"))
        meta["underlying_at"] = payload.get("underlying_at")
        meta["greeks_as_of"] = payload.get("greeks_as_of")
        meta["contracts_total"] = safe_int(payload.get("contracts"))

        page_rows = payload.get("rows") or []
        if not isinstance(page_rows, list) or not page_rows:
            break
        rows_out.extend(r for r in page_rows if isinstance(r, dict))
        returned = len(page_rows)
        total = meta.get("contracts_total") or 0
        offset += returned
        if returned < step or (total > 0 and offset >= total):
            break

    return rows_out, meta


def sanitize_lse_options_rows(
    raw_rows: Sequence[Mapping[str, Any]],
    *,
    underlying: str,
    as_of_date: date,
    meta: Mapping[str, Any],
    dataset_version: str,
    ingested_at_str: str,
) -> list[dict[str, Any]]:
    """Validate and normalize LSE option chain rows, filtering expired/corrupt contracts."""
    root = normalize_option_underlying(underlying)
    top_spot = safe_float(meta.get("underlying_price"))
    top_greeks_as_of = str(meta.get("greeks_as_of") or "").strip()[:40] or None

    cleaned: list[dict[str, Any]] = []
    seen_tickers: set[str] = set()

    for raw in raw_rows:
        ticker = str(raw.get("ticker") or raw.get("symbol") or "").strip().replace(" ", "")[:40]
        if not ticker or ticker in seen_tickers:
            continue
        ctype = str(raw.get("contract_type") or "").strip().lower()
        if ctype not in {"call", "put"}:
            continue
        expiry = _parse_iso_date(raw.get("expiry"))
        # Guard against Issue #9 (expired contracts returned despite min_dte)
        if expiry is None or expiry < as_of_date:
            continue
        strike = safe_float(raw.get("strike"))
        if strike is None or strike <= 0.0:
            continue

        dte = safe_int(raw.get("dte"))
        if dte is None:
            dte = (expiry - as_of_date).days
        if dte < 0:
            continue

        last_price = safe_float(raw.get("last_price"))
        if last_price is not None and last_price < 0.0:
            last_price = None

        # Validate IV sanity bounds (0.5% to 500% annualized in decimal, i.e. 0.005..5.0)
        iv = safe_float(raw.get("iv"))
        if iv is not None and not (0.005 <= iv <= 5.0):
            iv = None

        delta = safe_float(raw.get("delta"))
        if delta is not None and not (-1.05 <= delta <= 1.05):
            delta = None

        gamma = safe_float(raw.get("gamma"))
        if gamma is not None and gamma < 0.0:
            gamma = None

        theta = safe_float(raw.get("theta"))
        vega = safe_float(raw.get("vega"))
        if vega is not None and vega < 0.0:
            vega = None

        spot = safe_float(raw.get("greeks_underlying_price")) or top_spot
        if spot is not None and spot <= 0.0:
            spot = None

        vol_today = safe_int(raw.get("volume_today"))
        if vol_today is not None and vol_today < 0:
            vol_today = None

        prem_today = safe_float(raw.get("premium_today"))
        if prem_today is not None and prem_today < 0.0:
            prem_today = None

        # Skip completely empty/dead contracts carrying neither price nor IV
        if last_price is None and iv is None:
            continue

        seen_tickers.add(ticker)
        cleaned.append(
            {
                "as_of_date": as_of_date,
                "underlying": root,
                "contract_ticker": ticker,
                "contract_type": ctype,
                "expiry_date": expiry,
                "strike": round(strike, 6),
                "dte": int(dte),
                "underlying_price": round(spot, 6) if spot is not None else None,
                "last_price": round(last_price, 6) if last_price is not None else None,
                "iv": round(iv, 6) if iv is not None else None,
                "delta": round(delta, 6) if delta is not None else None,
                "gamma": round(gamma, 6) if gamma is not None else None,
                "theta": round(theta, 6) if theta is not None else None,
                "vega": round(vega, 6) if vega is not None else None,
                "volume_today": vol_today,
                "premium_today": round(prem_today, 4) if prem_today is not None else None,
                "greeks_as_of": str(raw.get("greeks_at") or top_greeks_as_of or "").strip()[:40] or None,
                "last_trade_at": str(raw.get("last_trade_at") or "").strip()[:40] or None,
                "source": "lse_data_backup",
                "dataset_version": dataset_version,
                "ingested_at": ingested_at_str,
            }
        )

    return cleaned


def refresh_lse_options_chain(
    engine: Engine,
    *,
    symbols: Sequence[str] | None = None,
    api_key: str | None = None,
    max_dte: int = 760,
    max_pages: int = 3,
    raw_root: Path | str | None = None,
    session: requests.Session | None = None,
) -> RefreshJobResult:
    """Refresh sandboxed LSE Data 3.0 option chain snapshots into ``lse_options_chain_backup``."""
    started_at = datetime.now(timezone.utc)
    job_id = uuid.uuid4().hex
    dataset_id = "free.lse_options_chain"
    ensure_lse_options_tables(engine)

    resolved_key = resolve_lse_api_key(api_key)
    if not resolved_key:
        return RefreshJobResult(
            job_id=job_id,
            dataset_id=dataset_id,
            status="UNAVAILABLE",
            started_at=started_at,
            completed_at=datetime.now(timezone.utc),
            records_updated=0,
            message="LSE_API_KEY (or LSE_DATA_API_KEY) is not configured; LSE option chain backup abstained.",
        )

    targets = [
        normalize_option_underlying(s)
        for s in (symbols if symbols else LSE_OPTIONS_DEFAULT_UNDERLYINGS)
    ]
    targets = [t for t in dict.fromkeys(targets) if t]
    if not targets:
        return RefreshJobResult(
            job_id=job_id,
            dataset_id=dataset_id,
            status="FAILED",
            started_at=started_at,
            completed_at=datetime.now(timezone.utc),
            records_updated=0,
            message="No valid option underlying symbols supplied.",
        )

    as_of_date = started_at.date()
    ingested_at_str = started_at.strftime("%Y-%m-%d %H:%M:%S")
    all_rows: list[dict[str, Any]] = []
    errors: list[str] = []

    for sym in targets:
        try:
            raw_rows, meta = fetch_lse_options_chain_raw(
                sym,
                api_key=resolved_key,
                max_dte=max_dte,
                max_pages=max_pages,
                session=session,
            )
            sanitized = sanitize_lse_options_rows(
                raw_rows,
                underlying=sym,
                as_of_date=as_of_date,
                meta=meta,
                dataset_version=job_id,
                ingested_at_str=ingested_at_str,
            )
            all_rows.extend(sanitized)
        except Exception as exc:
            errors.append(f"{sym}: {exc}")
            logger.warning("LSE options chain backup fetch failed for %s: %s", sym, exc)

    if not all_rows:
        return RefreshJobResult(
            job_id=job_id,
            dataset_id=dataset_id,
            status="FAILED",
            started_at=started_at,
            completed_at=datetime.now(timezone.utc),
            records_updated=0,
            message="; ".join(errors[:5]) or "LSE Data 3.0 returned 0 valid option contracts.",
        )

    frame = pd.DataFrame(all_rows)
    raw_uri, content_hash = write_raw_parquet(
        frame,
        raw_root=raw_root,
        source_name="lse_data_backup",
        dataset_id=dataset_id,
        version_id=job_id,
        as_of_utc=started_at,
    )

    columns = (
        "as_of_date", "underlying", "contract_ticker", "contract_type", "expiry_date",
        "strike", "dte", "underlying_price", "last_price", "iv", "delta", "gamma",
        "theta", "vega", "volume_today", "premium_today", "greeks_as_of",
        "last_trade_at", "source", "dataset_version", "ingested_at",
    )
    pk_cols = ("as_of_date", "underlying", "contract_ticker")

    dialect = getattr(getattr(engine, "dialect", None), "name", "")
    with engine.begin() as conn:
        written = upsert_rows(
            conn,
            dialect=dialect,
            table="lse_options_chain_backup",
            columns=columns,
            key_columns=pk_cols,
            rows=all_rows,
        )
        record_dataset_version(
            conn,
            version_id=job_id,
            dataset_id=dataset_id,
            source="lse_data_backup",
            available_at=started_at,
            ingested_at=datetime.now(timezone.utc),
            quality_status=DataStatus.DEGRADED if errors else DataStatus.VALID,
            coverage=round((len(targets) - len(errors)) / max(1, len(targets)), 4),
            raw_uri=raw_uri,
            content_hash=content_hash,
        )
    publish_notification(dataset_id)

    status = "COMPLETED" if not errors else "COMPLETED_WITH_WARNINGS"
    msg = f"Stored {len(all_rows):,} validated LSE backup option contracts across {len(targets) - len(errors)}/{len(targets)} underlyings."
    if errors:
        msg += f" Warnings: {'; '.join(errors[:3])}"
    return RefreshJobResult(
        job_id=job_id,
        dataset_id=dataset_id,
        status=status,
        started_at=started_at,
        completed_at=datetime.now(timezone.utc),
        records_updated=written,
        message=msg,
    )


_SURFACE_TENOR_TARGETS: tuple[tuple[str, int, int], ...] = (
    ("1M", 30, 18),
    ("2M", 60, 22),
    ("3M", 91, 25),
    ("6M", 182, 40),
    ("1Y", 365, 65),
    ("18M", 547, 90),
    ("2Y", 730, 110),
)
_SURFACE_MONEYNESS_TARGETS: tuple[tuple[str, float], ...] = (
    ("90%", 0.90),
    ("95%", 0.95),
    ("97.5%", 0.975),
    ("100%", 1.00),
    ("102.5%", 1.025),
    ("105%", 1.05),
    ("110%", 1.10),
)


def build_iv_surface_from_lse_chain(
    chain_df: pd.DataFrame,
    *,
    ticker: str,
    spot_override: float | None = None,
) -> pd.DataFrame:
    """Build a secondary moneyness-by-tenor IV surface (%) from stored LSE backup contracts.

    Strictly zero-fabrication: only populates tenor/moneyness cells within the
    observed strike range of real contracts carrying valid IVs, and marks
    ``data_status = 'DEGRADED'`` so callers know the backup surface is active.
    """
    if chain_df is None or chain_df.empty:
        return pd.DataFrame()

    df = chain_df.copy()
    df["strike"] = pd.to_numeric(df.get("strike"), errors="coerce")
    df["dte"] = pd.to_numeric(df.get("dte"), errors="coerce")
    df["iv"] = pd.to_numeric(df.get("iv"), errors="coerce")
    df["underlying_price"] = pd.to_numeric(df.get("underlying_price"), errors="coerce")
    df = df.dropna(subset=["strike", "dte", "iv"])
    df = df[(df["strike"] > 0) & (df["dte"] > 0) & (df["iv"] >= 0.01) & (df["iv"] <= 3.0)]
    if df.empty:
        return pd.DataFrame()

    spot = spot_override
    if spot is None or not math.isfinite(spot) or spot <= 0:
        valid_spots = df["underlying_price"].dropna()
        valid_spots = valid_spots[valid_spots > 0]
        if valid_spots.empty:
            return pd.DataFrame()
        spot = float(valid_spots.median())

    df["moneyness"] = df["strike"] / spot
    # Prefer OTM contracts (puts below 100%, calls at/above 100%) to minimize ITM noise
    ctype_low = df.get("contract_type", pd.Series("", index=df.index)).astype(str).str.lower()
    otm_mask = ((df["moneyness"] < 1.0) & (ctype_low == "put")) | ((df["moneyness"] >= 1.0) & (ctype_low == "call"))
    work = df[otm_mask] if otm_mask.sum() >= 6 else df

    # Group by distinct expiry DTE buckets
    exp_dtes = sorted(work["dte"].dropna().unique())
    if not exp_dtes:
        return pd.DataFrame()

    matrix: dict[str, list[float]] = {lbl: [] for lbl, _ in _SURFACE_MONEYNESS_TARGETS}
    tenors_kept: list[str] = []

    for tenor_lbl, target_dte, max_tol in _SURFACE_TENOR_TARGETS:
        nearest_dte = min(exp_dtes, key=lambda d: abs(d - target_dte))
        if abs(nearest_dte - target_dte) > max_tol:
            continue
        sub = work[work["dte"] == nearest_dte].sort_values("moneyness")
        # Deduplicate strikes by median IV
        pts = sub.groupby("moneyness", as_index=False)["iv"].median().sort_values("moneyness")
        if len(pts) < 2:
            continue
        xs = pts["moneyness"].to_numpy(dtype=float)
        ys = pts["iv"].to_numpy(dtype=float) * 100.0  # decimal -> %
        xmin, xmax = float(xs.min()), float(xs.max())
        row_vals: list[float] = []
        for _m_lbl, m_target in _SURFACE_MONEYNESS_TARGETS:
            if xmin <= m_target <= xmax:
                row_vals.append(round(float(np.interp(m_target, xs, ys)), 3))
            else:
                row_vals.append(np.nan)
        if sum(1 for v in row_vals if pd.notna(v)) >= 2:
            tenors_kept.append(tenor_lbl)
            for (m_lbl, _), val in zip(_SURFACE_MONEYNESS_TARGETS, row_vals):
                matrix[m_lbl].append(val)

    if len(tenors_kept) < 2:
        return pd.DataFrame()

    out = pd.DataFrame(matrix, index=tenors_kept).dropna(axis=1, how="all")
    if out.shape[0] < 2 or out.shape[1] < 2:
        return pd.DataFrame()

    out.index.name = "Tenor"
    as_of_val = df["as_of_date"].dropna().max() if "as_of_date" in df.columns else date.today()
    out.attrs["ticker"] = ticker
    out.attrs["as_of"] = str(as_of_val)
    out.attrs["source"] = "LSE Data 3.0 Option Chain Backup (Secondary)"
    out.attrs["data_status"] = "DEGRADED"
    return out


__all__ = [
    "LSE_OPTIONS_CHAIN_ENDPOINT",
    "LSE_OPTIONS_DEFAULT_UNDERLYINGS",
    "build_iv_surface_from_lse_chain",
    "ensure_lse_options_tables",
    "fetch_lse_options_chain_raw",
    "normalize_option_underlying",
    "refresh_lse_options_chain",
    "resolve_lse_api_key",
    "sanitize_lse_options_rows",
]
