"""
Market Data Access Object and Synthetic Mock Engine for APAC Fixing Predictor.
Supports real Bloomberg / xbbg data feeds with seamless high-fidelity fallback
for HKD HIBOR, SGD SORA, and THB THOR benchmarks.
"""

from __future__ import annotations

import datetime
import logging
from typing import Any, Dict, Optional, Tuple, Union
import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

SUPPORTED_BENCHMARKS = {"HKD_HIBOR", "SGD_SORA", "THB_THOR"}

# Bloomberg Tickers Map
BBG_TICKERS = {
    "HKD_HIBOR": {
        "fixing": "HIHDO/N Index",
        "policy_rate": "HKBASE Index",
        "sofr": "SOFRRATE Index",
        "fx_spot": "USDHKD Curncy",
        "fx_fwd": "HKD1M Curncy",
        "aggregate_balance": "HKMABAL Index",
    },
    "SGD_SORA": {
        "fixing": "MASB3M Index",
        "policy_rate": "MASB3M Index",
        "sofr": "SOFRRATE Index",
        "fx_spot": "USDSGD Curncy",
        "fx_fwd": "SGD1M Curncy",
        "aggregate_balance": "MASRESRV Index",
    },
    "THB_THOR": {
        "fixing": "THB1M Index",
        "policy_rate": "THB1M Index",
        "sofr": "SOFRRATE Index",
        "fx_spot": "USDTHB Curncy",
        "fx_fwd": "THB1M Curncy",
        "aggregate_balance": "BOTREPOV Index",
    },
}

# Empirical Baseline Configurations for High-Fidelity Synthetic Simulation
SYNTHETIC_REGIMES = {
    "HKD_HIBOR": {
        "fixing_base": 4.65,
        "policy_rate": 4.75,
        "sofr": 4.82,
        "fx_spot": 7.7820,
        "fwd_points_pips": -12.5,  # -0.00125
        "aggregate_balance": 44.8,  # HKMA aggregate balance HK$ bn
        "vol": 0.06,
        "vwap_offset": -0.02,
        "volume_ratio": 0.65,
    },
    "SGD_SORA": {
        "fixing_base": 3.58,
        "policy_rate": 3.65,
        "sofr": 4.82,
        "fx_spot": 1.3280,
        "fwd_points_pips": -4.0,  # -0.0004
        "aggregate_balance": 18.5,  # MAS reserve metric SGD bn
        "vol": 0.045,
        "vwap_offset": 0.01,
        "volume_ratio": 0.72,
    },
    "THB_THOR": {
        "fixing_base": 2.48,
        "policy_rate": 2.50,
        "sofr": 4.82,
        "fx_spot": 35.65,
        "fwd_points_pips": -20.0,  # -0.020
        "aggregate_balance": 120.0,  # BOT repo auction volume THB bn
        "vol": 0.035,
        "vwap_offset": 0.01,
        "volume_ratio": 0.55,
    },
}


