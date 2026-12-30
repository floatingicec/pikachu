"""Consolidated Major Commodities Overview & Move-Flagging Engine (PIT-safe, Zero-Mock)."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
import logging
import math
import time as _time
from typing import Any, Mapping, Optional

import pandas as pd

from src.analytics.commodities.signals import (
    compute_iv_metrics,
    compute_price_metrics,
    compute_volume_oi_metrics,
    evaluate_move_flags,
)
from src.analytics.commodities.universe import (
    SECTOR_ORDER,
    CommoditySpec,
    get_all_required_symbols,
    get_commodity_universe,
)
from src.data import unified_dao
from src.data.access.requests import DatasetRequest
from src.data.access.types import AccessPolicy, DataStatus

logger = logging.getLogger(__name__)


def _extract_field_series(frame: pd.DataFrame, symbol: str, field: str) -> pd.Series:
    """Extract a datetime-indexed numeric Series for (symbol, field) from DAO history."""
    if frame is None or frame.empty:
        return pd.Series(dtype=float)
    if isinstance(frame.columns, pd.MultiIndex):
        if (symbol, field) in frame.columns:
            return pd.to_numeric(frame[(symbol, field)], errors="coerce").dropna()
        if (field, symbol) in frame.columns:
            return pd.to_numeric(frame[(field, symbol)], errors="coerce").dropna()
        return pd.Series(dtype=float)
    if field == "close_price" and symbol in frame.columns:
        return pd.to_numeric(frame[symbol], errors="coerce").dropna()
    return pd.Series(dtype=float)


def _slice_as_of(series: pd.Series, ref_ts: pd.Timestamp) -> pd.Series:
    if series is None or series.empty:
        return pd.Series(dtype=float)
    s = series.copy()
    s.index = pd.to_datetime(s.index)
    return s.loc[s.index <= ref_ts].sort_index()


def _metrics_series(
    metrics_df: pd.DataFrame, symbol: str, col: str, ref_ts: pd.Timestamp
) -> pd.Series:
    if metrics_df is None or metrics_df.empty or col not in metrics_df.columns:
        return pd.Series(dtype=float)
    sub = metrics_df[metrics_df["symbol"] == symbol]
    if sub.empty:
        return pd.Series(dtype=float)
    s = pd.Series(
        pd.to_numeric(sub[col], errors="coerce").to_numpy(),
        index=pd.to_datetime(sub["trade_date"]),
    ).dropna()
    s = s[~s.index.duplicated(keep="last")].sort_index()
    return s.loc[s.index <= ref_ts]


def _build_drilldown_history(
    close_s: pd.Series,
    vol_s: pd.Series,
    iv_s: pd.Series,
    oi_s: pd.Series,
) -> pd.DataFrame:
    """Build aligned daily history frame for the interactive 3-panel drilldown chart."""
    df = pd.DataFrame({"close": close_s}).sort_index()
    df["ma20"] = df["close"].rolling(20, min_periods=5).mean()
    df["ma50"] = df["close"].rolling(50, min_periods=10).mean()
    log_r = df["close"].pct_change()
    df["rv20"] = log_r.rolling(20, min_periods=10).std(ddof=1) * math.sqrt(252.0) * 100.0
    if not vol_s.empty:
        df["volume"] = vol_s.reindex(df.index)
        df["vol_ma20"] = df["volume"].shift(1).rolling(20, min_periods=5).mean()
        df["rvol"] = df["volume"] / df["vol_ma20"]
    else:
        df["volume"] = pd.NA
        df["vol_ma20"] = pd.NA
        df["rvol"] = pd.NA
    df["iv30"] = iv_s.reindex(df.index) if not iv_s.empty else pd.NA
    df["oi"] = oi_s.reindex(df.index) if not oi_s.empty else pd.NA
    df.index.name = "date"
    return df.tail(180).reset_index()


def _summarize_kpis(rows: list[dict[str, Any]], total_specs: int) -> dict[str, Any]:
    """Compute top-level KPI strip metrics from ranked commodity rows."""
    if not rows:
        return {"covered": 0, "total": total_specs, "critical": 0, "high": 0, "watch": 0}
    by_sigma = max(rows, key=lambda r: abs(r["sigma_1d"]) if r.get("sigma_1d") is not None else -1.0)
    rvol_rows = [r for r in rows if r.get("rvol_20d") is not None]
    by_vol = max(rvol_rows, key=lambda r: r["rvol_20d"]) if rvol_rows else None
    iv_rows = [r for r in rows if r.get("iv_30d") is not None]
    by_iv = (
        max(
            iv_rows,
            key=lambda r: max(
                abs(r["iv_1d_chg"]) if r.get("iv_1d_chg") is not None else 0.0,
                (r["iv_term_slope"] / 2.0) if r.get("iv_term_slope") is not None else 0.0,
            ),
        )
        if iv_rows
        else None
    )
    as_ofs = [r["as_of_date"] for r in rows if r.get("as_of_date")]
    return {
        "covered": len(rows),
        "total": total_specs,
        "iv_covered": len(iv_rows),
        "agg_vol_covered": sum(1 for r in rows if r.get("vol_source") == "Agg Vol"),
        "critical": sum(1 for r in rows if r.get("alert_tier") == "CRITICAL"),
        "high": sum(1 for r in rows if r.get("alert_tier") == "HIGH"),
        "watch": sum(1 for r in rows if r.get("alert_tier") == "WATCH"),
        "latest_date": max(as_ofs) if as_ofs else "N/A",
        "top_mover": by_sigma,
        "top_vol": by_vol,
        "top_iv": by_iv,
    }


def _build_sector_summary(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Aggregate average 1D/5D moves and active alert counts by commodity sector."""
    out: list[dict[str, Any]] = []
    for sec in SECTOR_ORDER:
        grp = [r for r in rows if r.get("sector") == sec]
        if not grp:
            continue
        r1 = [r["ret_1d_pct"] for r in grp if r.get("ret_1d_pct") is not None]
        r5 = [r["ret_5d_pct"] for r in grp if r.get("ret_5d_pct") is not None]
        out.append({
            "sector": sec,
            "count": len(grp),
            "flagged": sum(1 for r in grp if r.get("flags")),
            "avg_1d_pct": sum(r1) / len(r1) if r1 else None,
            "avg_5d_pct": sum(r5) / len(r5) if r5 else None,
        })
    return out


