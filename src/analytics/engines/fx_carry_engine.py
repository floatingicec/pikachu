from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import numpy as np
import pandas as pd
from sqlalchemy import text

from src.data import dao, unified_dao
from src.data.access.live_helpers import load_live_history
from src.pricing.fx_forward_pricer import FXForwardPricer


def _safe_data(res):
    if hasattr(res, "require_usable"):
        return res.require_usable()
    if hasattr(res, "data") and res.data is not None:
        return res.data
    return pd.DataFrame()


_PAIR_SPOT_SWAP_MAP: dict[str, tuple[str, str]] = {
    "EURUSD": ("EURUSD Curncy", "EUR3M Curncy"),
    "GBPUSD": ("GBPUSD Curncy", "GBP3M Curncy"),
    "USDJPY": ("USDJPY Curncy", "JPY3M Curncy"),
    "AUDUSD": ("AUDUSD Curncy", "AUD3M Curncy"),
    "NZDUSD": ("NZDUSD Curncy", "NZD3M Curncy"),
    "USDCAD": ("USDCAD Curncy", "CAD3M Curncy"),
    "USDCHF": ("USDCHF Curncy", "CHF3M Curncy"),
    "USDCNH": ("USDCNH Curncy", "CNH3M Curncy"),
    "USDSGD": ("USDSGD Curncy", "SGD3M Curncy"),
    "USDKRW": ("USDKRW Curncy", "KWN3M Curncy"),
    "USDINR": ("USDINR Curncy", "IRN3M Curncy"),
    "USDTWD": ("USDTWD Curncy", "NTN3M Curncy"),
    "USDIDR": ("USDIDR Curncy", "IHN3M Curncy"),
    "USDPHP": ("USDPHP Curncy", "PPN3M Curncy"),
    "USDMYR": ("USDMYR Curncy", "MRN3M Curncy"),
    "USDMXN": ("USDMXN Curncy", "MXN3M Curncy"),
    "USDZAR": ("USDZAR Curncy", "ZAR3M Curncy"),
}

_DAY_COUNT_365_PAIRS: frozenset[str] = frozenset({
    "GBPUSD", "AUDUSD", "NZDUSD", "USDSGD", "USDMYR", "USDTHB", "USDZAR",
})


