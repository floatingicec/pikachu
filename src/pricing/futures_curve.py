import datetime
import logging
from typing import Any, Dict, List, Optional, Sequence

import numpy as np
import pandas as pd

from src.data import dao, unified_dao
from src.data.access.types import AccessPolicy

logger = logging.getLogger(__name__)

# Authentic exchange active-contract calendar spacing (average calendar days per generic Bloomberg roll step)
CONTRACT_STEP_DAYS: Dict[str, float] = {
    "CL": 30.4375,  # WTI: 12 monthly contracts/yr
    "CO": 30.4375,  # Brent: 12 monthly contracts/yr
    "HG": 30.4375,  # Copper: 12 monthly contracts/yr
    "NG": 30.4375,  # Natural Gas: 12 monthly contracts/yr
    "GC": 60.875,   # Gold: 6 active bi-monthly cycle contracts/yr (Feb/Apr/Jun/Aug/Oct/Dec)
    "SI": 73.05,    # Silver: 5 main cycle contracts/yr (Mar/May/Jul/Sep/Dec)
    "C": 73.05,     # Corn: 5 active contracts/yr (Mar/May/Jul/Sep/Dec)
    "S": 52.18,     # Soybeans: 7 active contracts/yr (Jan/Mar/May/Jul/Aug/Sep/Nov)
}