class CommodityOverviewEngine:
    """Consolidated cross-commodity movement, volume, and implied-vol radar engine."""

    def __init__(self, *, dao: Any = unified_dao, cache_ttl_sec: float = 300.0) -> None:
        self._dao = dao
        self._cache_ttl = float(cache_ttl_sec)
        self._cache: dict[tuple[Any, ...], tuple[float, dict[str, Any]]] = {}

    def clear_cache(self) -> None:
        self._cache.clear()

    def _fetch_market_frame(
        self,
        symbols: tuple[str, ...],
        start_dt: date,
        ref_date: date,
        cutoff_utc: datetime,
        *,
        allow_ingest: bool = False,
    ) -> tuple[pd.DataFrame, list[str]]:
        warnings: list[str] = []
        try:
            if ref_date >= date.today():
                from src.data.access.live_helpers import load_live_history
                res = load_live_history(
                    self._dao,
                    symbols=symbols,
                    start=start_dt,
                    end=ref_date,
                    fields=("close_price", "high_price", "low_price", "volume"),
                    allow_ingest=allow_ingest,
                )
            else:
                res = self._dao.market.history(
                    symbols=symbols,
                    start=start_dt,
                    end=ref_date,
                    fields=("close_price", "high_price", "low_price", "volume"),
                    policy=AccessPolicy.BACKTEST,
                    knowledge_cutoff=cutoff_utc,
                )
            df = res.data if getattr(res, "data", None) is not None else pd.DataFrame()
            return df, warnings
        except Exception as exc:
            warnings.append(f"Market history unavailable: {exc}")
            return pd.DataFrame(), warnings

    def _fetch_metrics_frame(
        self, start_dt: date, ref_date: date, cutoff_utc: datetime
    ) -> tuple[pd.DataFrame, list[str]]:
        warnings: list[str] = []
        filters = {"start_date": start_dt, "end_date": ref_date}
        try:
            req = DatasetRequest(
                dataset_id="market.commodity_metrics.history",
                filters=filters,
                policy=AccessPolicy.BACKTEST,
                knowledge_cutoff=cutoff_utc,
            )
            res = self._dao.datasets.load(req)
        except TypeError:
            try:
                res = self._dao.datasets.load("market.commodity_metrics.history", filters=filters)
            except Exception as exc:
                warnings.append(f"Commodity IV/volume metrics unavailable: {exc}")
                return pd.DataFrame(), warnings
        except Exception as exc:
            warnings.append(f"Commodity IV/volume metrics unavailable: {exc}")
            return pd.DataFrame(), warnings
        df = res.data if getattr(res, "data", None) is not None else pd.DataFrame()
        if df.empty:
            warnings.append("commodity_market_metrics has no rows; falling back to daily_prices where available.")
        return df, warnings

    def _fetch_cot_map(self, include_cot: bool) -> dict[str, float]:
        if not include_cot:
            return {}
        try:
            from src.risk.positioning_engine import PositioningEngine
            cot_df, _ = PositioningEngine(lookback_years=3).get_commodity_positioning(lookback_days=1095)
            if cot_df is None or cot_df.empty:
                return {}
            return {
                str(r["Commodity"]): float(r["3Y Z-Score"])
                for r in cot_df.to_dict("records")
                if pd.notna(r.get("3Y Z-Score"))
            }
        except Exception as exc:
            logger.debug("Optional COT enrichment skipped: %s", exc)
            return {}

    def _evaluate_spec(
        self,
        spec: CommoditySpec,
        mkt_df: pd.DataFrame,
        metrics_df: pd.DataFrame,
        ref_ts: pd.Timestamp,
        cot_map: Mapping[str, float],
    ) -> tuple[Optional[dict[str, Any]], Optional[pd.DataFrame]]:
        sym = spec.futures_symbol
        close_s = _slice_as_of(_extract_field_series(mkt_df, sym, "close_price"), ref_ts)
        if close_s.empty and spec.spot_symbol:
            close_s = _slice_as_of(_extract_field_series(mkt_df, spec.spot_symbol, "close_price"), ref_ts)
        if len(close_s) < 2:
            return None, None
        high_s = _slice_as_of(_extract_field_series(mkt_df, sym, "high_price"), ref_ts)
        low_s = _slice_as_of(_extract_field_series(mkt_df, sym, "low_price"), ref_ts)
        price_m = compute_price_metrics(close_s, high_s, low_s)

        agg_vol = _metrics_series(metrics_df, sym, "agg_volume", ref_ts)
        front_vol = _slice_as_of(_extract_field_series(mkt_df, sym, "volume"), ref_ts)
        use_agg = len(agg_vol[agg_vol > 0]) >= 5
        vol_series = agg_vol if use_agg else front_vol
        vol_src = "Agg Vol" if use_agg else ("Front Vol" if len(front_vol[front_vol > 0]) >= 1 else "N/A")
        oi_s = _metrics_series(metrics_df, sym, "agg_open_interest", ref_ts)
        vol_m = compute_volume_oi_metrics(vol_series, oi_s, vol_source=vol_src)

        iv30 = _metrics_series(metrics_df, sym, "iv_30d_atm", ref_ts)
        iv1m = _metrics_series(metrics_df, sym, "iv_1m_mny", ref_ts)
        iv2m = _metrics_series(metrics_df, sym, "iv_2m_mny", ref_ts)
        iv_src = "BBG 30D IV"
        if iv30.empty and spec.iv_fallback_symbol:
            iv30 = _slice_as_of(_extract_field_series(mkt_df, spec.iv_fallback_symbol, "close_price"), ref_ts)
            iv_src = spec.iv_fallback_symbol if not iv30.empty else "N/A"
        iv_m = compute_iv_metrics(iv30, price_m.get("rv_20d_ann"), iv1m, iv2m, iv_source=iv_src)
        cot_z = cot_map.get(spec.cot_name) if spec.cot_name else None
        flag_m = evaluate_move_flags(price_m, vol_m, iv_m, cot_z=cot_z)
        row = {
            "code": spec.code, "name": spec.name, "sector": spec.sector,
            "symbol": sym, "unit": spec.unit, "cot_z": cot_z,
            "sources": f"{vol_m['vol_source']} / {iv_m['iv_source']}",
            **price_m, **vol_m, **iv_m, **flag_m,
        }
        hist = _build_drilldown_history(close_s, vol_series, iv30, oi_s)
        return row, hist

    def _assemble_payload(
        self,
        specs: tuple[CommoditySpec, ...],
        mkt_df: pd.DataFrame,
        metrics_df: pd.DataFrame,
        ref_date: date,
        cot_map: Mapping[str, float],
        warnings: list[str],
    ) -> dict[str, Any]:
        ref_ts = pd.Timestamp(ref_date)
        rows: list[dict[str, Any]] = []
        history_map: dict[str, pd.DataFrame] = {}
        for spec in specs:
            row, hist = self._evaluate_spec(spec, mkt_df, metrics_df, ref_ts, cot_map)
            if row is not None and hist is not None:
                rows.append(row)
                history_map[spec.code] = hist
        rows.sort(
            key=lambda r: (
                float(r.get("alert_score") or 0.0),
                abs(float(r.get("sigma_1d") or 0.0)),
                float(r.get("rvol_20d") or 0.0),
            ),
            reverse=True,
        )
        if not rows:
            status = DataStatus.UNAVAILABLE
            if not warnings:
                warnings.append("No commodity price histories available from Unified DAO.")
        elif len(rows) < len(specs) or any(r.get("iv_30d") is None for r in rows):
            status = DataStatus.DEGRADED
        else:
            status = DataStatus.VALID
        return {
            "status": status,
            "as_of": ref_date.isoformat(),
            "rows": rows,
            "history_map": history_map,
            "summary_kpis": _summarize_kpis(rows, len(specs)),
            "sector_summary": _build_sector_summary(rows),
            "warnings": warnings,
        }

    def get_overview(
        self,
        *,
        as_of: Optional[date] = None,
        lookback_days: int = 400,
        sector: Optional[str] = None,
        include_cot: bool = True,
        allow_ingest: bool = False,
    ) -> dict[str, Any]:
        """Return ranked cross-commodity overview, flags, KPIs, and drilldown histories."""
        ref_date = as_of or date.today()
        cache_key = (ref_date.isoformat(), int(lookback_days), str(sector or "all"), bool(include_cot), bool(allow_ingest))
        now_m = _time.monotonic()
        if self._cache_ttl > 0 and cache_key in self._cache:
            ts, payload = self._cache[cache_key]
            if (now_m - ts) < self._cache_ttl:
                return payload
        specs = get_commodity_universe(sector)
        start_dt = ref_date - timedelta(days=max(60, int(lookback_days)))
        cutoff_utc = datetime.combine(ref_date, time(23, 59, 59), tzinfo=timezone.utc)
        mkt_df, w_mkt = self._fetch_market_frame(
            get_all_required_symbols(sector), start_dt, ref_date, cutoff_utc, allow_ingest=allow_ingest
        )
        metrics_df, w_met = self._fetch_metrics_frame(start_dt, ref_date, cutoff_utc)
        cot_map = self._fetch_cot_map(include_cot)
        payload = self._assemble_payload(specs, mkt_df, metrics_df, ref_date, cot_map, w_mkt + w_met)
        if self._cache_ttl > 0:
            self._cache[cache_key] = (now_m, payload)
        return payload
