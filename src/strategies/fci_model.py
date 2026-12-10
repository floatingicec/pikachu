"""Financial Conditions Index (FCI) Model (Zero-Mock / DAO-backed).

Computes a causal Financial Conditions Index from live UnifiedDAO market series
(short rates, 10Y yields, credit proxy, equity index, and trade-weighted USD).
Higher FCI values indicate tighter financial conditions; lower values indicate looser conditions.
Fails closed with DataStatus.UNAVAILABLE when live DAO history is absent.
"""

from __future__ import annotations

import datetime as dt
import logging
from typing import Any

import numpy as np
import pandas as pd

from src.data import unified_dao
from src.data.access.types import AccessPolicy, DataStatus

logger = logging.getLogger(__name__)

_FCI_COLUMNS: list[str] = [
    "FCI",
    "Short_Rates_Contrib",
    "Long_Rates_Contrib",
    "Credit_Contrib",
    "Equity_Contrib",
    "FX_Contrib",
]


def _unavailable_fci_df(reason: str) -> pd.DataFrame:
    df = pd.DataFrame(columns=_FCI_COLUMNS)
    df.attrs["data_status"] = DataStatus.UNAVAILABLE.value
    df.attrs["warning"] = reason
    logger.warning("fci_model unavailable (%s): %s", DataStatus.UNAVAILABLE.value, reason)
    return df


def _causal_z(series: pd.Series, min_periods: int = 20) -> pd.Series:
    """Expanding causal z-score (no full-sample look-ahead)."""
    mu = series.expanding(min_periods=min_periods).mean()
    sd = series.expanding(min_periods=min_periods).std(ddof=1).replace(0.0, np.nan)
    return ((series - mu) / sd).fillna(0.0)