class FuturesCurvePricer:
    """
    Handles fetching and analyzing futures curves (strips),
    contango/backwardation, calendar spreads, and roll yield.
    """

    def __init__(self, *, data_access=dao):
        self._dao = data_access

    @staticmethod
    def _infer_prefix_and_step(curve_df: pd.DataFrame) -> tuple[str, float]:
        if isinstance(curve_df, pd.DataFrame):
            pref = str(curve_df.attrs.get("commodity_prefix", "")).strip().upper()
            step = curve_df.attrs.get("step_days")
            if step is not None and float(step) > 0:
                return pref, float(step)
            if "Contract" in curve_df.columns and not curve_df.empty:
                c0 = str(curve_df["Contract"].iloc[0]).split()[0].rstrip("0123456789").upper()
                return c0, CONTRACT_STEP_DAYS.get(c0, 30.4375)
        return "", 30.4375

    _LOOKBACK_WINDOWS_DAYS: tuple[int, ...] = (14, 35)

    def _query_strip_frame(
        self,
        symbols: Sequence[str],
        start_d: datetime.date,
        end_d: datetime.date,
        now_utc: datetime.datetime,
    ) -> tuple[Optional[pd.DataFrame], Optional[Exception]]:
        """Query canonical history for a strip chunk, preserving any DAO error."""
        if not symbols:
            return None, None
        try:
            try:
                from src.data.access.live_helpers import load_live_history
                res = load_live_history(
                    self._dao,
                    symbols=tuple(symbols),
                    start=start_d,
                    end=end_d,
                )
                df_hist = res.data if getattr(res, "data", None) is not None else res.require_usable()
            except TypeError:
                df_hist = self._dao.market.history(
                    symbols=tuple(symbols),
                    start=start_d,
                    end=end_d,
                    policy=AccessPolicy.ANALYSIS,
                ).require_usable()
        except Exception as exc:
            return None, exc

        if df_hist is None or getattr(df_hist, "empty", True):
            return None, None
        return df_hist, None

    def _fetch_strip_for_window(
        self,
        tickers: list[str],
        start_d: datetime.date,
        end_d: datetime.date,
        now_utc: datetime.datetime,
    ) -> tuple[Optional[pd.DataFrame], Optional[Exception]]:
        """Fetch full 12-contract strip, salvaging active sub-strips if tail contracts are absent."""
        df_full, err_full = self._query_strip_frame(tickers, start_d, end_d, now_utc)
        if df_full is not None and not df_full.empty:
            avail = [t for t in tickers if t in df_full.columns]
            if len(avail) >= 2:
                return df_full, None

        # Partial-strip salvage: when back contracts (e.g. GC7..GC12) are absent from canonical DB,
        # batch queries reject the entire 12-symbol request with MISSING_REQUIRED_SYMBOL.
        # Probe the active front-6 strip first, then contiguous tail contracts or binary salvage.
        parts: list[pd.DataFrame] = []
        front_n = min(6, len(tickers))
        df_front, _ = self._query_strip_frame(tickers[:front_n], start_d, end_d, now_utc)
        if df_front is not None and not df_front.empty:
            parts.append(df_front)
            # Probe contiguous tail contracts (stop at first missing contract)
            for sym in tickers[front_n:]:
                df_tail, _ = self._query_strip_frame([sym], start_d, end_d, now_utc)
                if df_tail is None or df_tail.empty:
                    break
                parts.append(df_tail)
        else:
            # Front-6 itself had a gap; probe front contracts individually (stop early if front-2 both absent)
            for idx, sym in enumerate(tickers[:front_n]):
                df_one, _ = self._query_strip_frame([sym], start_d, end_d, now_utc)
                if df_one is not None and not df_one.empty:
                    parts.append(df_one)
                elif idx == 1 and not parts:
                    break

        if not parts:
            return None, err_full
        combined = pd.concat(parts, axis=1)
        combined = combined.loc[:, ~combined.columns.duplicated()]
        return combined, err_full

    @staticmethod
    def _extract_latest_strip_prices(
        df_hist: pd.DataFrame,
        tickers: list[str],
    ) -> tuple[list[str], list[float], Any]:
        """Extract latest synchronous positive cross-section (>= 2 contracts), avoiding mixed-date distortions."""
        avail_tickers = [t for t in tickers if t in df_hist.columns]
        if len(avail_tickers) < 2:
            return [], [], None

        numeric = df_hist.loc[:, avail_tickers].apply(pd.to_numeric, errors="coerce")
        numeric = numeric.where(np.isfinite(numeric) & (numeric > 0.0))

        # Prefer the latest observation date where >= 2 contracts have simultaneous valid quotes
        # so roll yields are never distorted by mixing a fresh front contract with a stale back strip.
        sync_rows = numeric.loc[numeric.notna().sum(axis=1) >= 2]
        if not sync_rows.empty:
            snap_ts = sync_rows.index[-1]
            latest = sync_rows.iloc[-1].dropna()
        else:
            snap_ts = numeric.index[-1]
            latest = numeric.ffill().iloc[-1].dropna()

        valid_tickers = [
            t for t in avail_tickers
            if t in latest.index and np.isfinite(float(latest[t])) and float(latest[t]) > 0.0
        ]
        prices = [float(latest[t]) for t in valid_tickers]
        return valid_tickers, prices, snap_ts

    def get_futures_curve(self, commodity: str, date: Optional[datetime.date] = None) -> pd.DataFrame:
        """
        Fetches a real futures curve from UnifiedDAO using BACKTEST + knowledge_cutoff.
        """
        COMMODITY_PREFIX_MAP = {
            "GOLD": "GC", "XAU": "GC", "SILVER": "SI", "XAG": "SI",
            "COPPER": "HG", "WTI": "CL", "CRUDE": "CL", "BRENT": "CO",
            "NATGAS": "NG", "NATURAL GAS": "NG", "CORN": "C ", "SOYBEANS": "S ",
        }
        comm_clean = str(commodity or "").strip().upper()
        if comm_clean in COMMODITY_PREFIX_MAP:
            base = COMMODITY_PREFIX_MAP[comm_clean].strip()
        else:
            prefix = commodity
            if hasattr(self._dao, "registry") and hasattr(self._dao.registry, "resolve_ticker"):
                prefix = self._dao.registry.resolve_ticker(commodity)
            if prefix == commodity or "Comdty" not in prefix:
                from src.data.access.reference import resolve_canonical_symbol
                prefix = resolve_canonical_symbol(commodity)
            base = prefix.split(" ")[0].rstrip("1234567890")
            if not base or base.upper() in COMMODITY_PREFIX_MAP:
                base = COMMODITY_PREFIX_MAP.get(base.upper(), commodity.split(" ")[0].rstrip("1234567890")).strip()

        tickers = [f"{base}{i} Comdty" for i in range(1, 13)]
        today = datetime.date.today()
        end_d = date or today
        now_utc = datetime.datetime.now(datetime.timezone.utc)

        df_hist: Optional[pd.DataFrame] = None
        valid_tickers: list[str] = []
        prices: list[float] = []
        snap_ts: Any = None
        last_exc: Optional[Exception] = None

        for lookback_days in self._LOOKBACK_WINDOWS_DAYS:
            start_d = end_d - datetime.timedelta(days=lookback_days)
            cand_df, cand_exc = self._fetch_strip_for_window(tickers, start_d, end_d, now_utc)
            if cand_exc is not None:
                last_exc = cand_exc
            if cand_df is None or cand_df.empty:
                continue
            cand_tickers, cand_prices, cand_ts = self._extract_latest_strip_prices(cand_df, tickers)
            if len(cand_tickers) >= 2:
                df_hist = cand_df
                valid_tickers = cand_tickers
                prices = cand_prices
                snap_ts = cand_ts
                break

        if df_hist is None or df_hist.empty:
            if last_exc is not None:
                raise last_exc
            raise RuntimeError("Canonical futures strip is unavailable for " + base)

        if len(valid_tickers) < 2:
            raise RuntimeError("Canonical futures strip has fewer than 2 active contracts: " + base)

        step_days = CONTRACT_STEP_DAYS.get(base.upper(), 30.4375)
        offsets = [int(t.split()[0][len(base):]) - 1 if t.split()[0][len(base):].isdigit() else idx for idx, t in enumerate(valid_tickers)]
        est_days = [round(o * step_days, 1) for o in offsets]

        latest_date = snap_ts if snap_ts is not None else df_hist.index[-1]
        if hasattr(latest_date, "date"):
            asof_str = latest_date.date().isoformat()
        elif hasattr(latest_date, "strftime"):
            asof_str = latest_date.strftime("%Y-%m-%d")
        else:
            asof_str = str(latest_date)[:10]

        res_df = pd.DataFrame({
            "Contract": valid_tickers,
            "Price": [round(p, 4) for p in prices],
            "Month_Offset": offsets,
            "Est_Days_To_Roll": est_days,
        })
        res_df.attrs["asof_date"] = asof_str
        res_df.attrs["step_days"] = step_days
        res_df.attrs["commodity_prefix"] = base.upper()
        return res_df

    def calculate_roll_yield(
        self,
        curve_df: pd.DataFrame,
        months_out: int = 1,
        days_between: Optional[int] = None,
    ) -> float:
        """
        Calculates annualized roll yield normalized by actual contract-cycle calendar days (ACT/365.25).
        Accounts for bi-monthly Gold (GC ~60.875d/index) & seasonal Ag cycles rather than assuming 1M per step.
        """
        if len(curve_df) <= months_out or "Price" not in curve_df.columns:
            return 0.0

        p1 = float(curve_df.iloc[0]["Price"])
        p2 = float(curve_df.iloc[months_out]["Price"])
        if p1 <= 0:
            return 0.0

        if days_between is not None and days_between > 0:
            actual_days = float(days_between)
        elif "Est_Days_To_Roll" in curve_df.columns and float(curve_df.iloc[months_out]["Est_Days_To_Roll"]) > 0:
            actual_days = float(curve_df.iloc[months_out]["Est_Days_To_Roll"]) - float(curve_df.iloc[0]["Est_Days_To_Roll"])
        else:
            _, step_days = self._infer_prefix_and_step(curve_df)
            actual_days = float(months_out) * step_days

        ann_factor = 365.25 / max(1.0, actual_days)
        return float(-((p2 - p1) / p1) * ann_factor)

    def calculate_roll_yield_breakdown(self, curve_df: pd.DataFrame) -> dict[str, Any]:
        """Returns prompt spread, contract-cycle day-count info, and annualized roll yields."""
        if curve_df.empty or len(curve_df) < 2 or "Price" not in curve_df.columns:
            return {
                "1M_roll_yield_ann": 0.0,
                "3M_roll_yield_ann": 0.0,
                "12M_roll_yield_ann": 0.0,
                "estimated_convenience_yield": 0.0,
                "prompt_spread": 0.0,
                "front_contract": "",
                "second_contract": "",
                "step_days": 30.4375,
            }
        _, step_days = self._infer_prefix_and_step(curve_df)
        p1 = float(curve_df.iloc[0]["Price"])
        p2 = float(curve_df.iloc[1]["Price"])
        idx3 = min(3, len(curve_df) - 1)
        idx12 = min(11, len(curve_df) - 1)
        ry1 = self.calculate_roll_yield(curve_df, months_out=1)
        ry3 = self.calculate_roll_yield(curve_df, months_out=idx3)
        ry12 = self.calculate_roll_yield(curve_df, months_out=idx12)
        return {
            "1M_roll_yield_ann": ry1,
            "3M_roll_yield_ann": ry3,
            "12M_roll_yield_ann": ry12,
            "estimated_convenience_yield": max(0.0, ry1),
            "prompt_spread": round(p1 - p2, 4),
            "front_contract": str(curve_df.iloc[0]["Contract"]),
            "second_contract": str(curve_df.iloc[1]["Contract"]),
            "third_step_contract": str(curve_df.iloc[idx3]["Contract"]),
            "step_days": round(step_days, 2),
        }

    def get_curve_state(self, curve_df: pd.DataFrame) -> str:
        """Determines if the curve is in contango or backwardation."""
        if len(curve_df) < 3 or "Price" not in curve_df.columns:
            return "Unknown"
        p_front = float(curve_df.iloc[0]["Price"])
        p_back = float(curve_df.iloc[min(5, len(curve_df) - 1)]["Price"])
        if p_back > p_front * 1.005:
            return "Contango"
        if p_front > p_back * 1.005:
            return "Backwardation"
        return "Flat/Mixed"
