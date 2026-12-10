from __future__ import annotations
"""
FXAnalyticsEngine - unified FX analytics engine.

This module is the long-term home for FX spot, forwards, vol, carry, and
vol-carry analytics.
"""

import datetime as _dt
import itertools
from typing import Iterable

import numpy as np
import pandas as pd

from src.core.cfg_base import get_fx_vol_ticker
from src.data import dao
from src.risk.vol_analyzer import VolAnalyzer, get_vol_analyzer as _get_vol_analyzer
from src.risk.vol_carry_analyzer import (
    compute_vol_carry_correlation as _compute_vol_carry_correlation,
    fetch_spot_returns as _fetch_spot_returns,
    get_vol_carry_history as _get_vol_carry_history,
)


def _month_label(months: int) -> str:
    return f"{months // 12}y" if months % 12 == 0 and months >= 12 else f"{months}m"


def _months_to_days(months: int) -> float:
    return months * 365.0 / 12.0


def _interpolate_atm_vol(latest_vols: dict[int, float], months: int) -> float:
    """Interpolate ATM vol by total variance across maturity months."""
    if months in latest_vols:
        return float(latest_vols[months])

    clean_points = sorted(
        (int(maturity), float(vol))
        for maturity, vol in latest_vols.items()
        if int(maturity) > 0 and not pd.isna(vol)
    )
    if len(clean_points) < 2:
        return np.nan

    maturities = np.array([maturity for maturity, _ in clean_points], dtype=float)
    if months < maturities.min() or months > maturities.max():
        return np.nan

    times = np.array([_months_to_days(int(maturity)) / 365.0 for maturity in maturities], dtype=float)
    total_vars = np.array([(vol / 100.0) ** 2 * time for (_, vol), time in zip(clean_points, times)], dtype=float)
    target_time = _months_to_days(months) / 365.0
    target_total_var = np.interp(target_time, times, total_vars)
    if target_time <= 0 or target_total_var < 0:
        return np.nan
    return float(np.sqrt(target_total_var / target_time) * 100.0)


def _latest_percentile(series: pd.Series) -> float:
    clean = pd.to_numeric(series, errors="coerce").dropna()
    if clean.empty:
        return np.nan
    current = clean.iloc[-1]
    return float((clean <= current).mean() * 100.0)


def _normalise_list(values: Iterable[int] | None, default: list[int]) -> list[int]:
    if values is None:
        return default
    return [int(value) for value in values]


def _ensure_surface_numeric(surfaces: pd.DataFrame) -> pd.DataFrame:
    df = surfaces.copy()
    for col in ["atm_vol", "rr_25_vol", "bf_25_vol", "rr_10_vol", "bf_10_vol"]:
        if col not in df.columns:
            df[col] = np.nan
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df["surface_date"] = pd.to_datetime(df["surface_date"], errors="coerce")
    return df


def _derive_smile_points(df: pd.DataFrame) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "date": df["surface_date"].values,
            "10P": df["atm_vol"] + df["bf_10_vol"] - 0.5 * df["rr_10_vol"],
            "25P": df["atm_vol"] + df["bf_25_vol"] - 0.5 * df["rr_25_vol"],
            "DN": df["atm_vol"],
            "25C": df["atm_vol"] + df["bf_25_vol"] + 0.5 * df["rr_25_vol"],
            "10C": df["atm_vol"] + df["bf_10_vol"] + 0.5 * df["rr_10_vol"],
            "25RR": df["rr_25_vol"],
        }
    )