def get_fci_data(
    lookback_days: int = 365,
    *,
    data_access: Any = None,
) -> pd.DataFrame:
    """Compute causal FCI series and component contributions from UnifiedDAO data.

    Returns an empty DataFrame with ``df.attrs['data_status'] == 'UNAVAILABLE'``
    when required DAO market series cannot be retrieved.
    """
    access = data_access if data_access is not None else unified_dao
    end_dt = dt.date.today()
    start_dt = end_dt - dt.timedelta(days=int(lookback_days) + 120)
    symbols = (
        "USGG3M Index",
        "USOSFR1 Curncy",
        "USGG10YR Index",
        "HYG US Equity",
        "LQD US Equity",
        "SPX Index",
        "DXY Index",
    )

    dropped_symbols: list[str] = []
    raw: Any = None
    try:
        res = access.market.history(
            symbols=symbols,
            start=start_dt,
            end=end_dt,
            fields=("close_price",),
            policy=AccessPolicy.ANALYSIS,
        )
        raw = res.require_usable() if hasattr(res, "require_usable") else getattr(res, "data", res)
    except Exception as batch_exc:
        # Isolate per-symbol failures (e.g. a single optional ticker hitting NULL_LIMIT_EXCEEDED)
        # while staying strictly fail-closed via require_usable() per symbol.
        frames: list[pd.DataFrame] = []
        for sym in symbols:
            try:
                s_res = access.market.history(
                    symbols=(sym,),
                    start=start_dt,
                    end=end_dt,
                    fields=("close_price",),
                    policy=AccessPolicy.ANALYSIS,
                )
                s_raw = s_res.require_usable() if hasattr(s_res, "require_usable") else getattr(s_res, "data", s_res)
                if isinstance(s_raw, pd.DataFrame) and not s_raw.empty:
                    if {"trade_date", "symbol", "close_price"}.issubset(s_raw.columns):
                        frames.append(s_raw[["trade_date", "symbol", "close_price"]])
                    elif sym in s_raw.columns:
                        tmp = s_raw[[sym]].copy()
                        tmp.index = pd.to_datetime(tmp.index)
                        tmp = tmp.reset_index().rename(columns={tmp.index.name or "index": "trade_date", sym: "close_price"})
                        tmp["symbol"] = sym
                        frames.append(tmp[["trade_date", "symbol", "close_price"]])
                    else:
                        dropped_symbols.append(sym)
                else:
                    dropped_symbols.append(sym)
            except Exception:
                dropped_symbols.append(sym)
        if not frames:
            return _unavailable_fci_df(f"DAO market history query failed: {batch_exc}")
        raw = pd.concat(frames, ignore_index=True)

    if raw is None or not isinstance(raw, pd.DataFrame) or raw.empty:
        return _unavailable_fci_df("DAO returned empty market history for FCI components.")

    frame = raw.copy()
    if {"trade_date", "symbol", "close_price"}.issubset(frame.columns):
        frame["trade_date"] = pd.to_datetime(frame["trade_date"])
        frame = frame.pivot_table(
            index="trade_date", columns="symbol", values="close_price", aggfunc="last"
        )
    frame.index = pd.to_datetime(frame.index)
    frame = frame.sort_index()

    def _get_col(candidates: tuple[str, ...]) -> pd.Series | None:
        for sym in candidates:
            if sym in frame.columns:
                ser = pd.to_numeric(frame[sym], errors="coerce").dropna()
                if len(ser) >= 30:
                    return ser
        return None

    short_s = _get_col(("USGG3M Index", "USOSFR1 Curncy"))
    long_s = _get_col(("USGG10YR Index",))
    spx_s = _get_col(("SPX Index",))
    dxy_s = _get_col(("DXY Index",))
    hyg_s = _get_col(("HYG US Equity",))
    lqd_s = _get_col(("LQD US Equity",))

    available = [s for s in (short_s, long_s, spx_s, dxy_s) if s is not None]
    if len(available) < 3:
        return _unavailable_fci_df("Fewer than 3 live FCI market components available in DAO.")

    common_idx = available[0].index
    for s in available[1:]:
        common_idx = common_idx.union(s.index)
    common_idx = common_idx.sort_values()

    weights_active = {}
    contribs: dict[str, pd.Series] = {}

    if short_s is not None:
        contribs["Short_Rates_Contrib"] = _causal_z(short_s.reindex(common_idx).ffill())
        weights_active["Short_Rates_Contrib"] = 0.25
    if long_s is not None:
        contribs["Long_Rates_Contrib"] = _causal_z(long_s.reindex(common_idx).ffill())
        weights_active["Long_Rates_Contrib"] = 0.25
    if hyg_s is not None and lqd_s is not None:
        # Lower HYG/LQD ratio implies wider credit spreads -> tighter conditions
        ratio = (hyg_s.reindex(common_idx).ffill() / lqd_s.reindex(common_idx).ffill().replace(0.0, np.nan)).dropna()
        contribs["Credit_Contrib"] = -_causal_z(ratio).reindex(common_idx).ffill().fillna(0.0)
        weights_active["Credit_Contrib"] = 0.25
    if spx_s is not None:
        # Higher equities -> looser financial conditions (negative contribution)
        contribs["Equity_Contrib"] = -_causal_z(spx_s.reindex(common_idx).ffill())
        weights_active["Equity_Contrib"] = 0.15
    if dxy_s is not None:
        # Stronger USD -> tighter financial conditions (positive contribution)
        contribs["FX_Contrib"] = _causal_z(dxy_s.reindex(common_idx).ffill())
        weights_active["FX_Contrib"] = 0.10

    total_w = sum(weights_active.values())
    if total_w <= 0.0:
        return _unavailable_fci_df("No active FCI component weights resolved.")

    out_cols: dict[str, pd.Series] = {}
    fci_series = pd.Series(0.0, index=common_idx, dtype=float)
    for col in _FCI_COLUMNS[1:]:
        if col in contribs:
            w_norm = weights_active[col] / total_w
            weighted = contribs[col] * w_norm
            out_cols[col] = weighted
            fci_series = fci_series + weighted
        else:
            out_cols[col] = pd.Series(np.nan, index=common_idx, dtype=float)

    df = pd.DataFrame({"FCI": fci_series, **out_cols}, index=common_idx)
    cutoff = pd.Timestamp(end_dt - dt.timedelta(days=int(lookback_days)))
    df = df.loc[df.index >= cutoff].copy()
    if df.empty:
        return _unavailable_fci_df("No FCI observations within requested lookback window.")

    if dropped_symbols:
        df.attrs["data_status"] = DataStatus.DEGRADED.value
        df.attrs["warning"] = f"Partial FCI components unavailable in DAO: {', '.join(dropped_symbols)}"
    else:
        df.attrs["data_status"] = DataStatus.VALID.value
    return df