class FXCarryEngine:
    PAIRS: list[str] = list(_PAIR_SPOT_SWAP_MAP.keys())

    @classmethod
    def _fetch_from_canonical_swaps(
        cls,
        lookback_days: int = 760,
        *,
        allow_ingest: bool = False,
    ) -> pd.DataFrame:
        """Compute live-fresh CIP implied 3M carry (bps p.a.) from canonical daily_prices."""
        symbols = tuple(
            sym for pair in cls.PAIRS for sym in _PAIR_SPOT_SWAP_MAP[pair]
        )
        end_d = date.today()
        start_d = end_d - timedelta(days=lookback_days)
        res = load_live_history(
            unified_dao,
            symbols=symbols,
            start=start_d,
            end=end_d,
            fields=("close_price",),
            allow_ingest=allow_ingest,
        )
        raw = getattr(res, "data", None)
        if raw is None or raw.empty:
            return pd.DataFrame()

        raw = raw.copy()
        raw.index = pd.to_datetime(raw.index, errors="coerce")
        raw = raw[raw.index.notna()].sort_index()

        frames = []
        for pair in cls.PAIRS:
            spot_sym, pts_sym = _PAIR_SPOT_SWAP_MAP[pair]
            if spot_sym not in raw.columns or pts_sym not in raw.columns:
                continue
            spot_s = pd.to_numeric(raw[spot_sym], errors="coerce").dropna()
            pts_raw = pd.to_numeric(raw[pts_sym], errors="coerce").dropna()
            if spot_s.empty or pts_raw.empty:
                continue

            pts_last_date = pts_raw.index.max().strftime("%Y-%m-%d")
            # Align 3M swap points onto spot business days; bridge only short release lag (<=10 obs)
            aligned = pd.DataFrame({"spot_close": spot_s}).join(
                pts_raw.rename("pts_3m"), how="left"
            )
            aligned["pts_3m"] = aligned["pts_3m"].ffill(limit=10)
            aligned = aligned.dropna(subset=["spot_close", "pts_3m"])
            aligned = aligned[aligned["spot_close"] > 0]
            if aligned.empty:
                continue

            scale = FXForwardPricer.pip_scale(pair)
            day_basis = 365.0 if pair in _DAY_COUNT_365_PAIRS else 360.0
            # CIP: F = S + pts/scale; Long pair earns (r_base - r_quote) ≈ -(pts/scale)/S * (day_basis/90)
            carry_bps = -(aligned["pts_3m"] / scale) / aligned["spot_close"] * (day_basis / 90.0) * 10000.0
            roll_mean = carry_bps.rolling(252, min_periods=20).mean()
            roll_std = carry_bps.rolling(252, min_periods=20).std().replace(0.0, np.nan)
            carry_z = ((carry_bps - roll_mean) / roll_std).fillna(0.0)

            pts_mean = aligned["pts_3m"].rolling(252, min_periods=20).mean()
            pts_std = aligned["pts_3m"].rolling(252, min_periods=20).std().replace(0.0, np.nan)
            fwd_z = ((aligned["pts_3m"] - pts_mean) / pts_std).fillna(0.0)

            spot_ret = aligned["spot_close"].pct_change(fill_method=None)
            spot_vol_pct = (spot_ret.rolling(21, min_periods=10).std() * np.sqrt(252.0) * 100.0).replace(0.0, np.nan)
            vol_adj_ratio = (carry_bps / 100.0) / spot_vol_pct

            pair_df = pd.DataFrame({
                "analysis_date": aligned.index,
                "pair": pair,
                "carry_bps": carry_bps.round(4).to_numpy(),
                "carry_zscore": carry_z.round(4).to_numpy(),
                "fwd_zscore": fwd_z.round(4).to_numpy(),
                "basis_zscore": np.nan,
                "spot_close": aligned["spot_close"].round(6).to_numpy(),
                "pts_3m": aligned["pts_3m"].round(4).to_numpy(),
                "pip_scale": scale,
                "spot_vol_21d_pct": spot_vol_pct.round(4).to_numpy(),
                "vol_adj_carry_ratio": vol_adj_ratio.round(4).to_numpy(),
                "pts_as_of": pts_last_date,
            })
            frames.append(pair_df)

        if not frames:
            return pd.DataFrame()
        out = pd.concat(frames, ignore_index=True)
        return out.sort_values(["analysis_date", "pair"]).reset_index(drop=True)

    @classmethod
    def fetch_latest_fx_carry(
        cls,
        lookback_days: int = 365,
        *,
        allow_ingest: bool = False,
    ) -> pd.DataFrame:
        """Return latest live CIP-implied FX carry snapshot per pair from canonical daily_prices."""
        df = cls._fetch_from_canonical_swaps(lookback_days=lookback_days, allow_ingest=allow_ingest)
        if df is None or df.empty:
            return pd.DataFrame()
        latest = (
            df.sort_values("analysis_date")
            .groupby("pair", as_index=False)
            .last()
            .sort_values("carry_bps", ascending=False)
            .reset_index(drop=True)
        )
        latest["source"] = "DAO_LIVE_CIP"
        return latest

    @staticmethod
    def _upsert_fx_carry_rows(to_write: pd.DataFrame) -> int:
        """Idempotently upsert FX carry rows by (pair, analysis_date)."""
        del_sql = text("DELETE FROM fx_carry_analysis WHERE pair = :pair AND analysis_date = :analysis_date")
        ins_sql = text(
            "INSERT INTO fx_carry_analysis "
            "(pair, analysis_date, carry_bps, carry_zscore, fwd_zscore, basis_zscore, updated_at) "
            "VALUES (:pair, :analysis_date, :carry_bps, :carry_zscore, :fwd_zscore, :basis_zscore, :updated_at)"
        )
        now = datetime.now()
        count = 0
        with unified_dao.canonical_transaction() as conn:
            for r in to_write.itertuples(index=False):
                basis_val = None if pd.isna(r.basis_zscore) else float(r.basis_zscore)
                params = {
                    "pair": str(r.pair),
                    "analysis_date": r.analysis_date,
                    "carry_bps": float(r.carry_bps),
                    "carry_zscore": float(r.carry_zscore),
                    "fwd_zscore": float(r.fwd_zscore),
                    "basis_zscore": basis_val,
                    "updated_at": now,
                }
                conn.execute(del_sql, {"pair": params["pair"], "analysis_date": params["analysis_date"]})
                conn.execute(ins_sql, params)
                count += 1
        return count

    @classmethod
    def sync_live_fx_carry_table(
        cls,
        force: bool = False,
        lookback_days: int = 365,
    ) -> dict:
        """Compute live CIP FX carry rows and idempotently upsert fresh dates into fx_carry_analysis."""
        df = cls._fetch_from_canonical_swaps(lookback_days=lookback_days)
        if df is None or df.empty:
            return {"status": "FAILED", "records_updated": 0, "as_of": None, "message": "No canonical FX swap history."}
        df = df.copy()
        df["analysis_date"] = pd.to_datetime(df["analysis_date"]).dt.date
        max_existing: date | None = None
        if not force:
            try:
                latest_res = unified_dao.datasets.load("analytics.fx_carry.latest", max_age_hours=8760.0)
                if latest_res.data is not None and not latest_res.data.empty and "analysis_date" in latest_res.data.columns:
                    max_val = pd.to_datetime(latest_res.data["analysis_date"], errors="coerce").dropna().max()
                    if pd.notna(max_val):
                        max_existing = max_val.date()
            except Exception:
                max_existing = None
        cutoff = max_existing if max_existing is not None else (date.today() - timedelta(days=90))
        to_write = df[df["analysis_date"] >= cutoff].copy()
        if to_write.empty:
            return {"status": "NOOP", "records_updated": 0, "as_of": df["analysis_date"].max().isoformat()}
        count = cls._upsert_fx_carry_rows(to_write)
        return {"status": "SUCCESS", "records_updated": count, "as_of": to_write["analysis_date"].max().isoformat()}

    @classmethod
    def fetch_fx_carry_data(cls) -> pd.DataFrame:
        """Load CIP-implied FX carry from live daily_prices swap points, falling back cleanly if empty."""
        empty_cols = ["analysis_date", "pair", "carry_bps", "carry_zscore", "fwd_zscore", "basis_zscore"]
        try:
            live_df = cls._fetch_from_canonical_swaps()
            if not live_df.empty:
                return live_df
        except Exception:
            pass

        try:
            res = unified_dao.datasets.load("analytics.fx_carry.history")
            df = _safe_data(res).copy()
        except Exception:
            df = pd.DataFrame(columns=empty_cols)

        # Filter corrupted constant/quantized 4.00777 multiples if falling back to legacy table
        if not df.empty and "carry_bps" in df.columns:
            carry_num = pd.to_numeric(df["carry_bps"], errors="coerce")
            is_quantized = (carry_num.abs() > 0) & ((carry_num.abs() / 4.00777 - (carry_num.abs() / 4.00777).round()).abs() < 1e-3)
            df = df[(carry_num.round(2) != 41.10) & (~is_quantized)].copy()

        if df.empty or "pair" not in df.columns:
            return pd.DataFrame(columns=empty_cols)

        df["analysis_date"] = pd.to_datetime(df["analysis_date"], errors="coerce")
        for col in ["carry_bps", "carry_zscore", "fwd_zscore", "basis_zscore"]:
            if col in df.columns:
                df[col] = pd.to_numeric(df[col], errors="coerce")
        return df.dropna(subset=["analysis_date", "pair"]).reset_index(drop=True)

    @classmethod
    def compute_basket_pnl(cls, df: pd.DataFrame, top_n: int = 3, bottom_n: int = 3) -> pd.Series:
        """Compute lagged realized cumulative total return (%) of Long Top-N / Short Bottom-N carry basket."""
        if df is None or df.empty or not {"analysis_date", "pair", "carry_zscore"}.issubset(df.columns):
            return pd.Series(dtype=float)

        work = df.copy()
        work["analysis_date"] = pd.to_datetime(work["analysis_date"], errors="coerce")
        work = work.dropna(subset=["analysis_date", "pair"]).sort_values(["analysis_date", "pair"])

        signal_col = "carry_bps" if "carry_bps" in work.columns and work["carry_bps"].notna().any() else "carry_zscore"
        sig_pivot = work.pivot_table(index="analysis_date", columns="pair", values=signal_col).sort_index()
        if len(sig_pivot) < 2:
            return pd.Series(dtype=float)

        has_real_spot = "spot_close" in work.columns and work["spot_close"].notna().any()
        if not has_real_spot:
            # Fail closed: never fabricate P&L from Z-score differences when spot prices are absent
            return pd.Series(dtype=float)

        spot_pivot = work.pivot_table(index="analysis_date", columns="pair", values="spot_close").sort_index()
        carry_pivot = work.pivot_table(index="analysis_date", columns="pair", values="carry_bps").sort_index() if "carry_bps" in work.columns else sig_pivot * 0.0
        day_gaps = pd.Series(sig_pivot.index, index=sig_pivot.index).diff().dt.total_seconds().div(86400.0).fillna(1.0).clip(lower=0.0, upper=10.0)
        spot_ret_pct = spot_pivot.pct_change(fill_method=None) * 100.0
        carry_accrual_pct = carry_pivot.shift(1).div(100.0).mul(day_gaps.div(365.0), axis=0)
        pair_returns = spot_ret_pct.add(carry_accrual_pct, fill_value=0.0)

        daily_pnl = pd.Series(0.0, index=sig_pivot.index)
        dates = list(sig_pivot.index)
        for i in range(1, len(dates)):
            prev_dt = dates[i - 1]
            curr_dt = dates[i]
            prev_sig = sig_pivot.loc[prev_dt].dropna().sort_values()
            if len(prev_sig) < top_n + bottom_n:
                continue
            weights = pd.Series(0.0, index=sig_pivot.columns)
            for p in prev_sig.tail(top_n).index:
                weights[p] = 1.0 / top_n
            for p in prev_sig.head(bottom_n).index:
                weights[p] = -1.0 / bottom_n
            curr_ret = pair_returns.loc[curr_dt].reindex(weights.index).fillna(0.0)
            daily_pnl.loc[curr_dt] = float((weights * curr_ret).sum())
        return daily_pnl.cumsum()

    @classmethod
    def compute_drawdowns(cls, pnl: pd.Series) -> pd.DataFrame:
        """Compute drawdown series from cumulative P&L."""
        if pnl is None or pnl.empty:
            return pd.DataFrame(columns=["cumulative_pnl", "running_max", "drawdown"])
        running_max = pnl.expanding().max()
        drawdown = pnl - running_max
        return pd.DataFrame({"cumulative_pnl": pnl, "running_max": running_max, "drawdown": drawdown})
