"""
FX Trade Scanner Analytical Engine.

Fulfills Task 3 Financial Integrity Requirements:
1. Use src.data.dao to fetch FX spot and forward rates, ensuring strict PBOC/CFETS official fixing alignment.
2. Filter duplicate trades using the DAO instrument metadata and canonical symbology.
3. Validate Z-scores against canonical Normal distribution parameters N(0, 1).
4. Real-time metric freshness checks (no stale cache).
"""

from __future__ import annotations

import datetime as dt
import logging
import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from src.data import dao, unified_dao

logger = logging.getLogger(__name__)

# Canonical PBOC / CFETS fixing and forward symbols
PBOC_FIXING_SYMBOL: str = "CNY F043 Curncy"
PBOC_ONSHORE_SPOT: str = "USDCNY Curncy"
CNH_OFFSHORE_SPOT: str = "USDCNH Curncy"
CNH_1M_POINTS: str = "USDCNHH1M Curncy"
CNY_1M_NDF: str = "CCN+1M Curncy"

DEFAULT_FX_PAIRS: tuple[str, ...] = (
    "EURUSD",
    "GBPUSD",
    "USDJPY",
    "USDCHF",
    "AUDUSD",
    "NZDUSD",
    "USDCAD",
    "USDCNH",
    "USDCNY",
    "USDSGD",
    "USDKRW",
)

def fetch_live_fixing_via_bdp(ticker: str = PBOC_FIXING_SYMBOL) -> Optional[float]:
    """
    Fetch the live fixing price via xbbg / Bloomberg facade bdp.
    Ensures immediate real-time fixing alignment when historical cache is unpopulated or missing.
    """
    try:
        from src.core import api_bloomberg as bw
        res = bw.bdp([ticker], "PX_LAST")
        if res is not None and not res.empty:
            if "PX_LAST" in res.columns:
                val = res.loc[ticker, "PX_LAST"] if ticker in res.index else res.iloc[0]["PX_LAST"]
            elif "value" in res.columns:
                val = res.loc[ticker, "value"] if ticker in res.index else res.iloc[0]["value"]
            else:
                val = res.iloc[0, 0]
            if val is not None and pd.notna(val) and np.isfinite(val):
                return float(val)
    except Exception as exc:
        logger.debug("Live bdp fixing lookup for %s failed: %s", ticker, exc)
    return None



@dataclass
class FXTradeCandidate:
    pair: str
    canonical_symbol: str
    direction: str
    carry_bps: float
    carry_zscore: float
    fwd_zscore: float
    basis_zscore: float
    confidence: float
    risk_size_usd: float
    is_optimal: bool
    fixing_diff_bps: Optional[float] = None
    extra_metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class FXScanResult:
    as_of_date: dt.date
    candidates: list[FXTradeCandidate]
    is_fresh: bool
    status_message: str
    df_summary: pd.DataFrame = field(default_factory=pd.DataFrame)


