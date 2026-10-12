import datetime as dt
import numpy as np
import pandas as pd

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
        previous = wide.iloc[-2] if len(wide) > 1 else latest
        mean = wide.mean(numeric_only=True)
        std = wide.std(numeric_only=True).replace(0.0, np.nan)
        zscore = (latest - mean) / std

        result = pd.DataFrame(
            {
                "Tenor": latest.index,
                "Live": latest.values,
                "1D Chg (bp)": ((latest - previous) * 100.0).values,
                "Mean": mean.reindex(latest.index).values,
                "Std": std.reindex(latest.index).values,
                "Z-Score": zscore.reindex(latest.index).values,
            }
        )
        return result.dropna(subset=["Live"]).reset_index(drop=True)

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
            evidence = (
                f"Level {float(row['Live']):+.3f}% | 1D {float(row['1D Chg (bp)']):+.1f} bp | "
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

    @staticmethod
    def load_rates_rv_scan(
        currency: str,
        curve_key: str,
        lookback: int,
        forward_months: int,
    ) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
        """Load cached curves and return statistics, carry/roll, and candidates."""
        from src.analytics.curves.curve_cache_manager import get_curve_history
        from src.analytics.engines.rates_rv_engine import RatesRVEngine

        end_date = dt.date.today()
        start_date = end_date - dt.timedelta(days=max(lookback * 3, 120))
        history = get_curve_history(curve_key, start_date=start_date, end_date=end_date)
        snapshot = RatesRVScannerEngine.build_rates_history_snapshot(history, lookback=lookback)
        if history.empty:
            return snapshot, pd.DataFrame(), pd.DataFrame(columns=CANDIDATE_COLUMNS), pd.DataFrame()

        latest_rates = history.sort_values("as_of_date").iloc[-1]["tenor_rates"]
        carry_roll = RatesRVEngine().compute_carry_and_roll(
            currency,
            latest_rates if isinstance(latest_rates, dict) else {},
            forward_months=forward_months,
        )
        candidates = RatesRVScannerEngine.build_rates_rv_candidates(snapshot, carry_roll, currency)
        
        # Calculate Curvature Butterfly Metrics with Roll-Down Adjusted Z-Scores
        from src.pricing.rates.butterfly_engine import ButterflyEngine
        fly_engine = ButterflyEngine()
        fly_metrics = fly_engine.analyze_butterflies_for_curve(currency, latest_rates if isinstance(latest_rates, dict) else {})
        fly_df = pd.DataFrame([
            {
                "Structure": m.structure,
                "Spot Fly (bp)": round(m.spot_fly_bps, 2),
                "Fwd 3M Fly (bp)": round(m.forward_3m_fly_bps, 2),
                "3M Roll (bp)": round(m.fly_roll_3m_bps, 2),
                "Slope Adj (bp)": round(m.slope_adj_bps, 2),
                "DV01 W2": round(m.dv01_w2_weight, 2),
                "Roll-Adj Z": round(m.roll_adjusted_z_score, 2),
                "Recommendation": m.recommendation
            }
            for m in fly_metrics
        ])
        
        return snapshot, carry_roll, candidates, fly_df


build_rates_history_snapshot = RatesRVScannerEngine.build_rates_history_snapshot
build_rates_rv_candidates = RatesRVScannerEngine.build_rates_rv_candidates
