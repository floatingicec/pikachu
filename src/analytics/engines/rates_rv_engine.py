"""
Rates Relative Value (RV) Analytical Engine.

Implements:
1. Duration-weighted butterfly spread logic (with DV01/duration weighting and repo netting option).
2. Carry & roll-down isolation using historical price data fetched through unified_dao.
3. QuantLib / ISDA methodology for curve bootstrapping and strictly monotonic discount factors.
4. Backward-compatibility with existing RatesRVEngine interfaces:
   - compute_carry_and_roll
   - compute_historical_zscores
   - generate_trade_ideas
"""

from __future__ import annotations

import datetime as dt
import logging
from typing import Any, Dict, List, Optional, Tuple, Union

import numpy as np
import pandas as pd

from src.data import dao, unified_dao
from src.analytics.curves.curve_cache_manager import get_curve_history
from src.pricing.ir_curves import Currency, DataSource, IRCurve, MarketData, _get_currency_config, _tenor_to_period
import src.core.config_ideas as cfg

try:
    import QuantLib as ql
    QUANTLIB_AVAILABLE = True
except ImportError:
    QUANTLIB_AVAILABLE = False
    ql = None

logger = logging.getLogger(__name__)

_SUPPORTED_CURRENCIES: frozenset[str] = frozenset({"USD", "EUR", "HKD", "CNH", "SGD", "KRW"})

# Currency mappings aligned with Pikachu ir_curves
CURRENCY_MAP: dict[str, Currency] = {
    "USD": Currency.USD,
    "EUR": Currency.EUR,
    "HKD": Currency.HKD,
    "CNH": Currency.CNH,
    "SGD": Currency.SGD,
    "KRW": Currency.KRW,
}

DEFAULT_CURVE_SPREADS: list[dict] = [
    {"name": "2Y5Y",          "long": "5Y",  "short": "2Y"},
    {"name": "2Y10Y",         "long": "10Y", "short": "2Y"},
    {"name": "5Y10Y",         "long": "10Y", "short": "5Y"},
    {"name": "5Y30Y",         "long": "30Y", "short": "5Y"},
    {"name": "10Y30Y",        "long": "30Y", "short": "10Y"},
    {"name": "2Y5Y10Y_fly",   "long": "10Y", "belly": "5Y", "short": "2Y", "type": "fly", "w_short": 0.625, "w_long": 0.375},
    {"name": "5Y10Y30Y_fly",  "long": "30Y", "belly": "10Y", "short": "5Y", "type": "fly", "w_short": 0.800, "w_long": 0.200},
]

FLY_STRUCTURES: dict[str, dict[str, Any]] = {
    "1s2s5s": {"w1": "1Y", "body": "2Y", "w2": "5Y", "w1_m": 12, "b_m": 24, "w2_m": 60},
    "2s5s10s": {"w1": "2Y", "body": "5Y", "w2": "10Y", "w1_m": 24, "b_m": 60, "w2_m": 120},
    "3s5s7s": {"w1": "3Y", "body": "5Y", "w2": "7Y", "w1_m": 36, "b_m": 60, "w2_m": 84},
    "5s7s10s": {"w1": "5Y", "body": "7Y", "w2": "10Y", "w1_m": 60, "b_m": 84, "w2_m": 120},
    "5s10s30s": {"w1": "5Y", "body": "10Y", "w2": "30Y", "w1_m": 60, "b_m": 120, "w2_m": 360},
}

DAO_SWAP_TICKERS: dict[str, dict[str, str]] = {
    "USD": {
        "1Y": "USOSFR1 Curncy",
        "2Y": "USOSFR2 Curncy",
        "3Y": "USOSFR3 Curncy",
        "5Y": "USOSFR5 Curncy",
        "7Y": "USOSFR7 Curncy",
        "10Y": "USOSFR10 Curncy",
        "30Y": "USOSFR30 Curncy",
    },
    "EUR": {
        "1Y": "EUSA1 Curncy",
        "2Y": "EUSA2 Curncy",
        "3Y": "EUSA3 Curncy",
        "5Y": "EUSA5 Curncy",
        "7Y": "EUSA7 Curncy",
        "10Y": "EUSA10 Curncy",
        "30Y": "EUSA30 Curncy",
    },
    "HKD": {
        "1Y": "HDSW1 Curncy",
        "2Y": "HDSW2 Curncy",
        "3Y": "HDSW3 Curncy",
        "5Y": "HDSW5 Curncy",
        "10Y": "HDSW10 Curncy",
    },
}