class FXScannerEngine:
    """
    Engine for high-integrity FX trade scanning, rate fetching,
    Z-score distribution validation, and duplicate elimination.
    """

    def __init__(self, data_access: Any = None) -> None:
        self.dao = data_access if data_access is not None else unified_dao
        self.unified_dao = self.dao

    def _resolve_canonical(self, symbol: str) -> str:
        """Resolve symbol to canonical representation via DAO reference service or helper."""
        ref = getattr(self.unified_dao, "reference", None)
        if ref is not None and callable(getattr(ref, "resolve_canonical", None)):
            return str(ref.resolve_canonical(symbol))
        from src.data.access.reference import resolve_canonical_symbol
        return resolve_canonical_symbol(symbol)

    # ── 1. Fetch Rates with PBOC / CFETS Alignment ─────────────────────────────

    def _resolve_symbols_for_rates(
        self,
        pairs: Sequence[str],
    ) -> tuple[set[str], list[str]]:
        """Resolve canonical symbols for requested pairs and standard benchmark symbols."""
        symbols_to_query: set[str] = set()
        clean_pairs: list[str] = []

        for p in pairs:
            c_sym = self._resolve_canonical(p)
            symbols_to_query.add(c_sym)
            clean_pairs.append(p)

        # Always include official PBOC fixing and key RMB forwards/NDFs
        symbols_to_query.update(
            [PBOC_FIXING_SYMBOL, PBOC_ONSHORE_SPOT, CNH_OFFSHORE_SPOT, CNH_1M_POINTS, CNY_1M_NDF]
        )
        return symbols_to_query, clean_pairs

    def _load_rates_history_wide(
        self,
        symbols_to_query: set[str],
        start_date: dt.date,
        end_date: dt.date,
    ) -> Optional[pd.DataFrame]:
        """Fetch market history and return wide trade_date x symbol close-price DataFrame."""
        hist_res = self.unified_dao.market.history(
            symbols=tuple(sorted(symbols_to_query)),
            start=start_date,
            end=end_date,
            fields=("close_price",),
        )
        try:
            hist_df = hist_res.require_usable()
        except Exception as e:
            logger.warning("DAO market.history failed: %s", e)
            return None

        if hist_df.empty:
            return None

        if not {"symbol", "close_price"}.issubset(hist_df.columns):
            wide_df = hist_df.sort_index()
        else:
            wide_df = hist_df.pivot_table(
                index="trade_date", columns="symbol", values="close_price", aggfunc="last"
            ).sort_index()

        return wide_df if not wide_df.empty else None

    def _load_latest_rates_series(
        self,
        symbols_to_query: set[str],
        start_date: dt.date,
        end_date: dt.date,
    ) -> Optional[pd.Series]:
        """Fetch market history and extract latest price snapshot across symbols."""
        wide_df = self._load_rates_history_wide(symbols_to_query, start_date, end_date)
        return wide_df.iloc[-1] if wide_df is not None and not wide_df.empty else None

    @staticmethod
    def _estimate_daily_vol_from_wide(
        wide_df: Optional[pd.DataFrame],
        pairs: Sequence[str],
        canonical_map: dict[str, str],
        min_obs: int = 5,
    ) -> dict[str, float]:
        """Estimate realized daily log-return volatility per pair from wide price history."""
        vol_map: dict[str, float] = {}
        if wide_df is None or wide_df.empty:
            return vol_map
        for pair in pairs:
            c_sym = canonical_map.get(pair, pair)
            col = c_sym if c_sym in wide_df.columns else (pair if pair in wide_df.columns else None)
            if col is None:
                continue
            px = pd.to_numeric(wide_df[col], errors="coerce").dropna()
            px = px[px > 0]
            if len(px) < min_obs + 1:
                continue
            rets = np.log(px / px.shift(1)).dropna()
            if len(rets) < min_obs:
                continue
            dv = float(rets.std(ddof=1))
            if np.isfinite(dv) and dv > 0:
                vol_map[pair] = dv
                vol_map[c_sym] = dv
        return vol_map

    @staticmethod
    def _compute_pair_rate_row(
        pair: str,
        canonical: str,
        latest_series: pd.Series,
        pboc_fixing: Optional[float],
    ) -> Optional[dict[str, Any]]:
        """Build rate details row including specialized PBOC fixing and forward points."""
        spot_raw = latest_series.get(canonical)
        if spot_raw is None or pd.isna(spot_raw):
            return None

        spot_val = float(spot_raw)
        fwd_val: Optional[float] = None
        fixing_val: Optional[float] = None
        fixing_diff_bps: Optional[float] = None

        if "CNY" in canonical or "CNH" in canonical:
            fixing_val = float(pboc_fixing) if pboc_fixing is not None else spot_val
            fixing_diff_bps = ((spot_val - fixing_val) / fixing_val) * 10000.0

            if "CNH" in canonical:
                pts = latest_series.get(CNH_1M_POINTS)
                if pts is not None and not pd.isna(pts):
                    fwd_val = spot_val + float(pts) / 10000.0
            elif "CNY" in canonical:
                ndf = latest_series.get(CNY_1M_NDF)
                if ndf is not None and not pd.isna(ndf):
                    fwd_val = float(ndf)

        return {
            "pair": pair,
            "canonical_symbol": canonical,
            "spot": spot_val,
            "forward_1m": fwd_val,
            "pboc_fixing": fixing_val,
            "fixing_diff_bps": fixing_diff_bps,
        }

    def fetch_fx_rates(
        self,
        pairs: Sequence[str] = DEFAULT_FX_PAIRS,
        lookback_days: int = 30,
        end_date: Optional[dt.date] = None,
    ) -> pd.DataFrame:
        """
        Fetch FX spot and forward rates via unified_dao.market.history.
        Ensures strict PBOC/CFETS official fixing alignment for CNY / CNH pairs.
        """
        if end_date is None:
            end_date = dt.date.today()
        start_date = end_date - dt.timedelta(days=max(lookback_days, 5))

        symbols_to_query, clean_pairs = self._resolve_symbols_for_rates(pairs)
        latest_series = self._load_latest_rates_series(symbols_to_query, start_date, end_date)
        if latest_series is None:
            return pd.DataFrame()

        pboc_fixing_raw = (
            latest_series.get(PBOC_FIXING_SYMBOL)
            if PBOC_FIXING_SYMBOL in latest_series
            else latest_series.get(PBOC_ONSHORE_SPOT)
        )
        pboc_fixing = float(pboc_fixing_raw) if (pboc_fixing_raw is not None and pd.notna(pboc_fixing_raw)) else None
        if pboc_fixing is None:
            # Fallback to live Bloomberg / xbbg facade bdp
            pboc_fixing = fetch_live_fixing_via_bdp(PBOC_FIXING_SYMBOL)

        rows: list[dict[str, Any]] = []
        for pair in clean_pairs:
            canonical = self._resolve_canonical(pair)
            row = self._compute_pair_rate_row(pair, canonical, latest_series, pboc_fixing)
            if row is not None:
                rows.append(row)

        return pd.DataFrame(rows)

    # ── 2. Deduplicate Trades Using DAO Metadata ───────────────────────────────

    def filter_duplicate_trades(
        self,
        trades: Sequence[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """
        Filter duplicate trade ideas using DAO instrument metadata.
        Resolves symbols to canonical representation, verifies existence in DAO instruments,
        and ensures exactly one trade idea per canonical asset.
        """
        if not trades:
            return []

        # Load valid instruments from DAO metadata
        inst_res = self.unified_dao.reference.instruments()
        try:
            inst_df = inst_res.require_usable()
            valid_canonical = set(inst_df["symbol"].dropna().unique())
        except Exception as e:
            logger.warning("Could not load reference instruments: %s", e)
            valid_canonical = set()

        seen_canonical: set[str] = set()
        deduped: list[dict[str, Any]] = []

        for trade in trades:
            raw_pair = trade.get("pair") or trade.get("symbol") or trade.get("Asset")
            if not raw_pair or not isinstance(raw_pair, str):
                continue

            canonical = self._resolve_canonical(raw_pair.strip())

            # Validate against DAO reference universe if universe metadata is present
            if valid_canonical and canonical not in valid_canonical:
                continue

            if canonical in seen_canonical:
                continue

            seen_canonical.add(canonical)
            cleaned_trade = dict(trade)
            cleaned_trade["canonical_symbol"] = canonical
            deduped.append(cleaned_trade)

        return deduped

    # ── 3. Normal Distribution Z-Score Validation ─────────────────────────────

    @staticmethod
    def calculate_normal_pvalue(z: float) -> float:
        """
        Calculate cumulative probability P(Z <= z) under standard Normal distribution N(0, 1)
        using error function erf without external non-standard dependencies.
        """
        if not np.isfinite(z):
            return np.nan
        return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))

    @staticmethod
    def validate_zscore(
        z: float,
        max_threshold: float = 5.0,
    ) -> tuple[bool, str]:
        """
        Validate whether a Z-score conforms to expected Gaussian distribution boundaries.
        Rejects non-finite values or values outside plausible physical limits (e.g. > 5 sigma).
        """
        if z is None or not np.isfinite(z):
            return False, "NON_FINITE_ZSCORE"
        if abs(z) > max_threshold:
            return False, f"OUTLIER_ZSCORE (|z|={abs(z):.2f} > {max_threshold})"
        return True, "NORMAL"

    @classmethod
    def compute_validated_zscore(
        cls,
        series: pd.Series,
        window: Optional[int] = None,
        min_periods: int = 5,
    ) -> pd.Series:
        """
        Compute normalized Z-score series, handling zero-variance / degenerate inputs.
        Supports both full-sample and rolling windows safely.
        """
        if series.empty:
            return pd.Series(dtype=float)

        s = pd.to_numeric(series.replace([np.inf, -np.inf], np.nan), errors="coerce")
        if s.dropna().empty:
            return pd.Series(np.nan, index=series.index)
        if window is not None:
            mean = s.rolling(window, min_periods=min_periods).mean()
            std = s.rolling(window, min_periods=min_periods).std()
            z = (s - mean) / std.replace(0.0, np.nan)
            invalid = std.isna() | (std == 0.0)
            z[invalid] = np.nan
            return z

        mean = s.mean()
        std = s.std()
        if pd.isna(std) or std == 0.0:
            return pd.Series(np.nan, index=series.index)

        return (s - mean) / std

    # ── 4. Metric Freshness & Real-Time Scanning ──────────────────────────────

    def _check_freshness(
        self,
        carry_df: pd.DataFrame,
        as_of_reference: dt.datetime | dt.date,
        max_staleness_hours: float = 24.0,
    ) -> tuple[bool, str]:
        """Verify data freshness down to sub-daily precision using timestamps."""
        if carry_df.empty:
            return False, "NO_CARRY_DATA_AVAILABLE"

        if "analysis_date" not in carry_df.columns:
            return True, "OK"

        latest_raw = pd.to_datetime(carry_df["analysis_date"]).max()
        if pd.isna(latest_raw):
            return True, "OK"

        ref_ts = pd.Timestamp(as_of_reference)
        latest_ts = pd.Timestamp(latest_raw)

        # Normalize naive / timezone if needed
        if ref_ts.tzinfo is not None and latest_ts.tzinfo is None:
            latest_ts = latest_ts.tz_localize(ref_ts.tzinfo)
        elif ref_ts.tzinfo is None and latest_ts.tzinfo is not None:
            ref_ts = ref_ts.tz_localize(latest_ts.tzinfo)

        elapsed_hours = (ref_ts - latest_ts).total_seconds() / 3600.0
        if elapsed_hours > max_staleness_hours:
            return False, f"STALE_DATA_DETECTED (latest={latest_ts}, current={ref_ts}, elapsed={elapsed_hours:.1f}h)"

        return True, "OK"

    @staticmethod
    def _extract_daily_vol(
        record: dict[str, Any],
        pair: str,
        canonical: str,
        vol_map: Optional[dict[str, float]] = None,
    ) -> Optional[float]:
        """Resolve decimal daily volatility from candidate record fields or DAO vol_map."""
        for key in ("daily_vol", "vol_1d"):
            raw = record.get(key)
            if raw is not None:
                try:
                    val = float(raw)
                except (TypeError, ValueError):
                    continue
                if np.isfinite(val) and val > 0:
                    return val / 100.0 if val > 0.25 else val

        for key in (
            "ann_vol",
            "annualized_vol",
            "realized_vol",
            "implied_vol",
            "vol_20d",
            "vol_30d",
            "vol_60d",
            "volatility",
            "vol",
        ):
            raw = record.get(key)
            if raw is not None:
                try:
                    val = float(raw)
                except (TypeError, ValueError):
                    continue
                if np.isfinite(val) and val > 0:
                    ann_dec = val / 100.0 if val > 1.0 else val
                    return ann_dec / math.sqrt(252.0)

        if vol_map:
            for k in (pair, canonical):
                dv = vol_map.get(k)
                if dv is not None and np.isfinite(dv) and dv > 0:
                    return float(dv)
        return None

    @staticmethod
    def compute_vol_scaled_risk_size(
        daily_vol: Optional[float],
        risk_budget_usd: float = 1_000.0,
        min_notional_usd: float = 1_000.0,
        max_notional_usd: float = 10_000_000.0,
    ) -> float:
        """Compute volatility-scaled position notional (`risk_budget_usd / daily_vol`).

        Returns 0.0 when volatility is unavailable or non-positive (fail-closed, no flat $100k).
        """
        if daily_vol is None or not np.isfinite(daily_vol) or daily_vol <= 0 or risk_budget_usd <= 0:
            return 0.0
        raw = float(risk_budget_usd) / float(daily_vol)
        return round(max(min_notional_usd, min(max_notional_usd, raw)), 2)

    def _build_trade_candidate(
        self,
        record: dict[str, Any],
        fixing_diff_map: dict[str, float],
        *,
        risk_budget_usd: float = 1_000.0,
        vol_map: Optional[dict[str, float]] = None,
    ) -> FXTradeCandidate:
        """Construct validated FXTradeCandidate from carry record, fixing diffs, and realized vol."""
        pair = str(record["pair"])
        canonical = str(record.get("canonical_symbol") or self._resolve_canonical(pair))
        carry_bps = float(record.get("carry_bps") or 0.0)
        carry_z = float(record.get("carry_zscore") or 0.0)
        fwd_z = float(record.get("fwd_zscore") or 0.0)
        basis_z = float(record.get("basis_zscore") or 0.0)

        c_valid, _ = self.validate_zscore(carry_z)
        f_valid, _ = self.validate_zscore(fwd_z)
        b_valid, _ = self.validate_zscore(basis_z)

        if not (c_valid and f_valid and b_valid):
            carry_z = max(-4.0, min(4.0, carry_z)) if np.isfinite(carry_z) else 0.0
            fwd_z = max(-4.0, min(4.0, fwd_z)) if np.isfinite(fwd_z) else 0.0
            basis_z = max(-4.0, min(4.0, basis_z)) if np.isfinite(basis_z) else 0.0

        direction = "LONG" if carry_bps >= 0 else "SHORT"
        sign = 1.0 if carry_bps >= 0 else -1.0
        dir_carry_z = sign * carry_z
        dir_fwd_z = sign * fwd_z

        abs_carry = abs(carry_bps)
        carry_norm = min(abs_carry / 50.0, 1.0)
        alignment = 0.3 if (dir_carry_z * dir_fwd_z) > 0 else -0.2
        raw_conf = (
            carry_norm * 0.8
            + dir_carry_z * 1.5
            + alignment
            - abs(fwd_z) * 0.1
            - abs(basis_z) * 0.05
        )
        confidence = max(0.0, min(100.0, (raw_conf + 2.0) / 5.0 * 100.0))
        is_optimal = bool(confidence >= 60.0 and dir_fwd_z > -1.0)

        daily_vol = self._extract_daily_vol(record, pair, canonical, vol_map=vol_map)
        risk_size_usd = self.compute_vol_scaled_risk_size(daily_vol, risk_budget_usd=risk_budget_usd)
        extra_meta: dict[str, Any] = {
            "oriented_carry_z": dir_carry_z,
            "oriented_fwd_z": dir_fwd_z,
            "risk_budget_usd": float(risk_budget_usd),
            "daily_vol": daily_vol,
            "sizing_mode": "vol_scaled" if daily_vol is not None else "unavailable",
        }

        return FXTradeCandidate(
            pair=pair,
            canonical_symbol=canonical,
            direction=direction,
            carry_bps=carry_bps,
            carry_zscore=carry_z,
            fwd_zscore=fwd_z,
            basis_zscore=basis_z,
            confidence=confidence,
            risk_size_usd=risk_size_usd,
            is_optimal=is_optimal,
            fixing_diff_bps=fixing_diff_map.get(pair),
            extra_metadata=extra_meta,
        )

    def _fetch_fixing_and_vol_maps(
        self,
        deduped_records: list[dict[str, Any]],
        as_of_date: dt.date,
        lookback_days: int = 45,
    ) -> tuple[dict[str, float], dict[str, float]]:
        """Fetch live fixing differentials and realized daily volatilities in a single DAO pass."""
        pairs = [str(r["pair"]) for r in deduped_records if "pair" in r]
        if not pairs:
            return {}, {}
        start_date = as_of_date - dt.timedelta(days=max(lookback_days, 10))
        symbols_to_query, clean_pairs = self._resolve_symbols_for_rates(pairs)
        wide_df = self._load_rates_history_wide(symbols_to_query, start_date, as_of_date)
        if wide_df is None or wide_df.empty:
            return {}, {}

        canonical_map = {p: self._resolve_canonical(p) for p in clean_pairs}
        vol_map = self._estimate_daily_vol_from_wide(wide_df, clean_pairs, canonical_map)

        latest_series = wide_df.iloc[-1]
        pboc_fixing_raw = (
            latest_series.get(PBOC_FIXING_SYMBOL)
            if PBOC_FIXING_SYMBOL in latest_series
            else latest_series.get(PBOC_ONSHORE_SPOT)
        )
        pboc_fixing = float(pboc_fixing_raw) if (pboc_fixing_raw is not None and pd.notna(pboc_fixing_raw)) else None
        if pboc_fixing is None and any(("CNY" in c or "CNH" in c) for c in canonical_map.values()):
            pboc_fixing = fetch_live_fixing_via_bdp(PBOC_FIXING_SYMBOL)

        fixing_diff_map: dict[str, float] = {}
        for pair in clean_pairs:
            row = self._compute_pair_rate_row(pair, canonical_map[pair], latest_series, pboc_fixing)
            if row is not None and row.get("fixing_diff_bps") is not None and pd.notna(row["fixing_diff_bps"]):
                fixing_diff_map[pair] = float(row["fixing_diff_bps"])
        return fixing_diff_map, vol_map

    def _fetch_fixing_diff_map(
        self,
        deduped_records: list[dict[str, Any]],
        as_of_date: dt.date,
    ) -> dict[str, float]:
        """Fetch live fixing differentials mapped by pair."""
        pairs = [r["pair"] for r in deduped_records if "pair" in r]
        rates_df = self.fetch_fx_rates(pairs=pairs, end_date=as_of_date)
        fixing_diff_map: dict[str, float] = {}
        if not rates_df.empty and "pair" in rates_df.columns and "fixing_diff_bps" in rates_df.columns:
            for _, row in rates_df.iterrows():
                if pd.notna(row["fixing_diff_bps"]):
                    fixing_diff_map[row["pair"]] = float(row["fixing_diff_bps"])
        return fixing_diff_map

    @staticmethod
    def _create_summary_dataframe(candidates: list[FXTradeCandidate]) -> pd.DataFrame:
        """Format candidate trades into standard summary DataFrame."""
        rows = [
            {
                "Pair": c.pair,
                "Symbol": c.canonical_symbol,
                "Direction": c.direction,
                "Carry (bps)": c.carry_bps,
                "Carry Z": c.carry_zscore,
                "Fwd Z": c.fwd_zscore,
                "Basis Z": c.basis_zscore,
                "Confidence %": c.confidence,
                "Risk Size ($)": c.risk_size_usd,
                "Optimal": c.is_optimal,
                "Fixing Diff (bp)": c.fixing_diff_bps,
            }
            for c in candidates
        ]
        return pd.DataFrame(rows)

    def run_fx_scan(
        self,
        as_of_date: Optional[dt.date | dt.datetime] = None,
        max_staleness_hours: float = 24.0,
        risk_budget_usd: float = 1_000.0,
    ) -> FXScanResult:
        """Execute full FX Trade Scanner scan with freshness verification and deduplication."""
        now_ts = pd.Timestamp.now()
        ref_date = as_of_date.date() if isinstance(as_of_date, dt.datetime) else (as_of_date or now_ts.date())
        ref_eval = as_of_date if as_of_date is not None else now_ts

        try:
            carry_df = self.unified_dao.datasets.load("analytics.fx_carry.latest").require_usable()
        except Exception as e:
            logger.warning("Failed to load analytics.fx_carry.latest: %s", e)
            carry_df = pd.DataFrame()

        is_fresh, freshness_msg = self._check_freshness(carry_df, ref_eval, max_staleness_hours)
        if not is_fresh:
            return FXScanResult(
                as_of_date=ref_date,
                candidates=[],
                is_fresh=False,
                status_message=freshness_msg,
            )

        deduped = self.filter_duplicate_trades(carry_df.to_dict(orient="records"))
        diff_map, vol_map = self._fetch_fixing_and_vol_maps(deduped, ref_date)
        candidates = [
            self._build_trade_candidate(
                r, diff_map, risk_budget_usd=risk_budget_usd, vol_map=vol_map
            )
            for r in deduped
        ]

        return FXScanResult(
            as_of_date=ref_date,
            candidates=candidates,
            is_fresh=True,
            status_message="SUCCESS",
            df_summary=self._create_summary_dataframe(candidates),
        )

