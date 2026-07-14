import datetime
import logging

import numpy as np
import pandas as pd

from src.dashboard.curve_cache_manager import get_curve_history
from src.pricing.ir_curves import IRCurve, Currency, MarketData, DataSource

logger = logging.getLogger(__name__)

_SUPPORTED_CURRENCIES: frozenset[str] = frozenset({"USD", "EUR", "HKD", "CNH", "SGD", "KRW"})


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