class FXAnalyticsEngine(VolAnalyzer):
    def __init__(self, *, data_access=dao):
        super().__init__(data_access=data_access)
    """Compatibility-first FX analytics engine shell."""

    def fetch_spot_returns(self, pairs, lookback_days: int = 365):
        return _fetch_spot_returns(pairs, lookback_days)

    def compute_vol_carry_correlation(self, carry_df, spot_returns_df):
        return _compute_vol_carry_correlation(carry_df, spot_returns_df)

    def get_vol_carry_history(self, lookback_days: int = 365):
        return _get_vol_carry_history(lookback_days)

    def compute_forward_vol_grid(
        self,
        pair: str,
        start_months: list[int] | None = None,
        tenor_months: list[int] | None = None,
        lookback: int = 370,
    ) -> pd.DataFrame:
        """Build a current forward-vol grid: rows are forward starts, columns are forward windows."""
        starts = _normalise_list(start_months, [0, 1, 3, 6, 9, 12, 24])
        tenors = _normalise_list(tenor_months, [1, 3, 6, 9, 12, 24])
        standard_maturities = [1, 2, 3, 6, 9, 12, 18, 24]
        requested_maturities = {
            months
            for start in starts
            for months in ([start] if start > 0 else []) + [start + tenor for tenor in tenors]
            if months > 0
        }
        required_maturities = sorted(set(standard_maturities) | requested_maturities)

        implied = self.fetch_implied_vol([pair], required_maturities, lookback=lookback)
        latest_vols: dict[int, float] = {}
        for months, df in implied.items():
            if df is None or df.empty or pair not in df.columns:
                continue
            series = pd.to_numeric(df[pair], errors="coerce").dropna()
            if not series.empty:
                latest_vols[int(months)] = float(series.iloc[-1])

        rows = {}
        for start in starts:
            row = {}
            start_vol = _interpolate_atm_vol(latest_vols, start) if start > 0 else np.nan
            for tenor in tenors:
                end = start + tenor
                end_vol = _interpolate_atm_vol(latest_vols, end)
                if pd.isna(end_vol):
                    row[_month_label(tenor)] = np.nan
                elif start == 0:
                    row[_month_label(tenor)] = round(end_vol, 2)
                elif pd.isna(start_vol):
                    row[_month_label(tenor)] = np.nan
                else:
                    fva = self.calc_fva(start_vol, _months_to_days(start), end_vol, _months_to_days(end))
                    row[_month_label(tenor)] = round(float(fva), 2) if not pd.isna(fva) else np.nan
            rows["Spot" if start == 0 else _month_label(start)] = row

        return pd.DataFrame.from_dict(rows, orient="index", columns=[_month_label(t) for t in tenors])

    def compute_fva_history(
        self,
        pair: str,
        start_months: int,
        tenor_months: int,
        comparison_months: int | None = None,
        lookback: int = 3650,
    ) -> dict:
        """Return historical forward-vol analysis for charts like 9m3m FVA versus 3m vol."""
        end_months = int(start_months) + int(tenor_months)
        comparison_months = int(comparison_months or tenor_months)
        needed = sorted({int(start_months), end_months, comparison_months})
        implied = self.fetch_implied_vol([pair], needed, lookback=lookback)

        start_df = implied.get(int(start_months), pd.DataFrame())
        end_df = implied.get(end_months, pd.DataFrame())
        comp_df = implied.get(comparison_months, pd.DataFrame())
        if any(df is None or df.empty or pair not in df.columns for df in [start_df, end_df, comp_df]):
            return {
                "pair": pair,
                "label": f"{_month_label(start_months)}{_month_label(tenor_months)}",
                "current_percentile": np.nan,
                "history": pd.DataFrame(),
            }

        start_series = pd.to_numeric(start_df[pair], errors="coerce")
        end_series = pd.to_numeric(end_df[pair], errors="coerce")
        comp_series = pd.to_numeric(comp_df[pair], errors="coerce")
        idx = start_series.dropna().index.intersection(end_series.dropna().index).intersection(comp_series.dropna().index)
        if len(idx) == 0:
            return {
                "pair": pair,
                "label": f"{_month_label(start_months)}{_month_label(tenor_months)}",
                "current_percentile": np.nan,
                "history": pd.DataFrame(),
            }

        label = f"{_month_label(start_months)}{_month_label(tenor_months)}"
        fva = self.calc_fva(
            start_series.loc[idx],
            _months_to_days(int(start_months)),
            end_series.loc[idx],
            _months_to_days(end_months),
        )
        current = pd.to_numeric(pd.Series(fva, index=idx), errors="coerce").dropna().iloc[-1]
        history = pd.DataFrame(
            {
                "date": idx,
                f"{_month_label(comparison_months)} Vol": comp_series.loc[idx].values,
                f"{label} FVA": pd.Series(fva, index=idx).values,
                f"Current {label} FVA": current,
            }
        )
        return {
            "pair": pair,
            "label": label,
            "current_percentile": _latest_percentile(history[f"{label} FVA"]),
            "history": history,
        }

    def compute_term_structure_cross_section(
        self,
        pairs: list[str],
        short_months: int = 1,
        long_months: int = 12,
        lookback_years: int = 10,
    ) -> pd.DataFrame:
        """Cross-pair term-structure scatter data: vol percentile versus curve slope."""
        implied = self.fetch_implied_vol(pairs, [short_months, long_months], lookback=lookback_years * 365)
        short_df = implied.get(short_months, pd.DataFrame())
        long_df = implied.get(long_months, pd.DataFrame())
        if short_df is None or long_df is None or short_df.empty or long_df.empty:
            return pd.DataFrame()

        rows = []
        for pair in pairs:
            if pair not in short_df.columns or pair not in long_df.columns:
                continue
            short_series = pd.to_numeric(short_df[pair], errors="coerce").dropna()
            long_series = pd.to_numeric(long_df[pair], errors="coerce").dropna()
            idx = short_series.index.intersection(long_series.index)
            if len(idx) == 0:
                continue
            short_current = float(short_series.loc[idx].iloc[-1])
            long_current = float(long_series.loc[idx].iloc[-1])
            if short_current == 0:
                slope_pct = np.nan
            else:
                slope_pct = (long_current - short_current) / short_current * 100.0
            rows.append(
                {
                    "Pair": pair,
                    f"{_month_label(short_months)} Vol": round(short_current, 2),
                    f"{_month_label(long_months)} Vol": round(long_current, 2),
                    f"{_month_label(short_months)} Vol Percentile": round(_latest_percentile(short_series.loc[idx]), 2),
                    f"{_month_label(long_months)}-{_month_label(short_months)} Slope % of {_month_label(short_months)}": round(slope_pct, 2)
                    if not pd.isna(slope_pct)
                    else np.nan,
                }
            )

        result = pd.DataFrame(rows)
        if result.empty:
            return result

        x_col = f"{_month_label(short_months)} Vol Percentile"
        y_col = f"{_month_label(long_months)}-{_month_label(short_months)} Slope % of {_month_label(short_months)}"
        valid = result[[x_col, y_col]].dropna()
        if len(valid) >= 2:
            slope, intercept = np.polyfit(valid[x_col], valid[y_col], 1)
            result["Trendline"] = result[x_col] * slope + intercept
            result["Trend Residual"] = result[y_col] - result["Trendline"]
        else:
            result["Trendline"] = np.nan
            result["Trend Residual"] = np.nan
        return result

    def fetch_smile_surface_history(
        self,
        pairs: list[str],
        tenor: str = "1Y",
        lookback_years: int = 10,
        include_10d: bool = False,
    ) -> pd.DataFrame:
        db_frame = self._fetch_smile_surface_history_from_db(
            pairs, tenor, lookback_years
        )
        if getattr(self, "_fetch_live_data", True) is False:
            return db_frame

        tenors = [tenor.upper()]
        tickers = []
        ticker_meta = {}
        for pair in pairs:
            for tenor_label in tenors:
                specs = [("atm_vol", "ATM", "25"), ("rr_25_vol", "RR", "25"), ("bf_25_vol", "BF", "25")]
                if include_10d:
                    specs.extend([("rr_10_vol", "RR", "10"), ("bf_10_vol", "BF", "10")])
                for metric, quote_type, delta in specs:
                    ticker = get_fx_vol_ticker(pair, tenor_label, quote_type, delta)
                    tickers.append(ticker)
                    ticker_meta[ticker] = (pair, tenor_label, metric)

        start = (_dt.datetime.now() - _dt.timedelta(days=lookback_years * 365)).date()
        end = _dt.datetime.now().date()
        try:
            from src.data.access.types import AccessPolicy
            df_raw = self._dao.market.history(
                symbols=tuple(tickers),
                start=start,
                end=end,
                policy=AccessPolicy.ANALYSIS,
            ).require_usable()
        except Exception:
            return db_frame

        if df_raw is None or df_raw.empty:
            return db_frame

        df = df_raw.reset_index()
        date_col = next((c for c in ["date", "datetime", "trade_date", "index", "Date"] if c in df.columns), df.columns[0])
        if date_col != "date":
            df = df.rename(columns={date_col: "date"})

        # Vectorized shaping from Wide (Tickers as columns) to Long to Pivot (Tenors as rows, Metrics as columns)
        melted = df.melt(id_vars="date", var_name="ticker", value_name="value")

        # Build a mapping dataframe from ticker_meta
        meta_df = pd.DataFrame.from_dict(
            ticker_meta,
            orient="index",
            columns=["pair", "tenor", "metric"]
        )
        meta_df.index.name = "ticker"

        # Merge the metadata to align with tickers
        merged = melted.merge(meta_df, on="ticker", how="inner")

        # Pivot it to have pair, tenor, surface_date on index and metrics on columns
        pivoted = merged.pivot_table(
            index=["pair", "tenor", "date"],
            columns="metric",
            values="value",
            aggfunc="first"
        ).reset_index()
        pivoted = pivoted.rename(columns={"date": "surface_date"})
        pivoted.columns.name = None

        live_frame = pivoted

        if db_frame.empty:
            return live_frame
        return pd.concat([db_frame, live_frame], ignore_index=True)

    def _fetch_smile_surface_history_from_db(
        self,
        pairs: list[str],
        tenor: str,
        lookback_years: int,
    ) -> pd.DataFrame:
        start_date = (_dt.datetime.now() - _dt.timedelta(days=lookback_years * 365)).date().isoformat()
        try:
            res = self._dao.datasets.load(
                "fx.vol_surfaces.history",
                filters={"tenor": tenor.upper(), "start_date": start_date},
            ).require_usable()
            if res is None or res.empty:
                return pd.DataFrame()
            if pairs:
                res = res[res["pair"].isin(pairs)].copy()
            return res
        except Exception:
            return pd.DataFrame()

    def compute_smile_percentile_heatmap(
        self,
        pairs: list[str],
        tenor: str = "1Y",
        lookback_years: int = 10,
    ) -> pd.DataFrame:
        """Return percentile heatmap columns for 10P/25P/DN/25C/10C smile points."""
        surfaces = self.fetch_smile_surface_history(pairs, tenor=tenor, lookback_years=lookback_years)
        if surfaces.empty:
            return pd.DataFrame(columns=["Pair", "10P", "25P", "DN", "25C", "10C"])

        surfaces = _ensure_surface_numeric(surfaces)
        surfaces = surfaces[surfaces["tenor"].str.upper() == tenor.upper()].sort_values(["pair", "surface_date"])
        if surfaces.empty:
            return pd.DataFrame(columns=["Pair", "10P", "25P", "DN", "25C", "10C"])

        smile = _derive_smile_points(surfaces)
        smile["Pair"] = surfaces["pair"].values

        def calc_pcts(group):
            group = group.drop(columns=["Pair"], errors="ignore")
            res = {}
            for col in group.columns:
                clean = pd.to_numeric(group[col], errors="coerce").dropna()
                if clean.empty:
                    res[col] = np.nan
                else:
                    current = clean.iloc[-1]
                    res[col] = float((clean <= current).mean() * 100.0)
            return pd.Series(res)

        cols = ["10P", "25P", "DN", "25C", "10C"]
        pcts = smile.groupby("Pair")[cols].apply(calc_pcts).round(2).reset_index()
        pcts["Pair"] = pd.Categorical(pcts["Pair"], categories=pairs, ordered=True)
        return pcts.sort_values("Pair").dropna(subset=["Pair"]).reset_index(drop=True)

    def compute_butterfly_percentiles(
        self,
        pairs: list[str],
        lookback_years: int = 1,
    ) -> pd.DataFrame:
        """Calculate 25d BF levels and BF/ATM % ratios along with their 1Y percentiles.
        
        Returns a DataFrame with columns:
        [Pair, 1M BF, 1M BF Pct, 1M Ratio %, 1M Ratio Pct, 1Y BF, 1Y BF Pct, 1Y Ratio %, 1Y Ratio Pct]
        """
        df_1m = self.fetch_smile_surface_history(pairs, tenor="1M", lookback_years=lookback_years)
        df_1y = self.fetch_smile_surface_history(pairs, tenor="1Y", lookback_years=lookback_years)

        def get_metrics(df, prefix="1M"):
            if df is None or df.empty:
                return pd.DataFrame(columns=["Pair", f"{prefix} BF", f"{prefix} BF Pct", f"{prefix} Ratio %", f"{prefix} Ratio Pct"])
            
            df = df.copy()
            df["bf_25_vol"] = pd.to_numeric(df["bf_25_vol"], errors="coerce")
            df["atm_vol"] = pd.to_numeric(df["atm_vol"], errors="coerce")
            df = df.dropna(subset=["bf_25_vol", "atm_vol"])
            
            if df.empty:
                return pd.DataFrame(columns=["Pair", f"{prefix} BF", f"{prefix} BF Pct", f"{prefix} Ratio %", f"{prefix} Ratio Pct"])
            
            df["ratio"] = (df["bf_25_vol"] / df["atm_vol"]) * 100.0
            df = df.sort_values(["pair", "surface_date"])
            
            def calc_group(group):
                bf_clean = group["bf_25_vol"].dropna()
                r_clean = group["ratio"].dropna()
                
                if bf_clean.empty or r_clean.empty:
                    return pd.Series({
                        f"{prefix} BF": np.nan, 
                        f"{prefix} BF Pct": np.nan, 
                        f"{prefix} Ratio %": np.nan, 
                        f"{prefix} Ratio Pct": np.nan
                    })
                    
                bf_latest = bf_clean.iloc[-1]
                r_latest = r_clean.iloc[-1]
                
                return pd.Series({
                    f"{prefix} BF": float(bf_latest),
                    f"{prefix} BF Pct": float((bf_clean <= bf_latest).mean() * 100.0),
                    f"{prefix} Ratio %": float(r_latest),
                    f"{prefix} Ratio Pct": float((r_clean <= r_latest).mean() * 100.0)
                })
            
            return df.groupby("pair").apply(calc_group, include_groups=False).reset_index().rename(columns={"pair": "Pair"})

        m1 = get_metrics(df_1m, "1M")
        y1 = get_metrics(df_1y, "1Y")
        
        res = pd.DataFrame({"Pair": pairs})
        if not m1.empty: res = res.merge(m1, on="Pair", how="left")
        if not y1.empty: res = res.merge(y1, on="Pair", how="left")
        
        cols = ["Pair", "1M BF", "1M BF Pct", "1M Ratio %", "1M Ratio Pct", "1Y BF", "1Y BF Pct", "1Y Ratio %", "1Y Ratio Pct"]
        
        for c in cols:
            if c not in res:
                res[c] = np.nan
                
        numeric_cols = [c for c in cols if c != "Pair"]
        res[numeric_cols] = res[numeric_cols].round(2)
        
        res["Pair"] = pd.Categorical(res["Pair"], categories=pairs, ordered=True)
        return res.sort_values("Pair").dropna(subset=["Pair"]).reset_index(drop=True)[cols]

    def compute_delta_smile_history(
        self,
        pair: str,
        tenor: str = "1Y",
        lookback_years: int = 10,
    ) -> pd.DataFrame:
        """Return derived 10P/25P/DN/25C/10C smile history for one pair."""
        surfaces = self.fetch_smile_surface_history([pair], tenor=tenor, lookback_years=lookback_years)
        if surfaces.empty:
            return pd.DataFrame(columns=["date", "10P", "25P", "DN", "25C", "10C", "25RR", "10P/DN Ratio"])

        surfaces = _ensure_surface_numeric(surfaces)
        df = surfaces[(surfaces["pair"] == pair) & (surfaces["tenor"].str.upper() == tenor.upper())].sort_values("surface_date")
        if df.empty:
            return pd.DataFrame(columns=["date", "10P", "25P", "DN", "25C", "10C", "25RR", "10P/DN Ratio"])

        smile = _derive_smile_points(df)
        smile["10P/DN Ratio"] = smile["10P"] / smile["DN"].replace(0, np.nan)
        smile["25RR/DN Ratio"] = smile["25RR"] / smile["DN"].replace(0, np.nan)
        return smile[["date", "10P", "25P", "DN", "25C", "10C", "25RR", "10P/DN Ratio", "25RR/DN Ratio"]]

    def compute_skew_dislocation_summary(
        self,
        pairs: list[str],
        tenor: str = "1Y",
        lookback_years: int = 10,
    ) -> pd.DataFrame:
        """Summarize put-richness and risk-reversal dislocations across pairs."""
        rows = []
        for pair in pairs:
            smile = self.compute_delta_smile_history(pair, tenor=tenor, lookback_years=lookback_years)
            if smile.empty:
                continue

            current = smile.dropna(subset=["DN"]).iloc[-1]
            put_percentile = _latest_percentile(smile["10P"])
            rr_percentile = _latest_percentile(smile["25RR"])
            ratio_percentile = _latest_percentile(smile["10P/DN Ratio"])
            rr_ratio_percentile = _latest_percentile(smile["25RR/DN Ratio"])
            _rich_vals = [v for v in (put_percentile, ratio_percentile) if pd.notna(v)]
            richness_score = float(np.mean(_rich_vals)) if _rich_vals else np.nan

            rows.append(
                {
                    "Pair": pair,
                    "Tenor": tenor.upper(),
                    "10P": round(float(current["10P"]), 2),
                    "DN": round(float(current["DN"]), 2),
                    "10P/DN Ratio": round(float(current["10P/DN Ratio"]), 3),
                    "10P Percentile": round(put_percentile, 2),
                    "25RR": round(float(current["25RR"]), 2),
                    "25RR Percentile": round(rr_percentile, 2),
                    "25RR/DN Ratio": round(float(current["25RR/DN Ratio"]), 3) if "25RR/DN Ratio" in current else np.nan,
                    "25RR/DN Percentile": round(rr_ratio_percentile, 2),
                    "Put Richness Score": round(float(richness_score), 2) if not pd.isna(richness_score) else np.nan,
                }
            )

        return pd.DataFrame(
            rows,
            columns=[
                "Pair",
                "Tenor",
                "10P",
                "DN",
                "10P/DN Ratio",
                "10P Percentile",
                "25RR",
                "25RR Percentile",
                "Put Richness Score",
            ],
        )

    def compute_vol_swap_payoff_profile(
        self,
        strike_vol: float,
        realized_min: float,
        realized_max: float,
        points: int = 31,
        leverage: float = 1.0,
        knockout_vol: float | None = None,
    ) -> pd.DataFrame:
        """Return a simple vol-swap payoff profile, with optional European KO level."""
        realized = np.linspace(float(realized_min), float(realized_max), int(points))
        payoff = (realized - float(strike_vol)) * float(leverage)
        if knockout_vol is not None:
            payoff = np.where(realized >= float(knockout_vol), 0.0, payoff)
        return pd.DataFrame(
            {
                "Realized Vol": np.round(realized, 4),
                "Vol Payoff": np.round(payoff, 4),
            }
        )

    def compute_option_payoff_profile(
        self,
        legs: list | None = None,
        spot: float = 1.0,
        premium_pct: float = 0.0,
        points: int = 101,
        scenario_min: float = -0.15,
        scenario_max: float = 0.15,
        *,
        option_type: str | None = None,
        lower_strike: float | None = None,
        upper_strike: float | None = None,
        strike: float | None = None,
        payout_pct: float | None = None,
    ) -> pd.DataFrame:
        """Return chart-ready payoff profiles for any strategy using its legs or explicit specification."""
        spot = float(spot)
        spots = spot * (1.0 + np.linspace(float(scenario_min), float(scenario_max), int(points)))
        
        if option_type == "call_spread" and lower_strike is not None and upper_strike is not None:
            payoffs = np.maximum(0.0, spots - float(lower_strike)) - np.maximum(0.0, spots - float(upper_strike))
            payoff_pct = (payoffs / spot) * 100.0
        elif option_type == "digital_call" and strike is not None:
            payout = float(payout_pct if payout_pct is not None else 100.0)
            payoff_pct = np.where(spots >= float(strike), payout, 0.0)
        elif option_type == "digital_put" and strike is not None:
            payout = float(payout_pct if payout_pct is not None else 100.0)
            payoff_pct = np.where(spots <= float(strike), payout, 0.0)
        elif legs is not None:
            from src.pricing.option_strategy_builder import compute_leg_payoff
            payoffs = np.zeros_like(spots)
            for leg in legs:
                payoffs += compute_leg_payoff(leg, spots)
            payoff_pct = (payoffs / spot) * 100.0
        else:
            payoff_pct = np.zeros_like(spots)
            
        net_payoff = payoff_pct - float(premium_pct)
        return pd.DataFrame(
            {
                "Spot": np.round(spots, 4),
                "Payoff": np.round(payoff_pct, 4),
                "Net Payoff": np.round(net_payoff, 4),
            }
        )

    def compute_worst_of_payoff_grid(
        self,
        legs: list[dict],
        payout_pct: float,
        premium_pct: float = 0.0,
        scenarios: list[float] | None = None,
    ) -> pd.DataFrame:
        """Return a grid for multi-leg worst-of digital-style conditional payoffs."""
        scenario_values = scenarios if scenarios is not None else [-0.05, -0.025, 0.0, 0.025, 0.05]
        rows = []
        for shock_tuple in itertools.product(scenario_values, repeat=len(legs)):
            row = {"Scenario": ", ".join(f"{float(shock):+.1%}" for shock in shock_tuple)}
            conditions = []
            for leg, shock in zip(legs, shock_tuple):
                name = str(leg["name"])
                spot = float(leg["spot"])
                strike = float(leg["strike"])
                direction = str(leg.get("direction", "call")).lower()
                scenario_spot = spot * (1.0 + float(shock))
                if direction == "call":
                    condition = scenario_spot >= strike
                elif direction == "put":
                    condition = scenario_spot <= strike
                else:
                    raise ValueError(f"Unsupported leg direction: {direction}")
                row[name] = round(scenario_spot, 6)
                row[f"{name} Met"] = bool(condition)
                conditions.append(condition)

            all_met = bool(conditions and all(conditions))
            row["All Conditions Met"] = all_met
            row["Gross Payoff"] = round(float(payout_pct) if all_met else 0.0, 4)
            row["Net Payoff"] = round(row["Gross Payoff"] - float(premium_pct), 4)
            rows.append(row)

        return pd.DataFrame(rows)


    def generate_trade_ideas(
        self,
        pairs: list[str],
        tenor: str = "3M",
        lookback_years: int = 10,
    ) -> pd.DataFrame:
        """Scan multiple volatility metrics to generate automated trade ideas."""
        import src.core.config_ideas as cfg
        ideas = []
        
        if tenor.endswith("M"):
            tenor_months = int(tenor[:-1])
        elif tenor.endswith("Y"):
            tenor_months = int(tenor[:-1]) * 12
        else:
            tenor_months = 3
            
        skew_summary = self.compute_skew_dislocation_summary(pairs, tenor=tenor, lookback_years=lookback_years)
        carry_df = self.compute_vol_carry(pairs, tenor=tenor_months, lookback=lookback_years*365)
        bf_df = self.compute_butterfly_percentiles(pairs, lookback_years=lookback_years)
        
        for pair in pairs:
            # Analyze Vol-Carry (Short Vol Idea)
            if not carry_df.empty and "Pair" in carry_df.columns and pair in carry_df["Pair"].values:
                pair_carry = carry_df[carry_df["Pair"] == pair].iloc[0]
                static_carry = pd.to_numeric(pair_carry.get("Static Carry (bps)", 0), errors="coerce")
                vol_carry_ratio = pd.to_numeric(pair_carry.get("Vol-Carry Ratio", 0), errors="coerce")
                
                if static_carry > cfg.FX_STATIC_CARRY_BPS_MIN and vol_carry_ratio > cfg.FX_VOL_CARRY_RATIO_MIN:
                    ideas.append({
                        "Pair": pair,
                        "Strategy": "Short Vol / Carry",
                        "Direction": "Short",
                        "Conviction": 4 if vol_carry_ratio > cfg.FX_VOL_CARRY_RATIO_CONVICTION_4 else 3,
                        "Rationale": f"High static carry ({static_carry:+.0f} bps) with attractive Vol-Carry ratio ({vol_carry_ratio:.2f})."
                    })
                    
            # Analyze Skew Dislocation (Risk Reversal)
            if not skew_summary.empty and "Pair" in skew_summary.columns and pair in skew_summary["Pair"].values:
                pair_skew = skew_summary[skew_summary["Pair"] == pair].iloc[0]
                rr_percentile = pd.to_numeric(pair_skew.get("25RR Percentile", 50), errors="coerce")
                
                if rr_percentile > cfg.FX_SKEW_PERCENTILE_HIGH:
                    ideas.append({
                        "Pair": pair,
                        "Strategy": "Buy Calls / Sell Puts",
                        "Direction": "Long Base",
                        "Conviction": 5 if rr_percentile > cfg.FX_SKEW_PERCENTILE_EXTREME_HIGH else 4,
                        "Rationale": f"Extreme upside skew (25RR at {rr_percentile:.0f}th percentile). Calls are structurally cheap vs puts."
                    })
                elif rr_percentile < cfg.FX_SKEW_PERCENTILE_LOW:
                    ideas.append({
                        "Pair": pair,
                        "Strategy": "Buy Puts / Sell Calls",
                        "Direction": "Short Base",
                        "Conviction": 5 if rr_percentile < cfg.FX_SKEW_PERCENTILE_EXTREME_LOW else 4,
                        "Rationale": f"Extreme downside skew (25RR at {rr_percentile:.0f}th percentile). Puts are structurally cheap vs calls."
                    })
                    
            # Analyze Butterfly / Kurtosis
            if not bf_df.empty and pair in bf_df.index:
                pair_bf = bf_df.loc[pair]
                col_name = [c for c in pair_bf.index if "Pct" in c or "Percentile" in c]
                if col_name:
                    bf_percentile = pd.to_numeric(pair_bf[col_name[0]], errors="coerce")
                    if not pd.isna(bf_percentile):
                        if bf_percentile > cfg.FX_BF_PERCENTILE_HIGH:
                            ideas.append({
                                "Pair": pair,
                                "Strategy": "Sell Strangles",
                                "Direction": "Short Vol",
                                "Conviction": 4 if bf_percentile > cfg.FX_BF_PERCENTILE_EXTREME_HIGH else 3,
                                "Rationale": f"Wings extremely rich (Butterfly at {bf_percentile:.0f}th percentile). Sell OTM volatility."
                            })
                        elif bf_percentile < cfg.FX_BF_PERCENTILE_LOW:
                            ideas.append({
                                "Pair": pair,
                                "Strategy": "Buy Strangles",
                                "Direction": "Long Vol",
                                "Conviction": 4 if bf_percentile < cfg.FX_BF_PERCENTILE_EXTREME_LOW else 3,
                                "Rationale": f"Wings extremely cheap (Butterfly at {bf_percentile:.0f}th percentile). Buy OTM volatility."
                            })
                        
        # Analyze Correlation Dislocations across valid cross pairs
        try:
            from src.analytics.fxvol_correlation import compute_implied_correlation
            from src.risk.vol_analyzer import load_fx_pairs_from_universes
            all_supported_pairs = load_fx_pairs_from_universes(None)
            df_long, _, _, _ = compute_implied_correlation(
                pairs, base_ccy="USD", tenor=tenor_months, lookback=252, all_pairs=all_supported_pairs
            )
            if not df_long.empty:
                for _, row in df_long.iterrows():
                    spread = pd.to_numeric(row.get("Spread (Im-Re)", 0), errors="coerce")
                    p1 = row.get("Pair 1")
                    p2 = row.get("Pair 2")
                    cross = row.get("Cross Pair")
                    
                    if not pd.isna(spread) and spread != 0:
                        if spread > cfg.FX_CORRELATION_SPREAD_MIN:  # Implied > Realized (Correlation Rich)
                            ideas.append({
                                "Pair": f"{p1}-{p2} ({cross})",
                                "Strategy": "Sell Implied Correlation",
                                "Direction": "Sell Cross Vol vs Base",
                                "Conviction": 5 if spread > cfg.FX_CORRELATION_SPREAD_CONVICTION_5 else 4 if spread > cfg.FX_CORRELATION_SPREAD_CONVICTION_4 else 3,
                                "Rationale": f"Implied correlation is rich vs realized (spread = {spread*100:+.1f}%). Sell {cross} vol, buy {p1} & {p2} vol."
                            })
                        elif spread < -cfg.FX_CORRELATION_SPREAD_MIN:  # Implied < Realized (Correlation Cheap)
                            ideas.append({
                                "Pair": f"{p1}-{p2} ({cross})",
                                "Strategy": "Buy Implied Correlation",
                                "Direction": "Buy Cross Vol vs Base",
                                "Conviction": 5 if spread < -cfg.FX_CORRELATION_SPREAD_CONVICTION_5 else 4 if spread < -cfg.FX_CORRELATION_SPREAD_CONVICTION_4 else 3,
                                "Rationale": f"Implied correlation is cheap vs realized (spread = {spread*100:+.1f}%). Buy {cross} vol, sell {p1} & {p2} vol."
                            })
        except Exception as e:
            pass
            
        if not ideas:
            return pd.DataFrame(columns=["Pair", "Strategy", "Direction", "Conviction", "Rationale"])
            
        return pd.DataFrame(ideas).sort_values("Conviction", ascending=False)

def get_fx_analytics_engine() -> FXAnalyticsEngine:
    """Get singleton FXAnalyticsEngine instance."""
    instance = _get_vol_analyzer()
    if isinstance(instance, FXAnalyticsEngine):
        return instance
    if not hasattr(get_fx_analytics_engine, "_instance"):
        get_fx_analytics_engine._instance = FXAnalyticsEngine()
    return get_fx_analytics_engine._instance
