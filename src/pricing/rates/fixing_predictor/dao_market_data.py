"""
Backward-compatible Zero-Mock market data facade for APAC Fixing Predictor.
Delegates all market data requests to UnifiedFixingDAO and surfaces explicit
DataStatus.UNAVAILABLE metadata when canonical/cached feeds are absent.
"""

from __future__ import annotations

import datetime
import logging
from typing import Any, Dict, List, Optional

import pandas as pd

from src.data.access.types import AccessPolicy, DataStatus
from src.pricing.fx_forward_pricer import FXForwardPricer
from src.pricing.rates.fixing_predictor.dao import BBG_TICKER_MAP, UnifiedFixingDAO
from src.pricing.rates.fixing_predictor.types import BENCHMARK_SPECS, BenchmarkId

logger = logging.getLogger(__name__)

SUPPORTED_BENCHMARKS = {"HKD_HIBOR", "SGD_SORA", "THB_THOR"}
_LEGACY_TO_BENCHMARK: Dict[str, BenchmarkId] = {
    "HKD_HIBOR": BenchmarkId.HIBOR_ON,
    "SGD_SORA": BenchmarkId.SORA_ON,
    "THB_THOR": BenchmarkId.THOR_ON,
}
HISTORICAL_COLUMNS = ["fixing", "policy_rate", "sofr", "fx_spot", "fx_fwd", "aggregate_balance"]
BBG_TICKERS = {k: BBG_TICKER_MAP[bm] for k, bm in _LEGACY_TO_BENCHMARK.items()}


def _compute_outright_fwd(spot: float, fwd_pts: float, fx_pair: str) -> float:
    """Convert spot and forward points to outright forward using FXForwardPricer pip_scale."""
    if pd.isna(spot) or spot <= 0.0:
        return float("nan")
    if pd.isna(fwd_pts):
        return float(spot)
    return FXForwardPricer.points_to_outright(float(spot), float(fwd_pts), fx_pair)


class FixingMarketDataAdapter:
    """Deprecated thin Zero-Mock facade delegating to UnifiedFixingDAO."""

    def __init__(self, dao: Optional[UnifiedFixingDAO] = None, use_mock: bool = False):
        logger.warning("FixingMarketDataAdapter is deprecated; use UnifiedFixingDAO directly.")
        if use_mock:
            logger.warning("use_mock=True is ignored under strict Zero-Mock policy.")
        self.use_mock = False
        self.dao = dao or UnifiedFixingDAO()

    def _normalize_benchmark(self, benchmark: str) -> str:
        """Validate and return normalized canonical benchmark key."""
        b_clean = benchmark.strip().upper()
        if b_clean not in SUPPORTED_BENCHMARKS:
            raise ValueError(
                f"Unsupported benchmark '{benchmark}'. Must be one of {sorted(SUPPORTED_BENCHMARKS)}"
            )
        return b_clean

    def get_latest_snapshot(self, benchmark: str) -> Dict[str, Any]:
        """Fetch latest snapshot from UnifiedFixingDAO or return UNAVAILABLE metadata."""
        norm_bm = self._normalize_benchmark(benchmark)
        bm_id = _LEGACY_TO_BENCHMARK[norm_bm]
        end_d = datetime.date.today()
        res = self.dao.load_historical_panel(
            bm_id, end_d - datetime.timedelta(days=45), end_d, policy=AccessPolicy.ANALYSIS
        )
        warnings = [w.message for w in res.warnings]
        if res.status == DataStatus.UNAVAILABLE or res.data is None or res.data.empty:
            return {
                "benchmark": norm_bm,
                "timestamp": datetime.datetime.now(),
                "data_status": DataStatus.UNAVAILABLE.value,
                "warnings": warnings or ["No canonical or cached data available."],
            }
        last = res.data.iloc[-1]
        fx_pair = BENCHMARK_SPECS[bm_id].fx_pair
        spot = float(last.get("spot_fx", float("nan")))
        fwd_pts = float(last.get("fwd_points", float("nan")))
        return {
            "benchmark": norm_bm,
            "timestamp": pd.Timestamp(res.data.index[-1]).to_pydatetime(),
            "fixing": float(last["fixing"]),
            "policy_rate": float(last.get("policy_rate", float("nan"))),
            "sofr": float(last.get("us_sofr", float("nan"))),
            "fx_spot": spot,
            "fx_fwd": _compute_outright_fwd(spot, fwd_pts, fx_pair),
            "aggregate_balance": float(last.get("liquidity_metric", 0.0)),
            "intraday_vwap": None,
            "intraday_volume_ratio": 0.0,
            "data_status": res.status.value,
            "warnings": warnings,
        }

    def get_historical_series(
        self, benchmark: str, start_date: str, end_date: str
    ) -> pd.DataFrame:
        """Fetch historical series via UnifiedFixingDAO or return empty UNAVAILABLE frame."""
        norm_bm = self._normalize_benchmark(benchmark)
        bm_id = _LEGACY_TO_BENCHMARK[norm_bm]
        try:
            start_dt = pd.to_datetime(start_date)
            end_dt = pd.to_datetime(end_date)
        except Exception as exc:
            raise ValueError(f"Invalid date format: {exc}") from exc
        if start_dt > end_dt:
            raise ValueError(f"start_date ({start_date}) must be on or before end_date ({end_date})")

        res = self.dao.load_historical_panel(
            bm_id, start_dt.date(), end_dt.date(), policy=AccessPolicy.BACKTEST
        )
        warnings: List[str] = [w.message for w in res.warnings]
        if res.status == DataStatus.UNAVAILABLE or res.data is None or res.data.empty:
            empty = pd.DataFrame(columns=HISTORICAL_COLUMNS, index=pd.DatetimeIndex([], name="date"))
            empty.attrs["data_status"] = DataStatus.UNAVAILABLE.value
            empty.attrs["warnings"] = warnings or ["No canonical or cached data available."]
            return empty

        src = res.data
        fx_pair = BENCHMARK_SPECS[bm_id].fx_pair
        spots = pd.to_numeric(src.get("spot_fx", pd.Series(float("nan"), index=src.index)), errors="coerce")
        pts = pd.to_numeric(src.get("fwd_points", pd.Series(float("nan"), index=src.index)), errors="coerce")
        outrights = [_compute_outright_fwd(s, p, fx_pair) for s, p in zip(spots, pts)]
        out = pd.DataFrame(
            {
                "fixing": src["fixing"].astype(float),
                "policy_rate": pd.to_numeric(src.get("policy_rate", float("nan")), errors="coerce"),
                "sofr": pd.to_numeric(src.get("us_sofr", float("nan")), errors="coerce"),
                "fx_spot": spots,
                "fx_fwd": outrights,
                "aggregate_balance": pd.to_numeric(src.get("liquidity_metric", 0.0), errors="coerce"),
            },
            index=src.index,
        )
        out.attrs["data_status"] = res.status.value
        out.attrs["warnings"] = warnings
        return out
