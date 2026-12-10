# -*- coding: utf-8 -*-
import pandas as pd
import numpy as np
import hashlib
import json
import math
import os
import pickle
import time
from datetime import datetime, timedelta
import logging

# Overlapping/importing existing modules
from src.data.s_data_analysis import s_data_analysis
from src.data import dao, unified_dao
from src.backtest.pnl_vector import RollDataRequiredError, RollSpec, interval_roll_bps

# Try importing quantstats for world-class metrics, fallback to local computations
try:
    import quantstats as qs
    HAS_QS = True
except ImportError:
    HAS_QS = False

logger = logging.getLogger(__name__)

_EVENT_STUDY_CACHE_DIR = os.path.abspath(os.path.join(".dash_cache", "event_study"))
_MEMORY_CACHE: dict[str, tuple[dict, float]] = {}

class EventStudyEngine:
    """
    World-Class Multi-Asset Event Study Trade Valuation Engine.
    Values trade paths including Spot returns and custom Carry/Roll curves.
    """
    def __init__(self, data_access=None):
        self._custom_dao = data_access is not None
        self._dao = data_access or dao
        self._unified_dao = self._dao

    @staticmethod
    def _normalize_history(frame: pd.DataFrame, symbol: str) -> pd.DataFrame:
        if frame is None or frame.empty:
            raise ValueError(f"History frame for {symbol} is empty.")
        if symbol in frame.columns:
            res = frame[[symbol]].copy()
            res.columns = ["close"]
            if not isinstance(res.index, pd.DatetimeIndex):
                res.index = pd.to_datetime(res.index)
            return res.dropna().sort_index()
        if (isinstance(frame.index, pd.DatetimeIndex) or frame.index.name in ("datetime", "trade_date")) and len(frame.columns) == 1:
            res = frame.copy()
            res.columns = ["close"]
            if not isinstance(res.index, pd.DatetimeIndex):
                res.index = pd.to_datetime(res.index)
            return res.dropna().sort_index()
        date_column = "trade_date" if "trade_date" in frame.columns else ("datetime" if "datetime" in frame.columns else None)
        if date_column is not None:
            normalized = frame.copy()
            if "symbol" in normalized.columns:
                sym_matches = normalized[normalized["symbol"] == symbol]
                if not sym_matches.empty:
                    normalized = sym_matches
            close_col = next((c for c in ("close_price", "close", "price", "value", "rate", "sett_price") if c in normalized.columns), None)
            if close_col:
                normalized[date_column] = pd.to_datetime(normalized[date_column])
                return normalized.rename(columns={date_column: "datetime", close_col: "close"}).set_index("datetime").sort_index()[["close"]].dropna()
        raise ValueError(f"Unified DAO history format unrecognized for {symbol}.")

    def _market_history(self, symbol: str, start, end) -> tuple[pd.DataFrame, list[str]]:
        from datetime import timezone
        from src.data.access.types import AccessPolicy
        try:
            kwargs = {
                "symbols": (symbol,),
                "start": start,
                "end": end,
                "fields": ("close_price",),
                "policy": AccessPolicy.ANALYSIS if self._custom_dao else AccessPolicy.BACKTEST,
            }
            if not self._custom_dao:
                kwargs["knowledge_cutoff"] = datetime.now(timezone.utc)
            result = self._unified_dao.market.history(**kwargs)
            frame = result.data if getattr(result, "data", None) is not None and not getattr(result.data, "empty", True) else None
            if frame is None or frame.empty:
                return pd.DataFrame(), [warning.message for warning in getattr(result, "warnings", ())]
            warnings = [warning.message for warning in getattr(result, "warnings", ())]
            return self._normalize_history(frame, symbol), warnings
        except Exception as e:
            return pd.DataFrame(), [str(e)]

    def _resolve_symbol(self, asset_class: str, ticker: str) -> str:
        spot_symbol, _ = self._get_table_names(asset_class, ticker)
        return spot_symbol

    def _get_table_names(self, asset_class: str, ticker: str) -> tuple[str, str | None]:
        """
        Maps standard asset class ticker keys to database tables: (Spot Table, Roll/Fwd Table)
        """
        ac = (asset_class or "").lower()
        t = (ticker or "").upper().strip()

        if ac == "fx":
            mapping = {
                "DXY": ("DXY Index", None),
                "DXY INDEX": ("DXY Index", None),
                "EURUSD": ("EURUSD Curncy", "fx_carry"),
                "GBPUSD": ("GBPUSD Curncy", "fx_carry"),
                "USDJPY": ("USDJPY Curncy", "fx_carry"),
                "AUDUSD": ("AUDUSD Curncy", "fx_carry"),
                "NZDUSD": ("NZDUSD Curncy", "fx_carry"),
                "USDCNH": ("USDCNH Curncy", "fx_carry"),
                "USDCAD": ("USDCAD Curncy", "fx_carry"),
                "USDCHF": ("USDCHF Curncy", "fx_carry"),
                "USDSGD": ("USDSGD Curncy", "fx_carry"),
                "USDKRW": ("USDKRW Curncy", "fx_carry"),
                "USDILS": ("USDILS Curncy", "fx_carry"),
                "USDTHB": ("USDTHB Curncy", "fx_carry"),
            }
            if t in mapping:
                return mapping[t]
            if len(t) == 3 and t.isalpha():
                return (f"{t} Index", None)
            return (f"{t} Curncy", "fx_carry")
            
        elif ac == "commodities":
            mapping = {
                "GOLD": ("GC1 Comdty", None),
                "XAUUSD": ("XAU Curncy", None),
                "SILVER": ("SI1 Comdty", None),
                "COPPER": ("HG1 Comdty", None),
                "ALUMINUM": ("LA1 Comdty", None),
                "CO2": ("MO1 Comdty", None)
            }
            return mapping.get(t, ("GC1 Comdty", None))

        elif ac == "rates":
            mapping = {
                "USGG10YR": ("USGG10YR Index", None),
                "US10Y": ("USGG10YR Index", None),
                "USGG2YR": ("USGG2YR Index", None),
                "US2Y": ("USGG2YR Index", None),
                "GT10": ("GT10 Govt", None)
            }
            return mapping.get(t, (f"{t} Index", None))

        elif ac == "equities":
            mapping = {
                "SPX": ("SPX Index", None),
                "NASDAQ": ("CCMP Index", None),
                "NDX": ("NDX Index", None),
                "HSI": ("HSI Index", None),
                "KOSPI": ("KOSPI Index", None)
            }
            return mapping.get(t, (f"{t} Index", None))

        return (f"{t} Curncy", None)

    def run_event_study(self, 
                        asset_class: str = "equities",
                        ticker: str = "SPX", 
                        trigger_dates: list = None, 
                        direction: str = "long", 
                        holding_months: int = 3,
                        roll_time_cut: str = "5pm_ny",
                        roll_mode: str = "legacy",
                        roll_value_bps: float | None = None,
                        pre_event_days: int = 0) -> dict:
        """
        Runs the multi-asset event study, calculating exact daily PnL vectors.
        """
        raw_ticker = str(ticker or "").upper().replace("/", "").strip()
        if raw_ticker.endswith(" INDEX"):
            normalized_ticker = raw_ticker[:-6].strip()
        elif raw_ticker.endswith(" CURNCY"):
            normalized_ticker = raw_ticker[:-7].strip()
        else:
            normalized_ticker = raw_ticker

        if (asset_class or "").lower() == "fx" and (
            len(normalized_ticker) not in (3, 6) or not normalized_ticker.isalpha()
        ):
            return {
                "success": False,
                "msg": f"FX pair {ticker!r} was not found: use a six-letter pair such as USDJPY or a 3-letter FX index such as DXY.",
            }
        ticker = normalized_ticker if (asset_class or "").lower() == "fx" else ticker

        # Check 2-tier disk + memory cache (24h TTL)
        cache_key = None
        if not self._custom_dao:
            try:
                cache_payload = {
                    "v": 2,
                    "ac": str(asset_class or "").lower(),
                    "t": str(ticker or "").upper(),
                    "dates": sorted(str(d) for d in (trigger_dates or [])),
                    "dir": str(direction or "long").lower(),
                    "h": int(holding_months or 3),
                    "cut": str(roll_time_cut or "16:30"),
                    "mode": str(roll_mode or "legacy"),
                    "val": float(roll_value_bps or 0.0),
                    "pre": int(pre_event_days or 0),
                }
                cache_repr = json.dumps(cache_payload, sort_keys=True)
                cache_key = hashlib.sha256(cache_repr.encode("utf-8")).hexdigest()

                # Tier 1: In-memory cache
                if cache_key in _MEMORY_CACHE:
                    cached_res, ts = _MEMORY_CACHE[cache_key]
                    if time.time() - ts < 86400:
                        return cached_res

                # Tier 2: Persistent disk cache
                cache_file = os.path.join(_EVENT_STUDY_CACHE_DIR, f"{cache_key}.pkl")
                if os.path.exists(cache_file):
                    if time.time() - os.path.getmtime(cache_file) < 86400:
                        with open(cache_file, "rb") as f:
                            cached_res = pickle.load(f)
                            _MEMORY_CACHE[cache_key] = (cached_res, time.time())
                            return cached_res
            except Exception:
                pass

        spot_symbol, fwd_symbol = self._get_table_names(asset_class, ticker)
        warnings: list[str] = []
        if not trigger_dates:
            return {"success": False, "msg": "At least one trigger date is required."}
        parsed_trigger_dates = [pd.to_datetime(value) for value in trigger_dates]
        pre_cal_buffer = max(int(pre_event_days or 0) * 2 + 20, 10)
        query_start = (min(parsed_trigger_dates) - timedelta(days=pre_cal_buffer)).date()
        query_end = min(
            (
                max(parsed_trigger_dates)
                + timedelta(days=holding_months * 30 + 10)
            ).date(),
            datetime.now().date(),
        )
        
        # 1. Load spot prices exclusively through the unified unified_dao.
        try:
            spot_df, spot_warnings = self._market_history(
                spot_symbol, query_start, query_end
            )
            if spot_df.empty and str(ticker).upper() == "NDX":
                spot_df, spot_warnings = self._market_history(
                    "CCMP Index", query_start, query_end
                )
            warnings.extend(spot_warnings)
        except Exception as e:
            logger.error("Unified DAO market history failed for %s: %s", spot_symbol, e)
            return {
                "success": False,
                "msg": (
                    f"Unified DAO market history is unavailable for {spot_symbol}. "
                    "The event study is blocked."
                ),
            }

        if spot_df.empty:
            return {
                "success": False,
                "msg": (
                    f"Unified DAO returned no spot history for {spot_symbol}. "
                    "The event study is blocked."
                ),
            }

        # 2. Resolve the explicit Carry/Roll contract. ``legacy`` is retained
        # for API compatibility; the active UI always sends an explicit mode.
        carry_df = pd.DataFrame()
        ac = (asset_class or "equities").lower()
        requested_roll_mode = str(roll_mode or "legacy").strip().lower()
        load_market_roll = requested_roll_mode in {"legacy", "canonical_annualized_bps"}

        if ac == "fx" and load_market_roll and fwd_symbol is not None:
            try:
                if not self._custom_dao:
                    from src.analytics.engines.fx_carry_engine import FXCarryEngine
                    carry_df = FXCarryEngine.fetch_fx_carry_data()
                    if not carry_df.empty:
                        carry_df["analysis_date"] = pd.to_datetime(carry_df["analysis_date"])
                        carry_df = carry_df[
                            (carry_df["pair"] == ticker)
                            & (carry_df["analysis_date"] >= pd.Timestamp(query_start))
                        ].set_index("analysis_date").sort_index()
                if carry_df.empty:
                    carry_result = self._unified_dao.datasets.load(
                        "analytics.fx_carry.history",
                        filters={"start_date": query_start},
                    )
                    carry_df = carry_result.require_usable().copy()
                    warnings.extend(warning.message for warning in carry_result.warnings)
                    if "pair" in carry_df.columns:
                        carry_df = carry_df[carry_df["pair"] == ticker]
                    if "analysis_date" not in carry_df.columns or "carry_bps" not in carry_df.columns:
                        raise ValueError("carry history requires analysis_date and carry_bps columns")
                    carry_df["analysis_date"] = pd.to_datetime(carry_df["analysis_date"])
                    carry_df = carry_df.set_index("analysis_date").sort_index()
            except Exception as e:
                logger.warning("Unified DAO carry history failed for %s: %s", ticker, e)
                carry_df = pd.DataFrame()
                if requested_roll_mode == "canonical_annualized_bps":
                    return {
                        "success": False,
                        "msg": f"Requested canonical roll data is unavailable for {ticker}; the event study was not run.",
                    }
                warnings.append(f"Carry history is unavailable for {ticker}; legacy roll P&L is excluded.")
        elif ac in ["commodities", "equities", "rates"] and load_market_roll:
            if fwd_symbol is not None:
                try:
                    fwd_df, fwd_warnings = self._market_history(
                        fwd_symbol, query_start, query_end
                    )
                    warnings.extend(fwd_warnings)
                    aligned = spot_df.join(fwd_df, lsuffix="_spot", rsuffix="_fwd").dropna()
                    contract_days = 90.0 if ac in ("equities", "rates") else 30.0
                    aligned["carry_bps"] = (
                        ((aligned["close_spot"] - aligned["close_fwd"]) / aligned["close_spot"])
                        * 10_000.0
                        * (365.0 / contract_days)
                    )
                    carry_df = aligned[["carry_bps"]].rename_axis("analysis_date")
                except Exception as e:
                    logger.warning("Unified DAO futures roll failed for %s: %s", ticker, e)
                    carry_df = pd.DataFrame()
                    if requested_roll_mode == "canonical_annualized_bps":
                        return {
                            "success": False,
                            "msg": f"Requested canonical forward/roll data is unavailable for {ticker}; the event study was not run.",
                        }
                    warnings.append(f"Forward history is unavailable for {ticker}; legacy roll P&L is excluded.")
            else:
                carry_df = pd.DataFrame()

        if requested_roll_mode == "canonical_annualized_bps" and carry_df.empty:
            return {
                "success": False,
                "msg": f"Requested canonical roll data is not configured for {ticker}; choose Spot only or a manual roll assumption.",
            }

        if requested_roll_mode in {"manual_annualized_bps", "annualized_bps"}:
            roll_spec = RollSpec(
                mode="annualized_bps",
                value_bps=roll_value_bps,
                source="manual",
                strict=True,
                time_cut=roll_time_cut,
            )
        elif requested_roll_mode in {"manual_daily_bps", "daily_bps"}:
            roll_spec = RollSpec(
                mode="daily_bps",
                value_bps=roll_value_bps,
                source="manual",
                strict=True,
                time_cut=roll_time_cut,
            )
        elif requested_roll_mode == "canonical_annualized_bps":
            carry_series = carry_df["carry_bps"]
            if not carry_series.empty and not spot_df.empty:
                last_carry_dt = carry_series.index.max()
                if spot_df.index.max() > last_carry_dt:
                    warnings.append(
                        f"Canonical carry history for {ticker} ends on {last_carry_dt.strftime('%Y-%m-%d')}; "
                        "carrying latest rate forward for subsequent trading days."
                    )
                carry_series = (
                    carry_series.reindex(carry_series.index.union(spot_df.index))
                    .sort_index()
                    .ffill()
                )
            roll_spec = RollSpec(
                mode="annualized_bps",
                series=carry_series,
                source=f"unified_dao:{ticker}:{roll_time_cut}",
                strict=True,
                time_cut=roll_time_cut,
            )
        elif requested_roll_mode in {"none", "spot_only"}:
            roll_spec = RollSpec.none()
        elif requested_roll_mode == "legacy":
            roll_spec = (
                RollSpec(
                    mode="annualized_bps",
                    series=carry_df["carry_bps"],
                    source=f"unified_dao:{ticker}:legacy",
                    strict=False,
                    time_cut=roll_time_cut,
                )
                if not carry_df.empty and "carry_bps" in carry_df.columns
                else RollSpec.none()
            )
        else:
            return {"success": False, "msg": f"Unsupported roll mode: {roll_mode}."}

        if roll_spec.normalized_mode() != "none" and roll_spec.value_bps is None and roll_spec.series is None:
            return {"success": False, "msg": "The selected manual roll mode requires a roll value in basis points."}

        # Direction coefficient
        dir_coef = 1.0 if (direction or "long").lower() == "long" else -1.0

        results = []
        all_paths = []
        all_spot_paths = []
        all_roll_paths = []
        pnl_vectors = []
        all_final_returns = []
        max_len = holding_months * 22  # approx trading days
        pre_steps = max(int(pre_event_days or 0), 0)
        symmetric_trajectories: list[dict] = []

        for trig_date in trigger_dates:
            trig_dt = pd.to_datetime(trig_date)
            try:
                entry_idx = spot_df.index.get_indexer([trig_dt], method="bfill")[0]
            except Exception:
                continue
            if entry_idx < 0 or entry_idx >= len(spot_df):
                continue
            entry_date = spot_df.index[entry_idx]
            entry_spot = float(spot_df.iloc[entry_idx]["close"])

            target_exit = entry_date + timedelta(days=holding_months * 30)
            try:
                exit_idx = spot_df.index.get_indexer([target_exit], method="ffill")[0]
            except Exception:
                continue
            if exit_idx <= entry_idx:
                continue
            exit_date = spot_df.index[exit_idx]
            exit_spot = float(spot_df.iloc[exit_idx]["close"])

            holding_dates = spot_df.index[entry_idx:exit_idx+1]
            spot_path = spot_df.loc[holding_dates, "close"].values

            try:
                path_roll_bps = interval_roll_bps(
                    pd.DatetimeIndex(holding_dates),
                    pd.Series(1.0, index=holding_dates),
                    roll_spec,
                )
            except RollDataRequiredError as exc:
                return {"success": False, "msg": str(exc)}
            
            path_returns = []
            cumulative_spot_path = []
            cumulative_roll_path = []
            cum_carry_bps = 0.0

            is_rates = (asset_class or "").lower() == "rates"
            t_up = str(ticker or "").upper()
            mod_dur = 1.9 if "2Y" in t_up else (8.0 if ("10Y" in t_up or "GT10" in t_up) else 5.0)
            if is_rates and not any("ModDur" in w for w in warnings):
                warnings.append(f"Rates P&L for {ticker} approximated via yield-change (bps) × Est. ModDur ({mod_dur:.1f}y).")

            for k in range(len(holding_dates)):
                curr_dt = holding_dates[k]
                curr_spot = spot_path[k]
                
                if is_rates:
                    spot_ret_bps = -(curr_spot - entry_spot) * 100.0 * mod_dur * dir_coef
                    spot_ret_pct = spot_ret_bps / 100.0
                else:
                    spot_ret_pct = ((curr_spot - entry_spot) / entry_spot) * 100.0 * dir_coef
                    spot_ret_bps = spot_ret_pct * 100.0
                
                # Carry Roll
                if k > 0:
                    cum_carry_bps += float(path_roll_bps.iloc[k]) * dir_coef

                total_ret_bps = spot_ret_bps + cum_carry_bps
                path_returns.append(total_ret_bps)
                cumulative_spot_path.append(spot_ret_bps)
                cumulative_roll_path.append(cum_carry_bps)

            all_paths.append(path_returns)
            all_spot_paths.append(cumulative_spot_path)
            all_roll_paths.append(cumulative_roll_path)

            # Build pre+post trajectory indexed to T=0 (in bps)
            if pre_steps > 0:
                pre_start_idx = max(0, entry_idx - pre_steps)
                pre_prices = spot_df.iloc[pre_start_idx:entry_idx]["close"].values
                if is_rates:
                    pre_bps = [-(p - entry_spot) * 100.0 * mod_dur * dir_coef for p in pre_prices]
                else:
                    pre_bps = [((p - entry_spot) / entry_spot) * 10000.0 * dir_coef for p in pre_prices]
                if len(pre_bps) < pre_steps:
                    pad_val = pre_bps[0] if pre_bps else 0.0
                    pre_bps = [pad_val] * (pre_steps - len(pre_bps)) + pre_bps
            else:
                pre_bps = []

            post_bps = list(path_returns)
            if len(post_bps) < max_len:
                post_bps = post_bps + [post_bps[-1]] * (max_len - len(post_bps))
            else:
                post_bps = post_bps[:max_len]

            symmetric_trajectories.append({
                "label": trig_dt.strftime("%Y-%m-%d"),
                "year": str(trig_dt.year),
                "path_bps": pre_bps + post_bps,
            })

            spot_cumulative = pd.Series(cumulative_spot_path, index=holding_dates)
            roll_cumulative = pd.Series(cumulative_roll_path, index=holding_dates)
            total_cumulative = pd.Series(path_returns, index=holding_dates)
            path_vector = pd.DataFrame({
                "date": holding_dates,
                "instrument": ticker,
                "position": dir_coef,
                "mark": spot_path,
                "daily_spot_pnl": spot_cumulative.diff().fillna(spot_cumulative.iloc[0]),
                "daily_carry_pnl": 0.0,
                "daily_curve_pnl": 0.0,
                "daily_roll_pnl": roll_cumulative.diff().fillna(roll_cumulative.iloc[0]),
                "daily_transaction_cost": 0.0,
                "daily_fx_conversion_pnl": 0.0,
                "daily_residual_pnl": 0.0,
                "daily_total_pnl": total_cumulative.diff().fillna(total_cumulative.iloc[0]),
                "cumulative_total_pnl": total_cumulative,
                "data_status": "SPOT_ONLY" if roll_spec.normalized_mode() == "none" else "COMPLETE",
                "roll_source": roll_spec.source,
                "pnl_unit": "bps",
            }, index=holding_dates)
            path_vector.index.name = "date_index"
            pnl_vectors.append(path_vector)
            
            # Final Return for stats
            if is_rates:
                spot_ret_bps = -(exit_spot - entry_spot) * 100.0 * mod_dur * dir_coef
                spot_ret_pct = spot_ret_bps / 100.0
            else:
                spot_ret_pct = ((exit_spot - entry_spot) / entry_spot) * 100.0 * dir_coef
                spot_ret_bps = spot_ret_pct * 100.0
            roll_ret_bps = cum_carry_bps
            total_ret_bps = spot_ret_bps + roll_ret_bps
            arr_p = np.asarray(path_returns, dtype=float)
            trade_max_dd = float(np.min(arr_p - np.maximum.accumulate(arr_p))) if len(arr_p) else 0.0
            all_final_returns.append(total_ret_bps / 100.0 / 100.0)  # convert back to decimal returns for quantstats

            results.append({
                "Trigger Date": trig_dt.strftime("%Y-%m-%d"),
                "Entry Date": entry_date.strftime("%Y-%m-%d"),
                "Exit Date": exit_date.strftime("%Y-%m-%d"),
                "Entry Spot": round(entry_spot, 4),
                "Exit Spot": round(exit_spot, 4),
                "Spot Return (%)": round(spot_ret_pct, 2),
                "Roll Return (bps)": round(roll_ret_bps, 1),
                "Total Return (bps)": round(total_ret_bps, 1),
                "Max Drawdown (bps)": round(trade_max_dd, 1),
                "P&L Path": path_returns  # Store full vector
            })

        if not results:
            return {"success": False, "msg": "No trades could be simulated for the provided trigger dates."}

        df_results = pd.DataFrame(results)

        # Standardize path lengths for averaging & per-trade underwater drawdowns
        standardized_paths = []
        standardized_spot_paths = []
        standardized_roll_paths = []
        standardized_dds = []
        for path, spot_values, roll_values in zip(all_paths, all_spot_paths, all_roll_paths):
            if len(path) < max_len:
                path = path + [path[-1]] * (max_len - len(path))
                spot_values = spot_values + [spot_values[-1]] * (max_len - len(spot_values))
                roll_values = roll_values + [roll_values[-1]] * (max_len - len(roll_values))
            else:
                path = path[:max_len]
                spot_values = spot_values[:max_len]
                roll_values = roll_values[:max_len]
            arr = np.asarray(path, dtype=float)
            dd_arr = arr - np.maximum.accumulate(arr)
            standardized_paths.append(path)
            standardized_spot_paths.append(spot_values)
            standardized_roll_paths.append(roll_values)
            standardized_dds.append(dd_arr.tolist())

        avg_path = np.mean(standardized_paths, axis=0)
        avg_spot_path = np.mean(standardized_spot_paths, axis=0)
        avg_roll_path = np.mean(standardized_roll_paths, axis=0)
        std_path = np.std(standardized_paths, axis=0)
        drawdown_path = np.mean(standardized_dds, axis=0).tolist()
        worst_drawdown_path = np.min(standardized_dds, axis=0).tolist()

        sym_matrix = np.array([item["path_bps"] for item in symmetric_trajectories])
        t_axis = list(range(-pre_steps, max_len))
        median_path = np.median(sym_matrix, axis=0).tolist()
        q25_path = np.percentile(sym_matrix, 25, axis=0).tolist()
        q75_path = np.percentile(sym_matrix, 75, axis=0).tolist()

        # Compute World-Class Risk Metrics (signed negative on losses)
        returns_series = pd.Series(all_final_returns)
        var_95 = float(np.percentile(returns_series, 5)) if len(returns_series) > 0 else 0.0
        tail = returns_series[returns_series <= var_95]
        cvar_95 = float(tail.mean()) if not tail.empty else var_95

        # Annualize event-level Sharpe & Sortino by sqrt(events_per_year), NOT daily sqrt(252).
        n_events = len(returns_series)
        events_per_year = 12.0 / max(float(holding_months or 1), 1.0)
        if n_events >= 2 and "Entry Date" in df_results.columns:
            entry_dts = pd.to_datetime(df_results["Entry Date"]).sort_values()
            span_days = float((entry_dts.iloc[-1] - entry_dts.iloc[0]).days)
            if span_days > 0.0:
                events_per_year = min(252.0, (n_events - 1) / (span_days / 365.25))
        ann_factor = math.sqrt(max(events_per_year, 1e-9))

        avg_r = float(returns_series.mean()) if n_events > 0 else 0.0
        std_r = float(returns_series.std(ddof=1)) if n_events > 1 else 0.0
        sharpe = (avg_r / std_r) * ann_factor if std_r > 0.0 else 0.0

        shortfall = np.minimum(returns_series.to_numpy(dtype=float), 0.0)
        downside_dev = float(np.sqrt(np.mean(shortfall ** 2))) if n_events > 0 else 0.0
        sortino = (avg_r / downside_dev) * ann_factor if downside_dev > 0.0 else 0.0

        win_rate = float((returns_series > 0).mean() * 100.0) if n_events > 0 else 0.0
        pos_sum = float(returns_series[returns_series > 0].sum()) if n_events > 0 else 0.0
        neg_sum = float(returns_series[returns_series < 0].sum()) if n_events > 0 else 0.0
        if neg_sum < 0.0:
            profit_factor = abs(pos_sum / neg_sum)
        elif pos_sum > 0.0:
            profit_factor = float("inf")
        else:
            profit_factor = 0.0

        # Calculate time under water percentage across per-trade drawdown paths
        tuw_vals = [
            sum(1 for d in dd if d < 0) / len(dd) * 100.0
            for dd in standardized_dds if len(dd) > 0
        ]
        time_under_water = float(np.mean(tuw_vals)) if tuw_vals else 0.0

        out = {
            "success": True,
            "data_source": "unified_dao",
            "roll_status": "SPOT_ONLY" if roll_spec.normalized_mode() == "none" else "COMPLETE",
            "roll_source": roll_spec.source,
            "roll_time_cut": roll_time_cut,
            "warnings": warnings,
            "results_df": df_results,
            "pnl_vectors": pnl_vectors,
            "summary": {
                "Total Trades": len(df_results),
                "Hit Rate (%)": round(win_rate, 1),
                "Average Return (bps)": round(df_results["Total Return (bps)"].mean(), 1),
                "Max Return (bps)": round(df_results["Total Return (bps)"].max(), 1),
                "Min Return (bps)": round(df_results["Total Return (bps)"].min(), 1),
                "Sharpe Ratio": round(sharpe, 2),
                "Sortino Ratio": round(sortino, 2) if not np.isnan(sortino) else 0.0,
                "Profit Factor": round(profit_factor, 2) if (not np.isnan(profit_factor) and not np.isinf(profit_factor)) else 1.0,
                "Historical VaR (95%, bps)": round(var_95 * 10000.0, 1),
                "CVaR (95%, bps)": round(cvar_95 * 10000.0, 1),
                "Time Under Water (%)": round(time_under_water, 1)
            },
            "avg_path": list(avg_path),
            "avg_spot_path": list(avg_spot_path),
            "avg_roll_path": list(avg_roll_path),
            "std_path": list(std_path),
            "drawdown_path": drawdown_path,
            "worst_drawdown_path": worst_drawdown_path,
            "t_axis": t_axis,
            "median_path": median_path,
            "q25_path": q25_path,
            "q75_path": q75_path,
            "event_trajectories": symmetric_trajectories,
        }

        if cache_key:
            try:
                _MEMORY_CACHE[cache_key] = (out, time.time())
                os.makedirs(_EVENT_STUDY_CACHE_DIR, exist_ok=True)
                cache_file = os.path.join(_EVENT_STUDY_CACHE_DIR, f"{cache_key}.pkl")
                with open(cache_file, "wb") as f:
                    pickle.dump(out, f, protocol=pickle.HIGHEST_PROTOCOL)
            except Exception:
                pass

        return out

    # ------------------------------------------------------------------
    # Event Return Analyzer: symmetric before/after window
    # ------------------------------------------------------------------

    def run_event_return_analysis(
        self,
        symbol: str,
        event_dates: list,
        days_before: int = 30,
        days_after: int = 30,
    ) -> dict:
        """
        Analyse instrument returns in a symmetric window around event dates.

        For each event date, fetches price history covering [T-days_before, T+days_after],
        computes cumulative return indexed to T=0 (the event), and returns individual
        paths plus the cross-event average path with standard deviation and IQR bands.
        """
        warnings: list[str] = []
        if not event_dates:
            return {"success": False, "msg": "At least one event date is required."}

        parsed_dates = [pd.to_datetime(d) for d in event_dates]

        # Generous calendar-day buffer so we have enough trading days
        cal_buffer_before = int(days_before * 1.8) + 10
        cal_buffer_after = int(days_after * 1.8) + 10
        query_start = (min(parsed_dates) - timedelta(days=cal_buffer_before)).date()
        query_end = (max(parsed_dates) + timedelta(days=cal_buffer_after)).date()

        # Fetch price history
        try:
            spot_df, spot_warnings = self._market_history(symbol, query_start, query_end)
            warnings.extend(spot_warnings)
        except Exception as e:
            logger.error("Market history failed for %s: %s", symbol, e)
            return {
                "success": False,
                "msg": f"Could not load market data for {symbol}: {e}",
            }

        if spot_df.empty:
            return {"success": False, "msg": f"No price history returned for {symbol}."}

        total_window = days_before + days_after + 1
        t_axis = list(range(-days_before, days_after + 1))

        events = []
        all_paths = []

        for event_dt in parsed_dates:
            # Map weekend/holiday event dates forward (bfill) to next trading day to avoid look-ahead bias
            try:
                event_idx = spot_df.index.get_indexer([event_dt], method="bfill")[0]
            except Exception:
                warnings.append(f"Could not locate {event_dt.date()} in price data, skipping.")
                continue
            if event_idx < 0 or event_idx >= len(spot_df):
                warnings.append(f"Event date {event_dt.date()} outside price range, skipping.")
                continue

            start_idx = event_idx - days_before
            end_idx = event_idx + days_after

            if start_idx < 0 or end_idx >= len(spot_df):
                warnings.append(
                    f"Insufficient data around {event_dt.date()} "
                    f"(need {days_before}d before and {days_after}d after), skipping."
                )
                continue

            window_prices = spot_df.iloc[start_idx : end_idx + 1]["close"].values
            event_price = float(spot_df.iloc[event_idx]["close"])

            # Cumulative return in % indexed to T=0
            cum_returns = ((window_prices / event_price) - 1.0) * 100.0

            if len(cum_returns) != total_window:
                # Edge: pad or truncate
                if len(cum_returns) < total_window:
                    pad = [cum_returns[-1]] * (total_window - len(cum_returns))
                    cum_returns = np.concatenate([cum_returns, pad])
                else:
                    cum_returns = cum_returns[:total_window]

            all_paths.append(cum_returns.tolist())

            actual_event_date = spot_df.index[event_idx]
            ret_before = float(cum_returns[0])  # return at T=-days_before vs T=0
            ret_after = float(cum_returns[-1])   # return at T=+days_after vs T=0

            events.append({
                "event_date": event_dt.strftime("%Y-%m-%d"),
                "matched_date": actual_event_date.strftime("%Y-%m-%d"),
                "event_price": round(event_price, 4),
                "return_before_pct": round(-ret_before, 2),  # how much it moved into the event
                "return_after_pct": round(ret_after, 2),
                "path": cum_returns.tolist(),
            })

        if not events:
            return {"success": False, "msg": "No events could be analysed with available data."}

        # Cross-event statistics
        paths_array = np.array(all_paths)
        avg_path = np.mean(paths_array, axis=0).tolist()
        std_path = np.std(paths_array, axis=0).tolist()
        median_path = np.median(paths_array, axis=0).tolist()
        q25_path = np.percentile(paths_array, 25, axis=0).tolist()
        q75_path = np.percentile(paths_array, 75, axis=0).tolist()

        # Summary stats on the post-event return (value at T=+days_after)
        post_returns = [e["return_after_pct"] for e in events]
        pre_returns = [e["return_before_pct"] for e in events]

        summary = {
            "events_analysed": len(events),
            "symbol": symbol,
            "window": f"T-{days_before} to T+{days_after}",
            "avg_return_after_pct": round(np.mean(post_returns), 2),
            "median_return_after_pct": round(np.median(post_returns), 2),
            "best_return_after_pct": round(max(post_returns), 2),
            "worst_return_after_pct": round(min(post_returns), 2),
            "hit_rate_pct": round(sum(1 for r in post_returns if r > 0) / len(post_returns) * 100, 1),
            "avg_return_before_pct": round(np.mean(pre_returns), 2),
        }

        return {
            "success": True,
            "warnings": warnings,
            "events": events,
            "avg_path": avg_path,
            "std_path": std_path,
            "median_path": median_path,
            "q25_path": q25_path,
            "q75_path": q75_path,
            "t_axis": t_axis,
            "summary": summary,
        }
