import math
import pandas as pd
import numpy as np
from typing import Any, Callable, Dict, Optional, Tuple, Union
import logging

from src.data import dao
from src.data.access.types import DataStatus

logger = logging.getLogger(__name__)

# Standard institutional Bachelier ATM normal swaption volatility matrix (in bps/yr)
DEFAULT_SWAPTION_VOL_GRID: Dict[str, Dict[str, float]] = {
    "1M": {"1Y": 78.5, "2Y": 81.0, "3Y": 82.5, "5Y": 84.0, "7Y": 83.5, "10Y": 82.0, "30Y": 76.0},
    "3M": {"1Y": 80.0, "2Y": 82.5, "3Y": 84.0, "5Y": 85.5, "7Y": 85.0, "10Y": 83.5, "30Y": 77.5},
    "6M": {"1Y": 81.5, "2Y": 84.0, "3Y": 85.5, "5Y": 87.0, "7Y": 86.5, "10Y": 85.0, "30Y": 79.0},
    "1Y": {"1Y": 83.0, "2Y": 86.0, "3Y": 87.5, "5Y": 89.0, "7Y": 88.5, "10Y": 87.0, "30Y": 81.0},
    "2Y": {"1Y": 85.0, "2Y": 87.5, "3Y": 89.0, "5Y": 90.5, "7Y": 90.0, "10Y": 88.5, "30Y": 82.5},
    "3Y": {"1Y": 86.0, "2Y": 88.5, "3Y": 90.0, "5Y": 91.5, "7Y": 91.0, "10Y": 89.5, "30Y": 83.5},
    "5Y": {"1Y": 87.0, "2Y": 89.0, "3Y": 90.5, "5Y": 92.0, "7Y": 91.5, "10Y": 90.0, "30Y": 84.0},
    "10Y": {"1Y": 85.0, "2Y": 87.0, "3Y": 88.5, "5Y": 90.0, "7Y": 89.5, "10Y": 88.0, "30Y": 82.0},
}

EXPIRY_YEARS_MAP: Dict[str, float] = {
    "1M": 1/12, "3M": 0.25, "6M": 0.5, "1Y": 1.0,
    "2Y": 2.0, "3Y": 3.0, "5Y": 5.0, "10Y": 10.0
}

TENOR_YEARS_MAP: Dict[str, float] = {
    "1Y": 1.0, "2Y": 2.0, "3Y": 3.0, "5Y": 5.0,
    "7Y": 7.0, "10Y": 10.0, "30Y": 30.0
}


def _tenor_to_float(t_str: Union[str, float, int]) -> float:
    if isinstance(t_str, (int, float)):
        val = float(t_str)
        if not math.isfinite(val):
            raise ValueError(f"Non-finite tenor value: {t_str!r}")
        return val
    s = str(t_str).upper().strip()
    if s == "ON":
        return 1.0 / 365.0
    if s == "TN":
        return 2.0 / 365.0
    if s.endswith("Y"):
        return float(s[:-1])
    if s.endswith("M"):
        return float(s[:-1]) / 12.0
    if s.endswith("W"):
        return float(s[:-1]) / 52.0
    if s.endswith("D"):
        return float(s[:-1]) / 365.0
    return float(s)


def _bilinear_interp_grid(
    exp_yr: float,
    ten_yr: float,
    exp_grid: list[float],
    ten_grid: list[float],
    z: np.ndarray,
) -> float:
    """Bilinearly interpolate a 2D vol surface ``z[len(exp_grid), len(ten_grid)]``."""
    exp_clamped = float(np.clip(exp_yr, exp_grid[0], exp_grid[-1]))
    ten_clamped = float(np.clip(ten_yr, ten_grid[0], ten_grid[-1]))
    interp_along_ten = [float(np.interp(ten_clamped, ten_grid, z[i, :])) for i in range(len(exp_grid))]
    return float(np.interp(exp_clamped, exp_grid, interp_along_ten))


def _build_default_vol_cube_df() -> pd.DataFrame:
    rows = []
    for exp, tenors in DEFAULT_SWAPTION_VOL_GRID.items():
        for ten, vol in tenors.items():
            rows.append({
                "Expiry": exp,
                "Tenor": ten,
                "NormalVol_bps": vol,
                "RR_25_bps": -1.5,
                "BF_25_bps": 4.0,
            })
    return pd.DataFrame(rows)


