import datetime
import logging

import numpy as np
import pandas as pd

from src.dashboard.curve_cache_manager import get_curve_history
from src.pricing.ir_curves import IRCurve, Currency, MarketData, DataSource
import src.core.config_ideas as cfg

logger = logging.getLogger(__name__)

_SUPPORTED_CURRENCIES: frozenset[str] = frozenset({"USD", "EUR", "HKD", "CNH", "SGD", "KRW"})

DEFAULT_CURVE_SPREADS: list[dict] = [
    {"name": "2Y5Y",          "long": "5Y",  "short": "2Y"},
    {"name": "2Y10Y",         "long": "10Y", "short": "2Y"},
    {"name": "5Y10Y",         "long": "10Y", "short": "5Y"},
    {"name": "5Y30Y",         "long": "30Y", "short": "5Y"},
    {"name": "10Y30Y",        "long": "30Y", "short": "10Y"},
    {"name": "2Y5Y10Y_fly",   "long": "10Y", "belly": "5Y", "short": "2Y", "type": "fly", "w_short": 0.625, "w_long": 0.375},
    {"name": "5Y10Y30Y_fly",  "long": "30Y", "belly": "10Y", "short": "5Y", "type": "fly", "w_short": 0.800, "w_long": 0.200},
]


class RatesRVEngine:
    """Engine for Rates Relative Value analytics."""

    def __init__(self) -> None:
        self.ccy_map: dict[str, Currency] = {
            "USD": Currency.USD,
            "EUR": Currency.EUR,
            "HKD": Currency.HKD,
            "CNH": Currency.CNH,
            "SGD": Currency.SGD,
            "KRW": Currency.KRW,
        }

    def _build_curve(self, currency_str: str, tenors_dict: dict[str, float]) -> IRCurve:
        """
        Helper method to construct the IRCurve object.
        """
        ccy = self.ccy_map[currency_str]
        val_date = datetime.date.today()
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
        """
        Helper method to compute forward carry and roll.
        """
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
                spot_rate = float(r) / 100.0
                fwd_carry = curve.get_forward_swap_rate(fwd_start_tenor, t)
                fwd_roll = curve.get_forward_swap_rate(fwd_start_tenor, roll_tenor)
                results.append({
                    "Tenor": t,
                    carry_col: (fwd_carry - spot_rate) * 10_000,
                    roll_col: (fwd_roll - spot_rate) * 10_000,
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
        """
        Builds the QuantLib curve from today's snapshot and calculates Carry
        and Roll for each tenor.

        tenors_dict: mapping of tenor (e.g. '10Y') to rate (e.g. 4.5 for 4.5%).
        Returns DataFrame with columns: Tenor, {forward_months}M Carry (bps),
        {forward_months}M Roll (bps). Carry/Roll are NaN for unsupported
        currencies or tenors shorter than forward_months.
        """
        carry_col = f"{forward_months}M Carry"
        roll_col = f"{forward_months}M Roll"
        nan_row = lambda t: {"Tenor": t, carry_col: np.nan, roll_col: np.nan}

        if not tenors_dict:
            return pd.DataFrame()

        if currency_str not in self.ccy_map:
            logger.warning(
                "RatesRVEngine: %s is not a supported currency for QuantLib "
                "carry/roll computation. Returning NaN rows.",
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

    def _reshape_history_to_wide(self, hist_df: pd.DataFrame) -> pd.DataFrame:
        """Helper to reshape history dataframe to wide format."""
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
        """Helper to compute curve spreads in-place."""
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
        as_of_date: datetime.date,
        lookback_days: int = 65,
        extra_spreads: list[dict] | None = None,
    ) -> pd.DataFrame:
        """
        1D Change, Mean, StdDev, Z-Score for each tenor and key spreads.

        extra_spreads: optional list of dicts with keys:
          name (str), long (str), short (str), type (str, optional: 'fly' needs 'belly').
        """
        start_date = as_of_date - datetime.timedelta(days=lookback_days * 2)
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

    def _get_latest_rates(self, curve_key: str, as_of_date: datetime.date, lookback_days: int) -> dict:
        try:
            hist = get_curve_history(
                curve_key,
                start_date=as_of_date - datetime.timedelta(days=lookback_days * 2),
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
        as_of_date: datetime.date,
        lookback_days: int = 65,
        forward_months: int = 3,
    ) -> pd.DataFrame:
        """
        Scan z-scores, carry, roll, and curve spreads to produce ranked ideas.
        Returns DataFrame with columns:
          Currency, Tenor, Strategy, Direction, Conviction (3-5), Rationale.
        """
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