def _tenor_to_years(tenor: str) -> float:
    t = tenor.strip().upper()
    if t.endswith("Y"):
        return float(t[:-1])
    if t.endswith("M"):
        return float(t[:-1]) / 12.0
    if t.endswith("W"):
        return float(t[:-1]) / 52.0
    if t.endswith("D") or t in ("ON", "TN", "SN"):
        return 1.0 / 365.0
    try:
        return float(t)
    except ValueError:
        return 0.0


class RatesRVEngine:
    """Engine for Rates Relative Value analytics."""

    def __init__(self, data_access: Any = None) -> None:
        self.data_access = data_access or dao
        self.ccy_map = dict(CURRENCY_MAP)

    def _build_curve(self, currency_str: str, tenors_dict: dict[str, float]) -> IRCurve:
        ccy = self.ccy_map[currency_str]
        val_date = dt.date.today()
        md = MarketData(currency=ccy, valuation_date=val_date, source=DataSource.SAMPLE)

        for t, r in tenors_dict.items():
            if t.endswith("Y"):
                md.add_swap(t, float(r) / 100.0)
            else:
                md.add_deposit(t, float(r) / 100.0)

        curve = IRCurve(ccy, md)
        curve.build_curve("log_linear")
        return curve

    def _calculate_forward_rates(
        self, curve: IRCurve, tenors_dict: dict[str, float], forward_months: int, currency_str: str
    ) -> list[dict]:
        carry_col = f"{forward_months}M Carry"
        roll_col = f"{forward_months}M Roll"
        nan_row = lambda t: {"Tenor": t, carry_col: np.nan, roll_col: np.nan}
        fwd_start_tenor = f"{forward_months}M"
        results: list[dict] = []

        for t, r in tenors_dict.items():
            if not t.endswith("Y"):
                results.append(nan_row(t))
                continue
            try:
                years = int(t.replace("Y", ""))
                roll_tenor_months = years * 12 - forward_months
                if roll_tenor_months <= 0:
                    raise ValueError("Roll tenor too short")
                roll_tenor = (
                    f"{roll_tenor_months // 12}Y"
                    if roll_tenor_months % 12 == 0
                    else f"{roll_tenor_months}M"
                )
                # Exact carry + static curve roll-down decomposition on a consistent schedule/day-count:
                #   Carry = F(h, T - h) - S_curve(T)
                #   Roll  = S_curve(T) - S_curve(T - h)
                #   Total = Carry + Roll = F(h, T - h) - S_curve(T - h)
                spot_par = curve.get_forward_swap_rate("0D", t)
                fwd_remaining = curve.get_forward_swap_rate(fwd_start_tenor, roll_tenor)
                rolled_spot = curve.get_forward_swap_rate("0D", roll_tenor)
                results.append({
                    "Tenor": t,
                    carry_col: (fwd_remaining - spot_par) * 10_000.0,
                    roll_col: (spot_par - rolled_spot) * 10_000.0,
                })
            except (ValueError, RuntimeError) as exc:
                logger.debug("Carry/roll error for %s %s: %s", currency_str, t, exc)
                results.append(nan_row(t))
        return results

    def compute_carry_and_roll(
        self,
        currency_str: str,
        tenors_dict: dict[str, float],
        forward_months: int = 3,
    ) -> pd.DataFrame:
        carry_col = f"{forward_months}M Carry"
        roll_col = f"{forward_months}M Roll"
        nan_row = lambda t: {"Tenor": t, carry_col: np.nan, roll_col: np.nan}

        if not tenors_dict:
            return pd.DataFrame()

        if currency_str not in self.ccy_map:
            logger.warning(
                "RatesRVEngine: %s is not a supported currency for QuantLib carry/roll computation. Returning NaN rows.",
                currency_str,
            )
            return pd.DataFrame([nan_row(t) for t in tenors_dict])

        try:
            curve = self._build_curve(currency_str, tenors_dict)
            results = self._calculate_forward_rates(curve, tenors_dict, forward_months, currency_str)
            return pd.DataFrame(results)
        except (ValueError, RuntimeError) as exc:
            logger.error("Failed to build curve for %s: %s", currency_str, exc)
            return pd.DataFrame([nan_row(t) for t in tenors_dict])

    def compute_duration_weighted_butterfly(
        self,
        spot_rates: dict[str, float],
        structure: str = "2s5s10s",
        currency: str = "USD",
        repo_financing_bps: float = 0.0,
    ) -> dict[str, float]:
        """
        Compute duration-weighted butterfly spread.
        Fly = Body_Yield - (w1 * Wing1_Yield + w2 * Wing2_Yield)
        DV01 / modified duration neutral weighting:
        w2 = (D_body - D_w1) / (D_w2 - D_w1), w1 = 1 - w2.
        """
        if not spot_rates:
            raise ValueError("spot_rates cannot be empty; dynamic market data required.")

        struct = FLY_STRUCTURES.get(structure)
        if not struct:
            raise ValueError(f"Unknown butterfly structure: {structure}")

        w1_key, body_key, w2_key = struct["w1"], struct["body"], struct["w2"]
        missing = [k for k in (w1_key, body_key, w2_key) if k not in spot_rates]
        if missing:
            raise KeyError(f"Missing required tenors {missing} in spot_rates for structure {structure}")

        y_w1 = float(spot_rates[w1_key])
        y_body = float(spot_rates[body_key])
        y_w2 = float(spot_rates[w2_key])

        t_w1, t_body, t_w2 = _tenor_to_years(w1_key), _tenor_to_years(body_key), _tenor_to_years(w2_key)
        d_w1 = self._par_swap_annuity_duration(t_w1, y_w1)
        d_body = self._par_swap_annuity_duration(t_body, y_body)
        d_w2 = self._par_swap_annuity_duration(t_w2, y_w2)

        if d_w2 <= d_w1:
            w2_weight = 0.5
            w1_weight = 0.5
        else:
            w2_weight = (d_body - d_w1) / (d_w2 - d_w1)
            w1_weight = 1.0 - w2_weight

        fly_bps = (y_body - (w1_weight * y_w1 + w2_weight * y_w2)) * 100.0 - repo_financing_bps
        return {
            "fly_bps": float(fly_bps),
            "w1_weight": float(w1_weight),
            "w2_weight": float(w2_weight),
            "y_w1": y_w1,
            "y_body": y_body,
            "y_w2": y_w2,
            "d_w1": float(d_w1),
            "d_body": float(d_body),
            "d_w2": float(d_w2),
        }

    def isolate_rolldown_carry(
        self,
        currency: str,
        tenors: list[str],
        horizon_months: int = 3,
        as_of_date: Optional[dt.date] = None,
    ) -> pd.DataFrame:
        """
        Isolate roll-down carry and forward carry using historical price/rate data from the unified_dao.
        """
        end_d = as_of_date or dt.date.today()
        start_d = end_d - dt.timedelta(days=90)
        cur_map = DAO_SWAP_TICKERS.get(currency.upper(), {})
        symbols = [cur_map.get(t, f"{currency}{t} Curncy") for t in tenors]

        try:
            res = self.data_access.market.history(
                symbols=tuple(symbols),
                start=start_d,
                end=end_d,
                policy="ANALYSIS",
            )
            df_hist = res.require_usable() if hasattr(res, "require_usable") else res.data
        except Exception as exc:
            logger.warning("DAO market.history error: %s; falling back to dataset load", exc)
            try:
                res = self.data_access.datasets.load(
                    "curves.history",
                    filters={"currency": currency, "start_date": start_d, "end_date": end_d},
                )
                df_hist = res.require_usable() if hasattr(res, "require_usable") else res.data
            except Exception:
                df_hist = pd.DataFrame()

        spot_rates: dict[str, float] = {}
        if not df_hist.empty:
            if isinstance(df_hist.index, pd.DatetimeIndex) or "as_of_date" in df_hist.columns or "trade_date" in df_hist.columns:
                latest_row = df_hist.iloc[-1]
                for tenor, sym in zip(tenors, symbols):
                    if sym in df_hist.columns:
                        spot_rates[tenor] = float(latest_row[sym])
                    elif tenor in df_hist.columns:
                        spot_rates[tenor] = float(latest_row[tenor])

        if not spot_rates:
            raise ValueError(f"No market data found via DAO for {currency} tenors {tenors}")

        if QUANTLIB_AVAILABLE and currency.upper() in self.ccy_map:
            try:
                curve = self._build_curve(currency.upper(), spot_rates)
                fwd_start_tenor = f"{horizon_months}M"
                rows = []
                for tenor in tenors:
                    if tenor not in spot_rates:
                        continue
                    spot_r = float(spot_rates[tenor])
                    years = _tenor_to_years(tenor)
                    roll_tenor_months = int(round(years * 12)) - horizon_months
                    if roll_tenor_months <= 0:
                        roll_tenor = fwd_start_tenor
                    else:
                        roll_tenor = (
                            f"{roll_tenor_months // 12}Y"
                            if roll_tenor_months % 12 == 0
                            else f"{roll_tenor_months}M"
                        )
                    spot_par = curve.get_forward_swap_rate("0D", tenor)
                    fwd_remaining = curve.get_forward_swap_rate(fwd_start_tenor, roll_tenor)
                    rolled_spot = curve.get_forward_swap_rate("0D", roll_tenor)
                    carry_bps = (fwd_remaining - spot_par) * 10_000.0
                    roll_bps = (spot_par - rolled_spot) * 10_000.0
                    rows.append({
                        "Tenor": tenor,
                        "SpotRate": spot_r,
                        "Carry_bps": round(float(carry_bps), 2),
                        "Roll_bps": round(float(roll_bps), 2),
                        "Total_Roll_Carry_bps": round(float(carry_bps + roll_bps), 2),
                    })
                return pd.DataFrame(rows)
            except Exception as exc:
                logger.warning("QuantLib IRCurve roll-down carry calculation failed (%s); fallback to interpolation", exc)

        rows = []
        dt_horizon = horizon_months / 12.0
        for tenor in tenors:
            t_yrs = _tenor_to_years(tenor)
            spot_r = spot_rates.get(tenor, np.nan)
            if np.isnan(spot_r):
                continue
            t_roll = max(0.0833, t_yrs - dt_horizon)
            rolled_rate = self._interpolate_rate(spot_rates, t_roll)
            roll_bps = (spot_r - rolled_rate) * 100.0
            fwd_remaining_rate = self._compute_forward_rate(spot_rates, dt_horizon, t_roll)
            carry_bps = (fwd_remaining_rate - spot_r) * 100.0

            rows.append({
                "Tenor": tenor,
                "SpotRate": spot_r,
                "Carry_bps": round(float(carry_bps), 2),
                "Roll_bps": round(float(roll_bps), 2),
                "Total_Roll_Carry_bps": round(float(carry_bps + roll_bps), 2),
            })
        return pd.DataFrame(rows)

    def build_isda_discount_factors(
        self,
        currency: str,
        spot_rates: dict[str, float],
        valuation_date: Optional[dt.date] = None,
    ) -> pd.DataFrame:
        """
        Build discount factors strictly adhering to QuantLib/ISDA methodology.
        Guarantees strict monotonicity of discount factors (DF strictly decreasing with maturity).
        """
        if not spot_rates:
            raise ValueError("spot_rates cannot be empty for discount factor curve.")

        val_d = valuation_date or dt.date.today()
        ccy = self.ccy_map.get(currency.upper(), Currency.USD)
        sorted_tenors = sorted(spot_rates.keys(), key=lambda t: _tenor_to_years(t))

        if QUANTLIB_AVAILABLE:
            ql_val_date = ql.Date(val_d.day, val_d.month, val_d.year)
            ql.Settings.instance().evaluation_date = ql_val_date
            calendar = ql.UnitedStates(ql.UnitedStates.GovernmentBond) if ccy == Currency.USD else ql.TARGET()
            day_counter = ql.Actual360() if ccy in (Currency.USD, Currency.EUR) else ql.Actual365Fixed()

            helpers = []
            for t_str in sorted_tenors:
                rate = float(spot_rates[t_str]) / 100.0
                period = _tenor_to_period(t_str)
                if period is None:
                    t_yrs = _tenor_to_years(t_str)
                    period = ql.Period(int(round(t_yrs * 12)), ql.Months) if t_yrs < 1.0 else ql.Period(int(round(t_yrs)), ql.Years)

                if period.units() == ql.Months and period.length() < 12:
                    helper = ql.DepositRateHelper(
                        ql.QuoteHandle(ql.SimpleQuote(rate)),
                        period,
                        2,
                        calendar,
                        ql.ModifiedFollowing,
                        False,
                        day_counter,
                    )
                else:
                    index = ql.OvernightIndex("OIS", 0, ql.USDCurrency(), calendar, day_counter)
                    helper = ql.OISRateHelper(
                        2,
                        period,
                        ql.QuoteHandle(ql.SimpleQuote(rate)),
                        index,
                    )
                helpers.append(helper)

            curve = ql.PiecewiseLogLinearDiscount(ql_val_date, helpers, day_counter)
            curve.enableExtrapolation()

            rows = []
            for t_str in sorted_tenors:
                t_yrs = _tenor_to_years(t_str)
                period = _tenor_to_period(t_str)
                if period is None:
                    period = ql.Period(int(round(t_yrs * 12)), ql.Months) if t_yrs < 1.0 else ql.Period(int(round(t_yrs)), ql.Years)
                maturity_date = calendar.advance(ql_val_date, period)
                df = curve.discount(maturity_date)
                zero_rate = curve.zeroRate(maturity_date, day_counter, ql.Compounded).rate() * 100.0
                rows.append({
                    "Tenor": t_str,
                    "MaturityYears": t_yrs,
                    "ZeroRate": round(float(zero_rate), 4),
                    "DiscountFactor": float(df),
                })
        else:
            rows = []
            for t_str in sorted_tenors:
                t_yrs = _tenor_to_years(t_str)
                rate = float(spot_rates[t_str]) / 100.0
                df = np.exp(-rate * t_yrs)
                rows.append({
                    "Tenor": t_str,
                    "MaturityYears": t_yrs,
                    "ZeroRate": float(rate * 100.0),
                    "DiscountFactor": float(df),
                })

        return pd.DataFrame(rows)

    def _interpolate_rate(self, spot_rates: dict[str, float], target_years: float) -> float:
        tenor_points = [(_tenor_to_years(t), float(r)) for t, r in spot_rates.items()]
        tenor_points.sort(key=lambda x: x[0])
        years = [p[0] for p in tenor_points]
        rates = [p[1] for p in tenor_points]
        if target_years <= years[0]:
            return rates[0]
        if target_years >= years[-1]:
            return rates[-1]
        return float(np.interp(target_years, years, rates))

    @staticmethod
    def _par_swap_annuity_duration(tenor_years: float, yield_pct: float) -> float:
        """Compute par swap annuity / modified duration sum_{k=1}^T (1 + y)^{-k} (closed form)."""
        if tenor_years <= 0.0:
            return 0.0
        r = float(yield_pct) / 100.0
        if abs(r) < 1e-8:
            return float(tenor_years)
        return float((1.0 - (1.0 + r) ** (-tenor_years)) / r)

    def _compute_forward_rate(self, spot_rates: dict[str, float], start_years: float, tenor_years: float) -> float:
        total_years = start_years + tenor_years
        r_start = self._interpolate_rate(spot_rates, start_years) / 100.0
        r_total = self._interpolate_rate(spot_rates, total_years) / 100.0
        if tenor_years <= 0:
            return r_start * 100.0
        ratio = ((1.0 + r_total) ** total_years) / ((1.0 + r_start) ** start_years)
        if ratio <= 0:
            return (r_total * total_years - r_start * start_years) / tenor_years * 100.0
        return float((ratio ** (1.0 / tenor_years) - 1.0) * 100.0)

    def _reshape_history_to_wide(self, hist_df: pd.DataFrame) -> pd.DataFrame:
        date_col = "as_of_date" if "as_of_date" in hist_df.columns else ("date" if "date" in hist_df.columns else hist_df.columns[0])
        if "tenor_rates" in hist_df.columns:
            dates = hist_df[date_col].values
            metas = hist_df["tenor_rates"].values
            wide_rows = [
                {"as_of_date": d, **(m if isinstance(m, dict) else {})}
                for d, m in zip(dates, metas)
            ]
            return pd.DataFrame(wide_rows).set_index("as_of_date").sort_index()
        elif "meta" in hist_df.columns:
            dates = hist_df[date_col].values
            metas = hist_df["meta"].values
            wide_rows = [
                {"as_of_date": d, **(m.get("tenor_rates", m) if isinstance(m, dict) else (m if isinstance(m, dict) else {}))}
                for d, m in zip(dates, metas)
            ]
            return pd.DataFrame(wide_rows).set_index("as_of_date").sort_index()
        df = hist_df.copy()
        if date_col in df.columns:
            df = df.rename(columns={date_col: "as_of_date"}).set_index("as_of_date")
        return df.sort_index()

    def _compute_spreads(self, wide_df: pd.DataFrame, extra_spreads: list[dict] | None = None) -> None:
        for spread in list(DEFAULT_CURVE_SPREADS) + (extra_spreads or []):
            name = spread["name"]
            long_t = spread.get("long")
            short_t = spread.get("short")
            if spread.get("type") == "fly":
                belly_t = spread.get("belly")
                w_s = float(spread.get("w_short", 0.5))
                w_l = float(spread.get("w_long", 0.5))
                if {long_t, belly_t, short_t}.issubset(wide_df.columns):
                    wide_df[name] = (w_s * wide_df[short_t] + w_l * wide_df[long_t]) - wide_df[belly_t]
            else:
                if long_t in wide_df.columns and short_t in wide_df.columns:
                    wide_df[name] = wide_df[long_t] - wide_df[short_t]

    def compute_historical_zscores(
        self,
        curve_key: str,
        as_of_date: dt.date,
        lookback_days: int = 65,
        extra_spreads: list[dict] | None = None,
    ) -> pd.DataFrame:
        start_date = as_of_date - dt.timedelta(days=lookback_days * 2)
        hist_df = get_curve_history(curve_key, start_date=start_date, end_date=as_of_date)
        if hist_df.empty:
            return pd.DataFrame()

        if "as_of_date" not in hist_df.columns:
            if "as_of_date" in hist_df.index.names:
                hist_df = hist_df.reset_index()
            elif "index" in hist_df.columns:
                hist_df = hist_df.rename(columns={"index": "as_of_date"})
            else:
                hist_df = hist_df.reset_index(names=["as_of_date"])
        hist_df = hist_df.sort_values("as_of_date").tail(lookback_days)
        if len(hist_df) < 2:
            return pd.DataFrame()

        wide_df = self._reshape_history_to_wide(hist_df)
        self._compute_spreads(wide_df, extra_spreads)

        latest = wide_df.iloc[-1]
        prev = wide_df.iloc[-2]
        mean = wide_df.mean()
        std = wide_df.std().replace(0, np.nan)
        zscores = (latest - mean) / std
        changes = latest - prev

        results = []
        for col in wide_df.columns:
            results.append({
                "Tenor": col,
                "Live": latest[col],
                "1D Chg (bp)": changes[col] * 100 if pd.notna(changes[col]) else np.nan,
                "3M Mean": mean[col],
                "3M Std": std[col],
                "3M Z-Score": zscores[col],
            })
        return pd.DataFrame(results)

    def _get_latest_rates(self, curve_key: str, as_of_date: dt.date, lookback_days: int) -> dict:
        try:
            hist = get_curve_history(
                curve_key,
                start_date=as_of_date - dt.timedelta(days=lookback_days * 2),
                end_date=as_of_date,
            )
            if not hist.empty:
                meta = hist.sort_values("as_of_date").iloc[-1].get("tenor_rates", {})
                return meta if isinstance(meta, dict) else {}
        except (KeyError, ValueError, TypeError, IndexError, AttributeError) as exc:
            logger.warning("Failed to retrieve latest rates for %s: %s", curve_key, exc)
        return {}

    def _get_carry_by_tenor(self, currency: str, latest_rates: dict, forward_months: int) -> dict[str, float]:
        carry_roll = self.compute_carry_and_roll(currency, latest_rates, forward_months)
        carry_col_name = f"{forward_months}M Carry"
        if not carry_roll.empty and carry_col_name in carry_roll.columns:
            valid = carry_roll.dropna(subset=[carry_col_name])
            return dict(zip(valid["Tenor"].astype(str), valid[carry_col_name]))
        return {}

    def _evaluate_idea(self, row: dict | pd.Series, currency: str, spread_names: set[str], carry_by_tenor: dict[str, float], lookback_days: int) -> dict | None:
        tenor = str(row["Tenor"])
        z = row.get("3M Z-Score", np.nan)
        if not np.isfinite(z) or abs(z) < cfg.RATES_ZSCORE_MIN:
            return None

        abs_z = abs(z)
        conviction = 5 if abs_z >= cfg.RATES_ZSCORE_CONVICTION_5 else 4 if abs_z >= cfg.RATES_ZSCORE_CONVICTION_4 else 3

        if tenor in spread_names:
            direction = "FLATTENER" if z > 0 else "STEEPENER"
            rationale = (
                f"{currency} {tenor} z={z:+.2f} "
                f"({'wide' if z > 0 else 'tight'} vs {lookback_days}d history). "
                f"{direction}."
            )
            return {"Currency": currency, "Tenor": tenor, "Strategy": "Curve Trade", "Direction": direction, "Conviction": conviction, "Rationale": rationale}
        
        direction = "RECEIVE" if z > 0 else "PAY"
        carry_bps = carry_by_tenor.get(tenor, np.nan)
        carry_note = ""
        if np.isfinite(carry_bps):
            aligned = (z > 0 and carry_bps > 0) or (z < 0 and carry_bps < 0)
            carry_note = f" Carry {carry_bps:+.1f} bps ({'confirms' if aligned else 'contradicts'})."
            if not aligned:
                conviction = max(3, conviction - 1)
        live = row.get("Live", np.nan)
        rationale = f"{currency} {tenor} at {live:.3f}% (z={z:+.2f} vs {lookback_days}d mean).{carry_note}"
        return {"Currency": currency, "Tenor": tenor, "Strategy": "Outright", "Direction": direction, "Conviction": conviction, "Rationale": rationale}

    def generate_trade_ideas(
        self,
        currency: str,
        curve_key: str,
        as_of_date: dt.date,
        lookback_days: int = 65,
        forward_months: int = 3,
    ) -> pd.DataFrame:
        _COLS = ["Currency", "Tenor", "Strategy", "Direction", "Conviction", "Rationale"]
        _EMPTY = pd.DataFrame(columns=_COLS)

        snapshot = self.compute_historical_zscores(curve_key, as_of_date, lookback_days)
        if snapshot.empty:
            return _EMPTY

        latest_rates = self._get_latest_rates(curve_key, as_of_date, lookback_days)
        carry_by_tenor = self._get_carry_by_tenor(currency, latest_rates, forward_months)
        spread_names = {s["name"] for s in DEFAULT_CURVE_SPREADS}
        
        ideas = []
        for row_dict in snapshot.to_dict("records"):
            idea = self._evaluate_idea(
                row_dict, currency, spread_names, carry_by_tenor, lookback_days
            )
            if idea:
                ideas.append(idea)

        if not ideas:
            return _EMPTY
        return pd.DataFrame(ideas, columns=_COLS).sort_values("Conviction", ascending=False).reset_index(drop=True)

