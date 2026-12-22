import datetime
import numpy as np
import pandas as pd

from src.data import dao, unified_dao
from src.data.access.types import AccessPolicy


class PreciousMetalsPricer:
    """
    Precious Metals Fair-Value & Relative Value Engine (Gold vs 10Y Real Rates & DXY).
    Uses live aligned canonical series and OLS regression so Residual and Z-Score signs are strictly consistent.
    """

    def __init__(self, *, data_access=dao):
        self._dao = data_access

    def get_macro_drivers(self, days: int = 252) -> pd.DataFrame:
        """
        Fetches aligned Gold Spot (XAU Curncy), Fisher 10Y Real Rate (USGG10YR - USGGBE10),
        and DXY, then fits OLS fair value over the active lookback window.
        """
        end_date = datetime.date.today()
        start_date = end_date - datetime.timedelta(days=days)
        now_utc = datetime.datetime.now(datetime.timezone.utc)

        tickers = ("XAU Curncy", "USGG10YR Index", "USGGBE10 Index", "DXY Curncy")
        try:
            from src.data.access.live_helpers import load_live_history
            res = load_live_history(
                self._dao,
                symbols=tickers,
                start=start_date,
                end=end_date,
            )
            df_raw = res.data if getattr(res, "data", None) is not None else res.require_usable()
        except TypeError:
            df_raw = self._dao.market.history(
                symbols=tickers,
                start=start_date,
                end=end_date,
                policy=AccessPolicy.ANALYSIS,
            ).require_usable()

        required = ("XAU Curncy", "USGG10YR Index", "USGGBE10 Index", "DXY Curncy")
        missing = [t for t in required if df_raw is None or t not in df_raw.columns]
        if missing or df_raw.empty:
            raise RuntimeError(
                "Canonical precious-metals macro inputs are incomplete: " + ", ".join(missing or required)
            )

        values = df_raw.loc[:, required].apply(pd.to_numeric, errors="coerce").ffill().dropna()
        if len(values) < 20:
            raise RuntimeError("Canonical precious-metals macro history has fewer than 20 aligned observations")

        df = pd.DataFrame(index=values.index)
        df["Gold_Price"] = values["XAU Curncy"]
        df["US_10Y_Real_Rate"] = values["USGG10YR Index"] - values["USGGBE10 Index"]
        df["DXY_Index"] = values["DXY Curncy"]

        # Fit OLS fair value: Gold ~ b0 + b_rr * RealRate + b_dxy * DXY (exact zero-mean residuals)
        y = df["Gold_Price"].to_numpy(dtype=float)
        X = np.column_stack([
            np.ones(len(df)),
            df["US_10Y_Real_Rate"].to_numpy(dtype=float),
            df["DXY_Index"].to_numpy(dtype=float),
        ])
        beta, _, _, _ = np.linalg.lstsq(X, y, rcond=None)
        fv = X @ beta
        resid = y - fv
        res_std = float(np.std(resid, ddof=1))
        if not np.isfinite(res_std) or res_std <= 0:
            raise RuntimeError("Canonical precious-metals residual history has zero variance")

        df["Gold_Fair_Value"] = fv
        df["Model_Residual"] = resid
        df["Residual_Z_Score"] = (resid - float(np.mean(resid))) / res_std

        ss_tot = float(np.sum((y - np.mean(y)) ** 2))
        ss_res = float(np.sum(resid ** 2))
        r2 = 1.0 - (ss_res / ss_tot) if ss_tot > 0 else 0.0

        last_idx = df.index[-1]
        asof_str = last_idx.date().isoformat() if hasattr(last_idx, "date") else str(last_idx)[:10]
        df.attrs["asof_date"] = asof_str
        df.attrs["r_squared"] = round(float(r2), 3)
        df.attrs["ols_betas"] = {
            "intercept": round(float(beta[0]), 2),
            "real_rate_beta": round(float(beta[1]), 2),
            "dxy_beta": round(float(beta[2]), 2),
        }
        return df