class FixingMarketDataAdapter:
    """
    Market Data Adapter for APAC Rates Fixing Predictor.

    Connects to Bloomberg (via xbbg) when available and automatically falls back
    to high-fidelity synthetic mock data when offline, unauthenticated, or in test environments.
    """

    def __init__(self, use_mock: bool = False):
        self.use_mock = use_mock

    def _normalize_benchmark(self, benchmark: str) -> str:
        """Validate and return normalized canonical benchmark key."""
        b_clean = benchmark.strip().upper()
        if b_clean not in SUPPORTED_BENCHMARKS:
            raise ValueError(
                f"Unsupported benchmark '{benchmark}'. Must be one of {sorted(list(SUPPORTED_BENCHMARKS))}"
            )
        return b_clean

    def get_latest_snapshot(self, benchmark: str) -> Dict[str, Any]:
        """
        Fetch latest intraday snapshot for a benchmark.

        Parameters
        ----------
        benchmark : str
            One of 'HKD_HIBOR', 'SGD_SORA', or 'THB_THOR'.

        Returns
        -------
        dict
            - benchmark: str
            - timestamp: datetime
            - fixing: float (current or last fixing rate, %)
            - policy_rate: float (%)
            - sofr: float (%)
            - fx_spot: float
            - fx_fwd: float (outright forward)
            - aggregate_balance: float (HKD bn or SGD/THB liquidity metric)
            - intraday_vwap: float (%)
            - intraday_volume_ratio: float (0.0 to 1.0)
        """
        norm_bm = self._normalize_benchmark(benchmark)

        if not self.use_mock:
            try:
                live_snapshot = self._fetch_bbg_snapshot(norm_bm)
                if live_snapshot is not None:
                    return live_snapshot
            except Exception as exc:
                logger.warning(
                    "Bloomberg snapshot failed for %s, falling back to synthetic engine: %s",
                    norm_bm,
                    exc,
                )

        return self._generate_synthetic_snapshot(norm_bm)

    def get_historical_series(
        self, benchmark: str, start_date: str, end_date: str
    ) -> pd.DataFrame:
        """
        Fetch historical time series for the specified benchmark and date range.

        Parameters
        ----------
        benchmark : str
            One of 'HKD_HIBOR', 'SGD_SORA', or 'THB_THOR'.
        start_date : str
            Start date formatted as 'YYYY-MM-DD'.
        end_date : str
            End date formatted as 'YYYY-MM-DD'.

        Returns
        -------
        pd.DataFrame
            DataFrame indexed by DatetimeIndex with columns:
            ['fixing', 'policy_rate', 'sofr', 'fx_spot', 'fx_fwd', 'aggregate_balance']
        """
        norm_bm = self._normalize_benchmark(benchmark)

        try:
            start_dt = pd.to_datetime(start_date)
            end_dt = pd.to_datetime(end_date)
        except Exception as exc:
            raise ValueError(f"Invalid date format: {exc}") from exc

        if start_dt > end_dt:
            raise ValueError(f"start_date ({start_date}) must be on or before end_date ({end_date})")

        if not self.use_mock:
            try:
                live_df = self._fetch_bbg_history(norm_bm, start_dt, end_dt)
                if live_df is not None and not live_df.empty:
                    return live_df
            except Exception as exc:
                logger.warning(
                    "Bloomberg history failed for %s, falling back to synthetic engine: %s",
                    norm_bm,
                    exc,
                )

        return self._generate_synthetic_series(norm_bm, start_dt, end_dt)

    def _fetch_bbg_snapshot(self, benchmark: str) -> Optional[Dict[str, Any]]:
        """Attempt to fetch live snapshot from Bloomberg via xbbg."""
        try:
            from xbbg import blp
        except ImportError:
            logger.debug("xbbg not installed; skipping Bloomberg snapshot.")
            return None

        tickers = BBG_TICKERS.get(benchmark, {})
        req_tkrs = list(tickers.values())

        try:
            df = blp.live(req_tkrs, flds=["PX_LAST"])
            if df is None or df.empty:
                return None

            now = datetime.datetime.now()
            piv = df["PX_LAST"] if "PX_LAST" in df else df

            def _get_val(tkr: str, default: float) -> float:
                try:
                    val = float(piv.loc[tkr])
                    return default if np.isnan(val) else val
                except Exception:
                    return default

            cfg = SYNTHETIC_REGIMES[benchmark]
            fixing = _get_val(tickers["fixing"], cfg["fixing_base"])
            policy_rate = _get_val(tickers["policy_rate"], cfg["policy_rate"])
            sofr = _get_val(tickers["sofr"], cfg["sofr"])
            fx_spot = _get_val(tickers["fx_spot"], cfg["fx_spot"])
            fx_fwd = _get_val(tickers["fx_fwd"], fx_spot + cfg["fwd_points_pips"] * 0.0001)
            aggregate_balance = _get_val(tickers["aggregate_balance"], cfg["aggregate_balance"])

            return {
                "benchmark": benchmark,
                "timestamp": now,
                "fixing": fixing,
                "policy_rate": policy_rate,
                "sofr": sofr,
                "fx_spot": fx_spot,
                "fx_fwd": fx_fwd,
                "aggregate_balance": aggregate_balance,
                "intraday_vwap": round(fixing + cfg["vwap_offset"], 4),
                "intraday_volume_ratio": cfg["volume_ratio"],
            }
        except Exception as exc:
            logger.debug("Error during xbbg live query: %s", exc)
            return None

    def _fetch_bbg_history(
        self, benchmark: str, start_dt: pd.Timestamp, end_dt: pd.Timestamp
    ) -> Optional[pd.DataFrame]:
        """Attempt to fetch historical daily series from Bloomberg via xbbg."""
        try:
            from xbbg import blp
        except ImportError:
            logger.debug("xbbg not installed; skipping Bloomberg history.")
            return None

        tickers = BBG_TICKERS.get(benchmark, {})
        req_tkrs = list(tickers.values())

        try:
            df = blp.bdh(
                req_tkrs,
                "PX_LAST",
                start_dt.strftime("%Y-%m-%d"),
                end_dt.strftime("%Y-%m-%d"),
            )
            if df is None or df.empty:
                return None

            pdf = df.to_pandas() if hasattr(df, "to_pandas") else df
            if pdf is None or pdf.empty:
                return None

            # Pivot to wide format with tickers as columns
            if isinstance(pdf.columns, pd.MultiIndex):
                pdf = pdf.droplevel(1, axis=1)

            res = pd.DataFrame(index=pd.to_datetime(pdf.index))
            res.index.name = "date"

            cfg = SYNTHETIC_REGIMES[benchmark]
            res["fixing"] = pdf[tickers["fixing"]].fillna(cfg["fixing_base"])
            res["policy_rate"] = pdf[tickers["policy_rate"]].fillna(cfg["policy_rate"])
            res["sofr"] = pdf[tickers["sofr"]].fillna(cfg["sofr"])
            res["fx_spot"] = pdf[tickers["fx_spot"]].fillna(cfg["fx_spot"])
            res["fx_fwd"] = pdf[tickers["fx_fwd"]].fillna(cfg["fx_spot"])
            res["aggregate_balance"] = pdf[tickers["aggregate_balance"]].fillna(cfg["aggregate_balance"])

            cols = ["fixing", "policy_rate", "sofr", "fx_spot", "fx_fwd", "aggregate_balance"]
            return res[cols].dropna()
        except Exception as exc:
            logger.debug("Error during xbbg bdh query: %s", exc)
            return None

    def _generate_synthetic_snapshot(self, benchmark: str) -> Dict[str, Any]:
        """Generate high-fidelity synthetic market snapshot."""
        cfg = SYNTHETIC_REGIMES[benchmark]
        now = datetime.datetime.now()

        # Small micro noise for realism
        seed = int(now.strftime("%Y%m%d%H")) + hash(benchmark) % 1000
        rng = np.random.RandomState(seed)
        noise = float(rng.normal(0, cfg["vol"] * 0.1))

        fixing = round(cfg["fixing_base"] + noise, 4)
        policy_rate = round(cfg["policy_rate"], 4)
        sofr = round(cfg["sofr"] + float(rng.normal(0, 0.01)), 4)
        fx_spot = round(cfg["fx_spot"] + float(rng.normal(0, cfg["fx_spot"] * 0.0005)), 4)
        fx_fwd = round(fx_spot + cfg["fwd_points_pips"] * 0.0001, 4)
        aggregate_balance = round(cfg["aggregate_balance"] + float(rng.normal(0, 0.5)), 2)
        intraday_vwap = round(fixing + cfg["vwap_offset"] + float(rng.normal(0, 0.005)), 4)
        intraday_volume_ratio = float(np.clip(cfg["volume_ratio"] + rng.uniform(-0.05, 0.05), 0.0, 1.0))

        return {
            "benchmark": benchmark,
            "timestamp": now,
            "fixing": fixing,
            "policy_rate": policy_rate,
            "sofr": sofr,
            "fx_spot": fx_spot,
            "fx_fwd": fx_fwd,
            "aggregate_balance": aggregate_balance,
            "intraday_vwap": intraday_vwap,
            "intraday_volume_ratio": round(intraday_volume_ratio, 4),
        }

    def _generate_synthetic_series(
        self, benchmark: str, start_dt: pd.Timestamp, end_dt: pd.Timestamp
    ) -> pd.DataFrame:
        """Generate stochastic, regime-consistent daily historical time series."""
        cfg = SYNTHETIC_REGIMES[benchmark]
        b_dates = pd.bdate_range(start=start_dt, end=end_dt)

        if len(b_dates) == 0:
            # Empty dataframe with expected columns
            df = pd.DataFrame(
                columns=["fixing", "policy_rate", "sofr", "fx_spot", "fx_fwd", "aggregate_balance"]
            )
            df.index = pd.DatetimeIndex([], name="date")
            return df

        records = []
        prev_fix = cfg["fixing_base"]

        for dt in b_dates:
            d = dt.date()
            is_month_end = (d + datetime.timedelta(days=1)).month != d.month
            is_quarter_end = is_month_end and d.month in (3, 6, 9, 12)
            turn_premium = 0.25 if is_quarter_end else (0.10 if is_month_end else 0.0)

            seed = int(d.strftime("%Y%m%d")) + hash(benchmark) % 10000
            rng = np.random.RandomState(seed)

            shock = float(rng.normal(0, cfg["vol"]))
            sofr = round(float(cfg["sofr"] + 0.04 * np.sin(dt.dayofyear / 20.0)), 4)
            policy = round(float(cfg["policy_rate"]), 4)

            # Mean reverting dynamic anchor
            anchor = 0.45 * policy + 0.25 * sofr + 0.30 * prev_fix + turn_premium
            fix = round(float(anchor + shock), 4)
            prev_fix = fix

            fx_spot = round(float(cfg["fx_spot"] + rng.normal(0, cfg["fx_spot"] * 0.001)), 4)
            fx_fwd = round(float(fx_spot + cfg["fwd_points_pips"] * 0.0001), 4)
            agg_bal = round(float(max(1.0, cfg["aggregate_balance"] + rng.normal(0, 1.0))), 2)

            records.append({
                "date": dt,
                "fixing": fix,
                "policy_rate": policy,
                "sofr": sofr,
                "fx_spot": fx_spot,
                "fx_fwd": fx_fwd,
                "aggregate_balance": agg_bal,
            })

        df = pd.DataFrame(records)
        df["date"] = pd.to_datetime(df["date"])
        df.set_index("date", inplace=True)
        return df
