import datetime as dt
import numpy as np
import pandas as pd

from src.analytics.curves.tenor_utils import tenor_sort_key
from src.analytics.engines.trade_idea_funnel_engine import CANDIDATE_COLUMNS

SNAPSHOT_COLUMNS = ["Tenor", "Live", "1D Chg (bp)", "Mean", "Std", "Z-Score"]

class RatesRVScannerEngine:
    @staticmethod
    def build_rates_history_snapshot(history: pd.DataFrame, lookback: int = 65) -> pd.DataFrame:
        """Expand cached tenor dictionaries and calculate current RV statistics."""
        required = {"as_of_date", "tenor_rates"}
        if history.empty or not required.issubset(history.columns):
            return pd.DataFrame(columns=SNAPSHOT_COLUMNS)

        rows: list[dict] = []
        for record in history.itertuples(index=False):
            tenor_rates = record.tenor_rates if isinstance(record.tenor_rates, dict) else {}
            row = {"as_of_date": pd.Timestamp(record.as_of_date)}
            row.update(
                {
                    str(tenor): pd.to_numeric(value, errors="coerce")
                    for tenor, value in tenor_rates.items()
                }
            )
            rows.append(row)

        wide = pd.DataFrame(rows).set_index("as_of_date").sort_index().tail(lookback)
        if wide.empty:
            return pd.DataFrame(columns=SNAPSHOT_COLUMNS)
        if {"2Y", "10Y"}.issubset(wide.columns):
            wide["2Y10Y"] = wide["10Y"] - wide["2Y"]
        if {"5Y", "30Y"}.issubset(wide.columns):
            wide["5Y30Y"] = wide["30Y"] - wide["5Y"]

        latest = wide.iloc[-1]
        latest_dt = pd.Timestamp(wide.index[-1]).date()
        previous = wide.iloc[-2] if len(wide) > 1 else latest
        prev_dt = pd.Timestamp(wide.index[-2]).date() if len(wide) > 1 else latest_dt
        bd_gap = int(np.busday_count(prev_dt, latest_dt)) if len(wide) > 1 else 0
        raw_chg_bp = (latest - previous) * 100.0
        # Only populate 1D Chg (bp) when consecutive observations are truly 1 business day apart;
        # across holidays or missing-day gaps, leave 1D Chg as NaN and report Prev Obs Chg + Chg Label honestly.
        chg_label = "1D" if bd_gap == 1 else (f"{bd_gap}BD" if bd_gap > 1 else "N/A")
        one_d_chg = raw_chg_bp.values if bd_gap == 1 else np.full(len(latest), np.nan, dtype=float)
        mean = wide.mean(numeric_only=True)
        std = wide.std(numeric_only=True).replace(0.0, np.nan)
        zscore = (latest - mean) / std

        result = pd.DataFrame(
            {
                "Tenor": latest.index,
                "Live": latest.values,
                "1D Chg (bp)": one_d_chg,
                "Mean": mean.reindex(latest.index).values,
                "Std": std.reindex(latest.index).values,
                "Z-Score": zscore.reindex(latest.index).values,
                "Prev Obs Chg (bp)": raw_chg_bp.values if len(wide) > 1 else np.full(len(latest), np.nan, dtype=float),
                "Chg Gap (BD)": np.full(len(latest), bd_gap, dtype=int),
                "Chg Label": np.full(len(latest), chg_label, dtype=object),
            }
        )
        result = result.dropna(subset=["Live"]).copy()
        if not result.empty:
            result["_sort_k"] = result["Tenor"].map(tenor_sort_key)
            result = result.sort_values("_sort_k", kind="mergesort").drop(columns=["_sort_k"]).reset_index(drop=True)
        return result

    @staticmethod
    def _carry_columns(carry_roll: pd.DataFrame) -> tuple[str | None, str | None]:
        carry_col = next((col for col in carry_roll.columns if col.endswith(" Carry")), None)
        roll_col = next((col for col in carry_roll.columns if col.endswith(" Roll")), None)
        return carry_col, roll_col

    @staticmethod
    def build_rates_rv_candidates(
        snapshot: pd.DataFrame,
        carry_roll: pd.DataFrame,
        currency: str,
        z_threshold: float = 1.5,
    ) -> pd.DataFrame:
        """Convert extreme outright and curve observations into Planning candidates."""
        required = {"Tenor", "Live", "1D Chg (bp)", "Z-Score"}
        if snapshot.empty or not required.issubset(snapshot.columns):
            return pd.DataFrame(columns=CANDIDATE_COLUMNS)

        carry_col, roll_col = RatesRVScannerEngine._carry_columns(carry_roll)
        carry_by_tenor = carry_roll.set_index("Tenor") if "Tenor" in carry_roll.columns else pd.DataFrame()
        candidates: list[dict[str, str]] = []

        for _, row in snapshot.iterrows():
            tenor = str(row["Tenor"])
            zscore = float(row["Z-Score"])
            if not np.isfinite(zscore) or abs(zscore) < z_threshold:
                continue

            is_curve = tenor in {"2Y10Y", "5Y30Y"}
            action = ("FLATTENER" if zscore > 0 else "STEEPENER") if is_curve else ("RECEIVE" if zscore > 0 else "PAY")
            expression = "Curve spread" if is_curve else "Swap"
            chg_label = str(row.get("Chg Label", "1D") or "1D")
            one_d_val = pd.to_numeric(row.get("1D Chg (bp)"), errors="coerce")
            prev_val = pd.to_numeric(row.get("Prev Obs Chg (bp)"), errors="coerce")
            if pd.notna(one_d_val) and np.isfinite(float(one_d_val)):
                chg_str = f"1D {float(one_d_val):+.1f} bp"
            elif pd.notna(prev_val) and np.isfinite(float(prev_val)):
                chg_str = f"{chg_label} {float(prev_val):+.1f} bp"
            else:
                chg_str = f"{chg_label} N/A"
            evidence = (
                f"Level {float(row['Live']):+.3f}% | {chg_str} | "
                f"Z {zscore:+.2f}"
            )

            if not carry_by_tenor.empty and tenor in carry_by_tenor.index:
                carry_row = carry_by_tenor.loc[tenor]
                carry = float(carry_row[carry_col]) if carry_col else np.nan
                roll = float(carry_row[roll_col]) if roll_col else np.nan
                if np.isfinite(carry) and np.isfinite(roll):
                    evidence += f" | Carry {carry:+.1f} bp | Roll {roll:+.1f} bp"

            candidates.append(
                {
                    "Candidate": f"{currency} {tenor} {action}",
                    "Asset Class": "Rates",
                    "Source": "Rates RV",
                    "Expression": expression,
                    "Priority": "High" if abs(zscore) >= 2.0 else "Review",
                    "Evidence": evidence,
                }
            )

        return pd.DataFrame(candidates, columns=CANDIDATE_COLUMNS)

    CURVE_KEY_ALIASES = {
        "EUR-ESTR": "EUR-OIS",
        "EUR_ESTER_OIS": "EUR-OIS",
        "HKD-HIBOR": "HKD-OIS",
        "CNH-SHIBOR": "CNH-OFFSHORE",
        "CNH-IRS": "CNH-OFFSHORE",
        "SGD-SORA": "SGD-OIS",
        "SGD-IRS": "SGD-OIS",
        "KRW-MSB": "KRW-3m-Offsh",
        "KRW-IRS": "KRW-3m-Offsh",
        "JPY-TONA": "JPY-OIS",
        "GBP-SONIA": "GBP-OIS",
    }

    @classmethod
    def resolve_canonical_curve_key(cls, currency: str, curve_key: str | None) -> str:
        raw = str(curve_key or "").strip()
        if raw in cls.CURVE_KEY_ALIASES:
            return cls.CURVE_KEY_ALIASES[raw]
        if raw:
            return raw
        ccy = str(currency or "USD").strip().upper()
        default_map = {
            "USD": "USD-IRS",
            "EUR": "EUR-OIS",
            "HKD": "HKD-OIS",
            "CNH": "CNH-OFFSHORE",
            "SGD": "SGD-OIS",
            "KRW": "KRW-3m-Offsh",
            "GBP": "GBP-OIS",
            "JPY": "JPY-OIS",
        }
        return default_map.get(ccy, f"{ccy}-IRS")

    @staticmethod
    def _compute_causal_regression_fly_series(
        sub: pd.DataFrame,
        w1_k: str,
        b_k: str,
        w2_k: str,
        fly_engine: object,
        structure_name: str,
        repo_rate_bps: float = 0.0,
        min_window: int = 20,
        rolling_window: int = 60,
    ) -> pd.Series:
        """Compute out-of-sample causal rolling/expanding regression-weighted fly spread series.

        Weights applied at observation index ``i`` are fitted strictly on rows
        ``[max(0, i - rolling_window) : i]`` so future yield moves never leak into past spreads.
        """
        n = len(sub)
        if n < 6:
            return pd.Series(dtype=float)
        eff_min = min(max(int(min_window), 5), max(5, n // 2))
        if n <= eff_min:
            return pd.Series(dtype=float)
        vals: list[float] = []
        idxs: list[pd.Timestamp] = []
        w1_arr = sub[w1_k].to_numpy(dtype=float)
        b_arr = sub[b_k].to_numpy(dtype=float)
        w2_arr = sub[w2_k].to_numpy(dtype=float)
        repo_drag = float(repo_rate_bps)
        for i in range(eff_min, n):
            start_i = max(0, i - int(rolling_window)) if rolling_window and rolling_window > 0 else 0
            hist_slice = sub.iloc[start_i:i]
            w1_wt, w2_wt = fly_engine.compute_regression_weights(hist_slice, structure_name)
            vals.append((b_arr[i] - (w1_wt * w1_arr[i] + w2_wt * w2_arr[i])) * 100.0 - repo_drag)
            idxs.append(sub.index[i])
        return pd.Series(vals, index=idxs, dtype=float)

    @staticmethod
    def _compute_causal_duration_fly_series(
        sub: pd.DataFrame,
        w1_k: str,
        b_k: str,
        w2_k: str,
        fly_engine: object,
        structure_name: str,
        repo_rate_bps: float = 0.0,
    ) -> pd.Series:
        """Compute point-in-time duration-weighted fly spread series using each date's own curve."""
        if sub.empty:
            return pd.Series(dtype=float)
        vals: list[float] = []
        w1_arr = sub[w1_k].to_numpy(dtype=float)
        b_arr = sub[b_k].to_numpy(dtype=float)
        w2_arr = sub[w2_k].to_numpy(dtype=float)
        repo_drag = float(repo_rate_bps)
        for i in range(len(sub)):
            day_curve = {w1_k: float(w1_arr[i]), b_k: float(b_arr[i]), w2_k: float(w2_arr[i])}
            w1_wt, w2_wt, _, _, _ = fly_engine.compute_duration_weights(day_curve, structure_name)
            vals.append((b_arr[i] - (w1_wt * w1_arr[i] + w2_wt * w2_arr[i])) * 100.0 - repo_drag)
        return pd.Series(vals, index=sub.index, dtype=float)

    @staticmethod
    def load_rates_rv_scan(
        currency: str,
        curve_key: str,
        lookback: int,
        forward_months: int,
        weighting_scheme: str = "Duration-Weighted",
        repo_rate_bps: float = 0.0,
    ) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
        """Load cached curves and return statistics, carry/roll, candidates, and DV01-neutral fly spread table."""
        from src.analytics.curves.curve_cache_manager import get_curve_history
        from src.analytics.engines.rates_rv_engine import RatesRVEngine

        empty_fly_df = pd.DataFrame(columns=[
            "Structure",
            "Hedge Ratio (w1/Belly/w2)",
            "DV01-Neutral Fly (bp)",
            "3M Roll Carry (bp)",
            "Repo Financing Drag (bp)",
            "Roll-Adj Z-Score",
            "Recommendation",
        ])

        end_date = dt.date.today()
        start_date = end_date - dt.timedelta(days=max(lookback * 3, 120))
        resolved_key = RatesRVScannerEngine.resolve_canonical_curve_key(currency, curve_key)
        history = pd.DataFrame()
        ccy_up = str(currency or "USD").strip().upper()
        candidate_keys = list(dict.fromkeys([
            resolved_key,
            str(curve_key or "").strip(),
            f"{ccy_up}-OIS",
            f"{ccy_up}-IRS",
            f"{ccy_up}-OFFSHORE",
        ]))
        last_exc = None
        for ckey in candidate_keys:
            if not ckey:
                continue
            try:
                history = get_curve_history(ckey, start_date=start_date, end_date=end_date)
                if history is not None and not history.empty:
                    break
            except Exception as exc:
                last_exc = exc
        if (history is None or history.empty) and last_exc is not None:
            raise last_exc
        snapshot = RatesRVScannerEngine.build_rates_history_snapshot(history, lookback=lookback)
        if history.empty:
            return snapshot, pd.DataFrame(), pd.DataFrame(columns=CANDIDATE_COLUMNS), empty_fly_df

        latest_rates = history.sort_values("as_of_date").iloc[-1]["tenor_rates"]
        carry_roll = RatesRVEngine().compute_carry_and_roll(
            currency,
            latest_rates if isinstance(latest_rates, dict) else {},
            forward_months=forward_months,
        )
        if not carry_roll.empty and "Tenor" in carry_roll.columns:
            carry_roll = carry_roll.copy()
            carry_roll["_sort_k"] = carry_roll["Tenor"].map(tenor_sort_key)
            carry_roll = carry_roll.sort_values("_sort_k", kind="mergesort").drop(columns=["_sort_k"]).reset_index(drop=True)
        candidates = RatesRVScannerEngine.build_rates_rv_candidates(snapshot, carry_roll, currency)
        
        # Calculate historical wide yield matrix & per-structure historical fly series for lookback reactivity
        hist_rows = []
        for record in history.itertuples(index=False):
            t_rates = record.tenor_rates if isinstance(record.tenor_rates, dict) else {}
            r = {"as_of_date": pd.Timestamp(record.as_of_date)}
            r.update({str(t): pd.to_numeric(v, errors="coerce") for t, v in t_rates.items()})
            hist_rows.append(r)
        wide_hist = pd.DataFrame(hist_rows).set_index("as_of_date").sort_index().tail(int(lookback or 65)) if hist_rows else pd.DataFrame()
        if not wide_hist.empty and "1Y" not in wide_hist.columns and "12M" in wide_hist.columns:
            wide_hist["1Y"] = wide_hist["12M"]

        # Calculate Curvature Butterfly Metrics with Roll-Down Adjusted Z-Scores
        from src.pricing.rates.butterfly_engine import ButterflyEngine
        fly_engine = ButterflyEngine()
        latest_rates_dict = dict(latest_rates) if isinstance(latest_rates, dict) else {}
        if "1Y" not in latest_rates_dict and "12M" in latest_rates_dict:
            latest_rates_dict["1Y"] = latest_rates_dict["12M"]
        hist_fly_series: dict[str, pd.Series] = {}
        if not wide_hist.empty:
            for struct in fly_engine.FLY_STRUCTURES:
                s_name = struct["name"]
                w1_k, b_k, w2_k = struct["w1"], struct["body"], struct["w2"]
                if {w1_k, b_k, w2_k}.issubset(wide_hist.columns):
                    sub = wide_hist[[w1_k, b_k, w2_k]].apply(pd.to_numeric, errors="coerce").dropna()
                    if not sub.empty:
                        if weighting_scheme == "Duration-Weighted":
                            hist_fly_series[s_name] = RatesRVScannerEngine._compute_causal_duration_fly_series(
                                sub, w1_k, b_k, w2_k, fly_engine, s_name, repo_rate_bps=repo_rate_bps
                            )
                        elif weighting_scheme == "Regression-Weighted":
                            hist_fly_series[s_name] = RatesRVScannerEngine._compute_causal_regression_fly_series(
                                sub, w1_k, b_k, w2_k, fly_engine, s_name, repo_rate_bps=repo_rate_bps
                            )
                        else:
                            hist_fly_series[s_name] = (2.0 * sub[b_k] - sub[w1_k] - sub[w2_k]) * 100.0 - float(repo_rate_bps)

        fly_metrics = fly_engine.analyze_butterflies_for_curve(
            currency,
            latest_rates_dict,
            hist_fly_series=hist_fly_series,
            weighting_scheme=weighting_scheme,
            repo_rate_bps=repo_rate_bps,
            hist_yields_df=wide_hist,
        )
        fly_df = pd.DataFrame([
            {
                "Structure": m.structure,
                "Hedge Ratio (w1/Belly/w2)": f"{m.w1_weight:.2f} / 1.00 / {m.w2_weight:.2f}",
                "DV01-Neutral Fly (bp)": round(m.spot_fly_bps, 2),
                "3M Roll Carry (bp)": round(m.fly_roll_3m_bps, 2),
                "Repo Financing Drag (bp)": round(m.net_repo_drag_bps, 2),
                "Roll-Adj Z-Score": round(m.roll_adjusted_z_score, 2),
                "Recommendation": m.recommendation,
            }
            for m in fly_metrics
        ])
        
        return snapshot, carry_roll, candidates, fly_df


build_rates_history_snapshot = RatesRVScannerEngine.build_rates_history_snapshot
build_rates_rv_candidates = RatesRVScannerEngine.build_rates_rv_candidates

# =============================================================================
# Cross-Currency Basis Term Structure & Forward Basis Specifications
# =============================================================================

XCCY_SEGMENTS = ["0x3M", "3x6M", "6x9M", "9x12M"]

XCCY_PAIR_SPECS = {
    "USDKRW": {
        "day_count": "Act/365",
        "day_count_basis": 365.0,
        "irs_curve_key": "KRW-3m-Offsh",
        "fx_ticker": "USDKRW Curncy",
        "pts_tickers": {"3M": "KWN3M Curncy", "6M": "KWN6M Curncy", "12M": "KWN12M Curncy"},
        "usd_is_base": True,
    },
    "USDJPY": {
        "day_count": "Act/365",
        "day_count_basis": 365.0,
        "irs_curve_key": "JPY-OIS",
        "fx_ticker": "USDJPY Curncy",
        "pts_tickers": {"3M": "JPY3M Curncy", "6M": "JPY6M Curncy", "12M": "JPY12M Curncy"},
        "usd_is_base": True,
    },
    "EURUSD": {
        "day_count": "Act/360",
        "day_count_basis": 360.0,
        "irs_curve_key": "EUR-OIS",
        "fx_ticker": "EURUSD Curncy",
        "pts_tickers": {
            "3M": "EUR3M Curncy",
            "6M": "EUR6M Curncy",
            "9M": "EUR9M Curncy",
            "12M": "EUR12M Curncy",
        },
        "usd_is_base": False,
    },
    "USDTWD": {
        "day_count": "Act/365",
        "day_count_basis": 365.0,
        "irs_curve_key": "TWD-IRS",
        "fx_ticker": "USDTWD Curncy",
        "pts_tickers": {"3M": "NTN3M Curncy", "6M": "NTN6M Curncy", "12M": "NTN12M Curncy"},
        "usd_is_base": True,
    },
    "USDINR": {
        "day_count": "Act/365",
        "day_count_basis": 365.0,
        "irs_curve_key": "INR-MIFOR",
        "fx_ticker": "USDINR Curncy",
        "pts_tickers": {"3M": "IRN3M Curncy", "6M": "IRN6M Curncy", "12M": "IRN12M Curncy"},
        "usd_is_base": True,
    },
}


def _xccy_unavailable(pair: str, day_count: str, reason: str) -> dict:
    """Return a fail-closed UNAVAILABLE XCCY forward basis contract."""
    from src.data.access.types import DataStatus

    return {
        "pair": pair,
        "day_count": day_count,
        "data_status": DataStatus.UNAVAILABLE.value,
        "spot_fx": None,
        "segments": [],
        "fwd_basis_slope_bps": None,
        "fly_curvature_bps": None,
        "message": reason,
    }


def _load_curve_short_end(curve_key: str, start_date: dt.date, end_date: dt.date) -> pd.DataFrame:
    """Load 3M/6M/9M/12M daily curve rates (%) from curve_objects."""
    from src.analytics.curves.curve_cache_manager import get_curve_history

    try:
        hist = get_curve_history(curve_key, start_date=start_date, end_date=end_date)
    except Exception:
        return pd.DataFrame()
    if hist is None or hist.empty:
        return pd.DataFrame()
    rows = []
    for rec in hist.itertuples(index=False):
        tr = rec.tenor_rates if isinstance(rec.tenor_rates, dict) else {}
        r3 = pd.to_numeric(tr.get("3M"), errors="coerce")
        r6 = pd.to_numeric(tr.get("6M"), errors="coerce")
        r9 = pd.to_numeric(tr.get("9M"), errors="coerce")
        r12 = pd.to_numeric(tr.get("12M", tr.get("1Y")), errors="coerce")
        if pd.isna(r9) and pd.notna(r6) and pd.notna(r12):
            r9 = 0.5 * (float(r6) + float(r12))
        if all(pd.notna(v) for v in (r3, r6, r9, r12)):
            rows.append({
                "date": pd.Timestamp(rec.as_of_date).normalize(),
                "3M": float(r3),
                "6M": float(r6),
                "9M": float(r9),
                "12M": float(r12),
            })
    if not rows:
        return pd.DataFrame()
    return pd.DataFrame(rows).drop_duplicates(subset=["date"], keep="last").set_index("date").sort_index()


def _extract_3m_forward_segments(rates_pct: pd.DataFrame, basis: float) -> pd.DataFrame:
    """Extract 0x3M, 3x6M, 6x9M, 9x12M simple forward rates (%) via money-market DF ratios."""
    t3, t6, t9, t12 = 90.0 / basis, 180.0 / basis, 270.0 / basis, 360.0 / basis
    df3 = 1.0 / (1.0 + (rates_pct["3M"] / 100.0) * t3)
    df6 = 1.0 / (1.0 + (rates_pct["6M"] / 100.0) * t6)
    df9 = 1.0 / (1.0 + (rates_pct["9M"] / 100.0) * t9)
    df12 = 1.0 / (1.0 + (rates_pct["12M"] / 100.0) * t12)
    dt_seg = 90.0 / basis
    return pd.DataFrame(
        {
            "0x3M": rates_pct["3M"],
            "3x6M": ((df3 / df6) - 1.0) / dt_seg * 100.0,
            "6x9M": ((df6 / df9) - 1.0) / dt_seg * 100.0,
            "9x12M": ((df9 / df12) - 1.0) / dt_seg * 100.0,
        },
        index=rates_pct.index,
    )


def _compute_cip_implied_local_rates(
    spot: pd.Series,
    pts_df: pd.DataFrame,
    usd_pct: pd.DataFrame,
    scale: float,
    basis: float,
    usd_is_base: bool,
) -> pd.DataFrame:
    """Compute CIP FX-implied local zero rates (%) for 3M, 6M, 9M, 12M."""
    tenor_days = {"3M": 90.0, "6M": 180.0, "9M": 270.0, "12M": 360.0}
    out = pd.DataFrame(index=spot.index)
    for tenor, days in tenor_days.items():
        tau = days / basis
        fwd = spot + pts_df[tenor] / scale
        r_usd = usd_pct[tenor] / 100.0
        ratio = (fwd / spot) if usd_is_base else (spot / fwd)
        out[tenor] = ((ratio * (1.0 + r_usd * tau) - 1.0) / tau) * 100.0
    return out


def compute_xccy_forward_basis_matrix(pair: str) -> dict:
    """Construct forward basis segments (0x3M..9x12M) strictly from live DAO data.

    Fails closed with ``data_status="UNAVAILABLE"`` whenever canonical FX spot,
    swap points, USD curve, or local IRS curve history is unavailable. Zero
    hardcoded fallback rates or synthetic cross-sectional Z-scores are used.
    """
    from src.data import unified_dao
    from src.data.access.types import DataStatus
    from src.pricing.fx_forward_pricer import FXForwardPricer

    pair_u = str(pair or "USDKRW").strip().upper()
    spec = XCCY_PAIR_SPECS.get(pair_u)
    if spec is None:
        return _xccy_unavailable(pair_u, "Act/365", f"Unsupported XCCY pair: {pair_u}")

    day_count = str(spec["day_count"])
    basis = float(spec["day_count_basis"])
    today = dt.date.today()
    start_d = today - dt.timedelta(days=150)

    usd_curve = _load_curve_short_end("USD-IRS", start_d, today)
    local_curve = _load_curve_short_end(str(spec["irs_curve_key"]), start_d, today)
    if usd_curve.empty or local_curve.empty:
        return _xccy_unavailable(
            pair_u, day_count,
            f"Missing canonical curve history for USD-IRS or {spec['irs_curve_key']}.",
        )

    pts_map: dict[str, str] = dict(spec["pts_tickers"])
    fx_syms = tuple([str(spec["fx_ticker"])] + list(pts_map.values()))
    try:
        res_fx = unified_dao.market.ensure_history(
            symbols=fx_syms, start=start_d, end=today, fields=("close_price",), allow_ingest=False,
        )
        df_fx = res_fx.data if getattr(res_fx, "data", None) is not None else pd.DataFrame()
    except Exception as exc:
        return _xccy_unavailable(pair_u, day_count, f"DAO FX history read failed: {exc}")

    fx_tkr = str(spec["fx_ticker"])
    req_pts = [pts_map["3M"], pts_map["6M"], pts_map["12M"]]
    if df_fx.empty or fx_tkr not in df_fx.columns or not all(c in df_fx.columns for c in req_pts):
        return _xccy_unavailable(pair_u, day_count, f"Missing canonical FX spot or 3M/6M/12M swap points for {pair_u}.")

    df_fx = df_fx.copy()
    df_fx.index = pd.to_datetime(df_fx.index).normalize()
    df_fx = df_fx.sort_index().apply(pd.to_numeric, errors="coerce")
    pts_df = pd.DataFrame(index=df_fx.index)
    pts_df["3M"] = df_fx[pts_map["3M"]]
    pts_df["6M"] = df_fx[pts_map["6M"]]
    pts_df["12M"] = df_fx[pts_map["12M"]]
    if "9M" in pts_map and pts_map["9M"] in df_fx.columns and df_fx[pts_map["9M"]].notna().sum() >= 5:
        pts_df["9M"] = df_fx[pts_map["9M"]].combine_first(0.5 * (pts_df["6M"] + pts_df["12M"]))
    else:
        pts_df["9M"] = 0.5 * (pts_df["6M"] + pts_df["12M"])

    idx = df_fx.index
    spot_s = df_fx[fx_tkr].ffill(limit=5)
    pts_aligned = pts_df.ffill(limit=10)
    usd_aligned = usd_curve.reindex(idx).ffill(limit=15)
    loc_aligned = local_curve.reindex(idx).ffill(limit=15)

    valid_mask = spot_s.gt(0) & pts_aligned.notna().all(axis=1) & usd_aligned.notna().all(axis=1) & loc_aligned.notna().all(axis=1)
    if int(valid_mask.sum()) < 2:
        return _xccy_unavailable(pair_u, day_count, f"Insufficient aligned live observations for {pair_u}.")

    spot_v = spot_s.loc[valid_mask]
    pts_v = pts_aligned.loc[valid_mask]
    usd_v = usd_aligned.loc[valid_mask]
    loc_v = loc_aligned.loc[valid_mask]

    scale = FXForwardPricer.pip_scale(pair_u)
    fx_imp_zero = _compute_cip_implied_local_rates(spot_v, pts_v, usd_v, scale, basis, bool(spec["usd_is_base"]))
    usd_fwd = _extract_3m_forward_segments(usd_v, basis)
    irs_fwd = _extract_3m_forward_segments(loc_v, basis)
    fx_imp_fwd = _extract_3m_forward_segments(fx_imp_zero, basis)
    basis_hist = (fx_imp_fwd - irs_fwd) * 100.0

    tail_60 = basis_hist.tail(60)
    mean_60 = tail_60.mean()
    std_60 = tail_60.std(ddof=1).replace(0.0, np.nan)
    latest_basis = basis_hist.iloc[-1]
    latest_z = (latest_basis - mean_60) / std_60

    segments_data = []
    for seg in XCCY_SEGMENTS:
        z_val = float(latest_z[seg]) if pd.notna(latest_z[seg]) and np.isfinite(latest_z[seg]) else 0.0
        signal = "PAY_BASIS_OPPORTUNITY" if z_val <= -1.5 else ("RECEIVE_BASIS_OPPORTUNITY" if z_val >= 1.5 else "NEUTRAL")
        segments_data.append({
            "segment": seg,
            "day_count": day_count,
            "forward_irs_pct": round(float(irs_fwd[seg].iloc[-1]), 4),
            "usd_fwd_rate_pct": round(float(usd_fwd[seg].iloc[-1]), 4),
            "fx_implied_rate_pct": round(float(fx_imp_fwd[seg].iloc[-1]), 4),
            "implied_basis_bps": round(float(latest_basis[seg]), 2),
            "z_score_60d": round(z_val, 2),
            "signal": signal,
        })

    b_0x3, b_3x6, b_6x9, b_9x12 = (s["implied_basis_bps"] for s in segments_data)
    return {
        "pair": pair_u,
        "day_count": day_count,
        "data_status": DataStatus.VALID.value,
        "spot_fx": round(float(spot_v.iloc[-1]), 6),
        "as_of_date": spot_v.index[-1].date().isoformat(),
        "segments": segments_data,
        "fwd_basis_slope_bps": round(b_9x12 - b_0x3, 2),
        "fly_curvature_bps": round(2.0 * b_3x6 - (b_0x3 + b_6x9), 2),
    }


# Export on RatesRVScannerEngine class as well
RatesRVScannerEngine.compute_xccy_forward_basis_matrix = staticmethod(compute_xccy_forward_basis_matrix)