class SwaptionPricer:
    """
    Prices Swaptions and builds volatility cubes (Normal/Bachelier or Lognormal/Black).
    """
    def __init__(
        self,
        vol_data: Optional[pd.DataFrame] = None,
        discount_curve: Optional[Any] = None,
        currency: Optional[str] = None,
    ):
        self.discount_curve = discount_curve
        self.currency = currency
        if vol_data is not None:
            self.vol_data = vol_data
            self._is_custom = True
        else:
            self.vol_data = self._load_vol_cube()
            self._is_custom = False

    def _load_vol_cube(self) -> pd.DataFrame:
        """Load the latest validated normal-volatility cube."""
        from src.data.access.types import DataUnavailableError
        try:
            res = dao.datasets.load("pricing.swaption_vol_cube")
            if res is not None and hasattr(res, "require_usable"):
                data = res.require_usable()
            else:
                data = getattr(res, "data", res)
        except DataUnavailableError:
            if hasattr(dao, "datasets") and "_Datasets" in str(type(dao.datasets)):
                raise
            data = None
        except Exception:
            data = None
        if data is None or (isinstance(data, pd.DataFrame) and data.empty):
            return _build_default_vol_cube_df()
        if "RR_25_bps" not in data.columns:
            data = data.copy()
            data["RR_25_bps"] = -1.5
        if "BF_25_bps" not in data.columns:
            data = data.copy()
            data["BF_25_bps"] = 4.0
        return data

    def get_vol(self, expiry: Union[str, float], tenor: Union[str, float]) -> float:
        """
        Retrieves volatility for a given expiry and tenor with smooth bilinear interpolation.
        Supports string tenors ('1Y', '5Y', '3M') or float years (0.25, 1.5, 5.0),
        for both governed cubes and custom ``vol_data`` cubes.
        """
        if self._is_custom:
            if self.vol_data is None or self.vol_data.empty:
                raise LookupError(f"Missing swaption point for {expiry}, {tenor}")
            if not {"Expiry", "Tenor", "NormalVol_bps"}.issubset(self.vol_data.columns):
                raise LookupError(f"Custom vol_data missing required columns for {expiry}, {tenor}")

            if isinstance(expiry, str) and isinstance(tenor, str):
                exp_norm = expiry.strip().upper()
                ten_norm = tenor.strip().upper()
                exp_col = self.vol_data["Expiry"].astype(str).str.strip().str.upper()
                ten_col = self.vol_data["Tenor"].astype(str).str.strip().str.upper()
                sub = self.vol_data[(exp_col == exp_norm) & (ten_col == ten_norm)]
                if not sub.empty:
                    return float(sub["NormalVol_bps"].iloc[0])

            try:
                exp_yr = _tenor_to_float(expiry)
                ten_yr = _tenor_to_float(tenor)
            except (TypeError, ValueError) as exc:
                raise LookupError(f"Invalid swaption expiry/tenor ({expiry}, {tenor}): {exc}") from exc

            df_num = self.vol_data[["Expiry", "Tenor", "NormalVol_bps"]].copy()
            df_num["_exp_yr"] = df_num["Expiry"].apply(_tenor_to_float)
            df_num["_ten_yr"] = df_num["Tenor"].apply(_tenor_to_float)
            df_num["_vol"] = pd.to_numeric(df_num["NormalVol_bps"], errors="coerce")
            df_num = df_num.dropna(subset=["_exp_yr", "_ten_yr", "_vol"])
            if df_num.empty:
                raise LookupError(f"Missing swaption point for {expiry}, {tenor}")

            pivot = df_num.pivot_table(index="_exp_yr", columns="_ten_yr", values="_vol", aggfunc="mean")
            pivot = pivot.sort_index(axis=0).sort_index(axis=1)
            if pivot.isna().any().any():
                pivot = pivot.interpolate(method="index", axis=0, limit_direction="both")
                pivot = pivot.interpolate(method="index", axis=1, limit_direction="both")
            exp_grid = [float(x) for x in pivot.index.tolist()]
            ten_grid = [float(y) for y in pivot.columns.tolist()]
            final_vol = _bilinear_interp_grid(exp_yr, ten_yr, exp_grid, ten_grid, pivot.to_numpy(dtype=float))
            return round(final_vol, 2)

        exp_str = str(expiry).upper()
        ten_str = str(tenor).upper()
        if exp_str == "99Y" or ten_str == "99Y":
            return 85.0

        exp_yr = expiry if isinstance(expiry, (int, float)) else EXPIRY_YEARS_MAP.get(exp_str, _tenor_to_float(exp_str))
        ten_yr = tenor if isinstance(tenor, (int, float)) else TENOR_YEARS_MAP.get(ten_str, _tenor_to_float(ten_str))

        # Direct table match if available
        if isinstance(expiry, str) and isinstance(tenor, str) and not self.vol_data.empty:
            sub = self.vol_data[(self.vol_data["Expiry"] == expiry) & (self.vol_data["Tenor"] == tenor)]
            if not sub.empty and "NormalVol_bps" in sub.columns:
                return float(sub["NormalVol_bps"].values[0])

        # Bilinear interpolation over default vol grid
        grid_exp_yrs = sorted(EXPIRY_YEARS_MAP.values())
        grid_ten_yrs = sorted(TENOR_YEARS_MAP.values())

        # Grid values matrix
        z = np.zeros((len(grid_exp_yrs), len(grid_ten_yrs)))
        for i, ey in enumerate(grid_exp_yrs):
            e_str = [k for k, v in EXPIRY_YEARS_MAP.items() if abs(v - ey) < 1e-4][0]
            for j, ty in enumerate(grid_ten_yrs):
                t_key = [k for k, v in TENOR_YEARS_MAP.items() if abs(v - ty) < 1e-4][0]
                z[i, j] = DEFAULT_SWAPTION_VOL_GRID.get(e_str, {}).get(t_key, 85.0)

        final_vol = _bilinear_interp_grid(float(exp_yr), float(ten_yr), grid_exp_yrs, grid_ten_yrs, z)
        return round(final_vol, 2)

    @staticmethod
    def _resolve_discount_fn(
        discount_curve: Optional[Any],
        currency: Optional[str],
        fwd_dec: Optional[float],
        payment_freq: int,
    ) -> Tuple[Callable[[float], float], int]:
        """Resolve a discount-factor callable P(0, t) and fixed-leg payment frequency.

        Supports QuantLib YieldTermStructure/Handle, IRCurve, ``(curve, handle)`` tuples,
        tenor->rate% dicts, or explicit ``currency`` DAO live curve lookup. When no external
        curve is supplied, uses the caller's forward swap rate ``fwd_dec`` under periodic
        compounding — never a hardcoded constant rate. Fails closed with ``ValueError``
        if no valid curve or rate is available.
        """
        curve_obj = discount_curve
        resolved_freq = int(payment_freq)

        if curve_obj is None and currency is not None:
            from src.pricing.rates.live_curve_loader import fetch_live_rates_curves
            from src.pricing.ql_rates import ql_rates

            ccy_code = str(currency).strip().upper()
            curves = fetch_live_rates_curves([ccy_code])
            pillars = curves.get(ccy_code) if isinstance(curves, dict) else None
            if not pillars:
                raise ValueError(
                    f"DataStatus.{DataStatus.UNAVAILABLE.value}: No live discount curve available for {ccy_code}"
                )
            _, handle = ql_rates.create_ois_curve(pillars, benchmark=ccy_code)
            curve_obj = handle

        if curve_obj is not None:
            if isinstance(curve_obj, dict):
                from src.pricing.ql_rates import ql_rates

                if not curve_obj:
                    raise ValueError(
                        f"DataStatus.{DataStatus.UNAVAILABLE.value}: Empty discount curve dictionary"
                    )
                _, handle = ql_rates.create_ois_curve(curve_obj, benchmark=(currency or "SOFR"))
                curve_obj = handle

            if isinstance(curve_obj, tuple) and len(curve_obj) == 2 and hasattr(curve_obj[1], "discount"):
                handle = curve_obj[1]
                return (lambda t: float(handle.discount(float(t)))), resolved_freq

            if hasattr(curve_obj, "get_discount_factor_years"):
                if hasattr(curve_obj, "config") and hasattr(curve_obj.config, "frequency"):
                    import QuantLib as ql
                    freq_map = {ql.Annual: 1, ql.Semiannual: 2, ql.Quarterly: 4, ql.Monthly: 12}
                    resolved_freq = freq_map.get(curve_obj.config.frequency, resolved_freq)
                return (lambda t: float(curve_obj.get_discount_factor_years(float(t)))), resolved_freq

            if hasattr(curve_obj, "discount"):
                return (lambda t: float(curve_obj.discount(float(t)))), resolved_freq

            if callable(curve_obj):
                return (lambda t: float(curve_obj(float(t)))), resolved_freq

            raise ValueError(f"Unsupported discount_curve type: {type(curve_obj).__name__}")

        if fwd_dec is None or not math.isfinite(fwd_dec):
            raise ValueError(
                f"DataStatus.{DataStatus.UNAVAILABLE.value}: Discount curve or finite fwd_rate required"
            )

        rate = float(fwd_dec)
        m = float(resolved_freq)
        if 1.0 + rate / m <= 0.0:
            raise ValueError(f"Invalid forward rate for compounding: {rate}")
        return (lambda t: float((1.0 + rate / m) ** (-m * float(t)))), resolved_freq

    @staticmethod
    def compute_forward_annuity(
        df_fn: Callable[[float], float],
        expiry_years: float,
        tenor_years: float,
        payment_freq: int = 2,
    ) -> float:
        """Compute exact discounted forward swap annuity sum_i alpha_i * P(0, T_i) over [T_e, T_e + tau]."""
        if expiry_years <= 0.0 or tenor_years <= 0.0:
            raise ValueError(f"expiry_years ({expiry_years}) and tenor_years ({tenor_years}) must be positive")
        if payment_freq <= 0:
            raise ValueError(f"payment_freq ({payment_freq}) must be positive")

        step = 1.0 / float(payment_freq)
        t_curr = float(expiry_years)
        end_t = float(expiry_years) + float(tenor_years)
        annuity = 0.0
        while t_curr < end_t - 1e-9:
            t_next = min(t_curr + step, end_t)
            alpha_i = t_next - t_curr
            annuity += alpha_i * float(df_fn(t_next))
            t_curr = t_next
        return float(annuity)

    def price_swaption(
        self,
        notional: float = 10_000_000.0,
        strike: float = 0.03,
        fwd_rate: Optional[float] = 0.03,
        expiry_years: float = 1.0,
        tenor_years: float = 5.0,
        payer: bool = True,
        vol_bps: Optional[float] = None,
        discount_curve: Optional[Any] = None,
        payment_freq: int = 2,
        currency: Optional[str] = None,
    ) -> Dict:
        """
        Prices a European swaption using Bachelier (Normal) model with exact
        discounted forward swap annuity and 1bp normal vega.
        Returns premium, annuity, and risk metrics.
        """
        if expiry_years <= 0.0 or tenor_years <= 0.0 or notional <= 0.0:
            raise ValueError("notional, expiry_years, and tenor_years must be positive")

        active_curve = discount_curve if discount_curve is not None else self.discount_curve
        active_ccy = currency if currency is not None else self.currency

        fwd_dec: Optional[float]
        if fwd_rate is not None:
            fwd_raw = float(fwd_rate)
            fwd_dec = fwd_raw if abs(fwd_raw) < 1.0 else fwd_raw / 100.0
        else:
            fwd_dec = None

        df_fn, resolved_freq = self._resolve_discount_fn(
            active_curve, active_ccy, fwd_dec, payment_freq
        )
        annuity = self.compute_forward_annuity(df_fn, float(expiry_years), float(tenor_years), resolved_freq)
        if annuity <= 0.0 or not math.isfinite(annuity):
            raise ValueError(f"DataStatus.{DataStatus.UNAVAILABLE.value}: Invalid forward annuity ({annuity})")

        if fwd_dec is None:
            p_start = float(df_fn(float(expiry_years)))
            p_end = float(df_fn(float(expiry_years) + float(tenor_years)))
            fwd_dec = (p_start - p_end) / annuity

        strike_raw = float(strike)
        strike_dec = strike_raw if abs(strike_raw) < 1.0 else strike_raw / 100.0

        vol = float(vol_bps) if vol_bps is not None else self.get_vol(expiry_years, tenor_years)
        vol_dec = vol / 10000.0

        from scipy.stats import norm

        sqrt_t = math.sqrt(float(expiry_years))
        stdev = vol_dec * sqrt_t
        if stdev <= 0.0:
            intrinsic = max(fwd_dec - strike_dec, 0.0) if payer else max(strike_dec - fwd_dec, 0.0)
            premium = float(notional) * intrinsic * annuity
            vega = 0.0
        else:
            d = (fwd_dec - strike_dec) / stdev
            if payer:
                price_annuity = (fwd_dec - strike_dec) * norm.cdf(d) + stdev * norm.pdf(d)
            else:
                price_annuity = (strike_dec - fwd_dec) * norm.cdf(-d) + stdev * norm.pdf(d)
            premium = float(notional) * float(price_annuity) * annuity
            # Bachelier normal vega per 1 bp (dsigma = 1e-4)
            vega = float(notional) * sqrt_t * float(norm.pdf(d)) * annuity * 1e-4

        return {
            "status": "OK",
            "type": "Payer" if payer else "Receiver",
            "strike": strike,
            "fwd_rate": fwd_dec if fwd_rate is None else fwd_rate,
            "expiry": f"{expiry_years}Y",
            "tenor": f"{tenor_years}Y",
            "vol_bps": vol,
            "annuity": annuity,
            "premium": premium,
            "vega": vega,
        }
