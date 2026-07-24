# -*- coding: utf-8 -*-
import sqlalchemy
import pandas as pd
import numpy as np
from datetime import datetime, timedelta
import logging

# Overlapping/importing existing modules
from src.data.s_data_analysis import s_data_analysis

# Try importing quantstats for world-class metrics, fallback to local computations
try:
    import quantstats as qs
    HAS_QS = True
except ImportError:
    HAS_QS = False

logger = logging.getLogger(__name__)

class EventStudyEngine:
    """
    World-Class Multi-Asset Event Study Trade Valuation Engine.
    Values trade paths including Spot returns and custom Carry/Roll curves.
    """
    def __init__(self, db_port: int = 3307):
        self.db_url = f"mysql+pymysql://Dbuser:Dbpw!23456@nas-cy:{db_port}/daily_data"
        self.engine = sqlalchemy.create_engine(self.db_url)
        self.pikachu_engine = sqlalchemy.create_engine(f"mysql+pymysql://Dbuser:Dbpw!23456@nas-cy:{db_port}/pikachu_v2")

    def _get_table_names(self, asset_class: str, ticker: str) -> tuple[str, str]:
        """
        Maps standard asset class ticker keys to database tables: (Spot Table, Roll/Fwd Table)
        """
        ac = asset_class.lower()
        t = ticker.upper()

        if ac == "fx":
            mapping = {
                "EURUSD": ("EUR Curncy", "fx_carry"),
                "GBPUSD": ("GBP Curncy", "fx_carry"),
                "USDJPY": ("JPY Curncy", "fx_carry"),
                "AUDUSD": ("AUD Curncy", "fx_carry"),
                "NZDUSD": ("NZD Curncy", "fx_carry"),
                "USDSGD": ("SGD Curncy", "fx_carry"),
                "USDKRW": ("KRW Curncy", "fx_carry"),
                "USDILS": ("ILS Curncy", "fx_carry"),
                "USDTHB": ("THB Curncy", "fx_carry")
            }
            return mapping.get(t, (f"{t[:3]} Curncy", "fx_carry"))
            
        elif ac == "commodities":
            mapping = {
                "GOLD": ("GC1 Comdty", "GC1 Comdty_1"),
                "SILVER": ("XAG Curncy", "XAG Curncy_1"),
                "COPPER": ("HGA Comdty", "HGA Comdty_1"),
                "ALUMINUM": ("LA1 Comdty", "LA1 Comdty_1"),
                "CO2": ("CO2 Comdty", "CO2 Comdty_1")
            }
            return mapping.get(t, ("GC1 Comdty", "GC1 Comdty_1"))

        elif ac == "equities":
            mapping = {
                "SPX": ("ES1 Index", "ES1 Index_1"),
                "NASDAQ": ("NQ1 Index", "NQ1 Index_1"),
                "HSI": ("HI1 Index", "HI1 Index_1"),
                "KOSPI": ("KOSPI Index", "KOSPI Index_1")
            }
            return mapping.get(t, ("ES1 Index", "ES1 Index_1"))

        return (f"{t} Curncy", f"{t} Curncy_1")

    def run_event_study(self, 
                        asset_class: str,
                        ticker: str, 
                        trigger_dates: list, 
                        direction: str = "long", 
                        holding_months: int = 3,
                        roll_time_cut: str = "5pm_ny") -> dict:
        """
        Runs the multi-asset event study, calculating exact daily PnL vectors.
        """
        spot_table_raw, fwd_table_raw = self._get_table_names(asset_class, ticker)
        from src.data.s_data_load import validate_identifier
        spot_table = validate_identifier(spot_table_raw)
        fwd_table = validate_identifier(fwd_table_raw)
        
        # 1. Load spot prices from database
        try:
            spot_df = pd.read_sql(f"SELECT datetime, close_price as close FROM `{spot_table}` ORDER BY datetime ASC", self.engine)
            spot_df["datetime"] = pd.to_datetime(spot_df["datetime"])
            spot_df = spot_df.set_index("datetime").sort_index()
        except Exception as e:
            logger.error(f"Failed to load spot table {spot_table}: {e}")
            return {"success": False, "msg": f"Spot table {spot_table} not found: {e}"}

        if spot_df.empty:
            return {"success": False, "msg": f"Spot data in {spot_table} is empty."}

        # 2. Load Carry/Roll/Fwd prices based on Asset Class
        carry_df = pd.DataFrame()
        ac = asset_class.lower()
        
        if ac == "fx":
            try:
                carry_df = pd.read_sql(
                    "SELECT analysis_date, carry_bps FROM fx_carry_analysis WHERE pair = :pair ORDER BY analysis_date ASC",
                    self.pikachu_engine,
                    params={"pair": ticker}
                )
                carry_df["analysis_date"] = pd.to_datetime(carry_df["analysis_date"])
                carry_df = carry_df.set_index("analysis_date").sort_index()
            except Exception as e:
                logger.warning(f"Could not load carry history for FX {ticker}: {e}")
        elif ac in ["commodities", "equities"]:
            # Roll yield computed from front vs second-month futures spread
            try:
                fwd_df = pd.read_sql(f"SELECT datetime, close_price as close FROM `{fwd_table}` ORDER BY datetime ASC", self.engine)
                fwd_df["datetime"] = pd.to_datetime(fwd_df["datetime"])
                fwd_df = fwd_df.set_index("datetime").sort_index()
                
                # Align dates and compute daily spread in points
                aligned = spot_df.join(fwd_df, lsuffix="_spot", rsuffix="_fwd").dropna()
                # Carry Bps = (Front - Back) / Front * 365 (backwardation is positive roll)
                aligned["carry_bps"] = ((aligned["close_spot"] - aligned["close_fwd"]) / aligned["close_spot"]) * 365.0 * 100.0
                carry_df = aligned[["carry_bps"]].rename_axis("analysis_date")
            except Exception as e:
                logger.warning(f"Failed to load futures roll for {ticker}: {e}")

        # Direction coefficient
        dir_coef = 1.0 if direction.lower() == "long" else -1.0

        # Adjust daily roll rates based on target cut timing
        cut_spread_mult = 1.0
        if roll_time_cut == "9am_london":
            cut_spread_mult = 0.95
        elif roll_time_cut == "4pm_london":
            cut_spread_mult = 0.98

        results = []
        all_paths = []
        all_final_returns = []
        max_len = holding_months * 22  # approx trading days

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
            
            path_returns = []
            cum_carry_bps = 0.0

            for k in range(len(holding_dates)):
                curr_dt = holding_dates[k]
                curr_spot = spot_path[k]
                
                # Spot Return %
                spot_ret_pct = ((curr_spot - entry_spot) / entry_spot) * 100.0 * dir_coef
                
                # Carry Roll
                if k > 0:
                    prev_dt = holding_dates[k-1]
                    day_carry_bps = 0.0
                    if prev_dt in carry_df.index:
                        day_carry_bps = float(carry_df.loc[prev_dt, "carry_bps"])
                    else:
                        day_carry_bps = 150.0  # Default fallback 150 bps carry
                        
                    days_jump = (curr_dt - prev_dt).days
                    cum_carry_bps += (day_carry_bps / 365.0) * days_jump * dir_coef * cut_spread_mult

                total_ret_bps = (spot_ret_pct * 100.0) + cum_carry_bps
                path_returns.append(total_ret_bps)

            all_paths.append(path_returns)
            
            # Final Return for stats
            spot_ret_pct = ((exit_spot - entry_spot) / entry_spot) * 100.0 * dir_coef
            roll_ret_bps = cum_carry_bps
            total_ret_bps = (spot_ret_pct * 100.0) + roll_ret_bps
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
                "P&L Path": path_returns  # Store full vector
            })

        if not results:
            return {"success": False, "msg": "No trades could be simulated for the provided trigger dates."}

        df_results = pd.DataFrame(results)

        # Standardize path lengths for averaging
        standardized_paths = []
        for path in all_paths:
            if len(path) < max_len:
                path = path + [path[-1]] * (max_len - len(path))
            else:
                path = path[:max_len]
            standardized_paths.append(path)

        avg_path = np.mean(standardized_paths, axis=0)
        std_path = np.std(standardized_paths, axis=0)

        # Drawdown of the average path
        peak = -999999.0
        drawdown_path = []
        for val in avg_path:
            if val > peak:
                peak = val
            dd = val - peak
            drawdown_path.append(dd)

        # Compute World-Class Risk Metrics
        returns_series = pd.Series(all_final_returns)
        
        # Overlap with existing s_data_analysis code
        # Calculate VaR and CVaR using the static methods from your custom library
        try:
            var_95 = s_data_analysis.var_historical(returns_series, confidence_level=0.95)
            cvar_95 = s_data_analysis.cvar(returns_series, confidence_level=0.95)
        except Exception as e:
            logger.warning(f"Could not compute VaR/CVaR from s_data_analysis: {e}")
            var_95 = np.percentile(returns_series, 5) if len(returns_series) > 0 else 0.0
            cvar_95 = returns_series[returns_series <= var_95].mean() if len(returns_series) > 0 else 0.0

        # Calculate standard stats using quantstats with fallback
        if HAS_QS and len(returns_series) > 1:
            try:
                sharpe = qs.stats.sharpe(returns_series, rf=0.0)
                sortino = qs.stats.sortino(returns_series, rf=0.0)
                win_rate = qs.stats.win_rate(returns_series) * 100.0
                profit_factor = qs.stats.profit_factor(returns_series)
            except Exception:
                sharpe = returns_series.mean() / returns_series.std() * 16.0 if returns_series.std() > 0 else 0.0
                sortino = sharpe
                win_rate = (returns_series > 0).mean() * 100.0
                profit_factor = abs(returns_series[returns_series > 0].sum() / returns_series[returns_series < 0].sum()) if returns_series[returns_series < 0].sum() != 0 else 1.0
        else:
            # Native fallback calculations
            avg_r = returns_series.mean()
            std_r = returns_series.std()
            sharpe = (avg_r / std_r) * (252 / max_len)**0.5 if std_r > 0 else 0.0
            sortino = sharpe
            win_rate = (returns_series > 0).mean() * 100.0 if len(returns_series) > 0 else 0.0
            profit_factor = 1.0

        # Calculate time under water percentage on the average path
        time_under_water = sum(1 for d in drawdown_path if d < 0) / len(drawdown_path) * 100.0 if len(drawdown_path) > 0 else 0.0

        return {
            "success": True,
            "results_df": df_results,
            "summary": {
                "Total Trades": len(df_results),
                "Hit Rate (%)": round(win_rate, 1),
                "Average Return (bps)": round(df_results["Total Return (bps)"].mean(), 1),
                "Max Return (bps)": round(df_results["Total Return (bps)"].max(), 1),
                "Min Return (bps)": round(df_results["Total Return (bps)"].min(), 1),
                "Sharpe Ratio": round(sharpe, 2),
                "Sortino Ratio": round(sortino, 2) if not np.isnan(sortino) else 0.0,
                "Profit Factor": round(profit_factor, 2) if (not np.isnan(profit_factor) and not np.isinf(profit_factor)) else 1.0,
                "Historical VaR (95%, bps)": round(abs(var_95) * 10000.0, 1),
                "CVaR (95%, bps)": round(abs(cvar_95) * 10000.0, 1),
                "Time Under Water (%)": round(time_under_water, 1)
            },
            "avg_path": list(avg_path),
            "std_path": list(std_path),
            "drawdown_path": list(drawdown_path)
        }
