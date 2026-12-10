# -*- coding: utf-8 -*-
"""
RiskV Analytics Engine
Pre-trade analytics for cross-asset relative value analysis.
Provides curve spread, carry, and z-score calculations.

Reuses:
- ir_curves.py: Curve building, forward rates, IR differentials
- fwdscanner.py: Carry analysis, forward points
"""

from pathlib import Path
import sys

_PROJECT_ROOT = str(Path(__file__).resolve().parents[2])
if _PROJECT_ROOT not in sys.path:
    sys.path.append(_PROJECT_ROOT)

import pandas as pd
import numpy as np
from datetime import datetime, date, timedelta
from typing import Dict, List, Optional, Tuple
import logging
logger = logging.getLogger(__name__)

try:
    from src.pricing.ir_curves import Currency, CurveSet, build_all_curves, get_interest_rate_differential
    HAS_IR = True
except ImportError:
    HAS_IR = False
    logger.warning("[rv_analyzer] Warning: ir_curves.py not available")

try:
    from src.strategies.fwdscanner import ForwardScanner, LOCAL_RATE_NAMES
    HAS_FWDS = True
except ImportError:
    HAS_FWDS = False
    logger.warning("[rv_analyzer] Warning: fwdscanner.py not available")

try:
    import duckdb
    from src.core.config import RISKV_DUCKDB_PATH
    DUCKDB_PATH = str(RISKV_DUCKDB_PATH)
    HAS_DUCKDB = True
except ImportError:
    HAS_DUCKDB = False
    logger.warning("[rv_analyzer] Warning: DuckDB not available")

try:
    from sklearn.decomposition import PCA
    import statsmodels.api as sm
    from statsmodels.tsa.stattools import coint
    HAS_ADVANCED_STATS = True
except ImportError:
    HAS_ADVANCED_STATS = False
    logger.warning("[rv_analyzer] Warning: sklearn or statsmodels not available. PCA and Cointegration disabled.")


class RVAnalyzer:
    """
    Relative Value Analytics Engine for RiskV tab.
    Provides curve spread, carry, and z-score calculations.
    """
    
    def __init__(self):
        self.duckdb = None
        if HAS_DUCKDB:
            try:
                self.duckdb = duckdb.connect(DUCKDB_PATH)
            except Exception as e:
                logger.error(f"[rv_analyzer] Could not connect to DuckDB: {e}")
    
    def get_duckdb(self):
        if hasattr(self, '_duckdb_con') and self._duckdb_con is not None:
            return self._duckdb_con
        if not hasattr(self, 'duckdb') or (self.duckdb is None and HAS_DUCKDB):
            self.duckdb = duckdb.connect(DUCKDB_PATH)
        return getattr(self, 'duckdb', None)
    
    def compute_curve_spreads(self, ccy: str = "USD", data_date: date = None) -> pd.DataFrame:
        """
        Compute curve spreads: 2s10s, 5s30s, butterfly (2s5s10s).
        Returns DataFrame with spread values and z-scores.
        """
        if not HAS_IR:
            return pd.DataFrame()
        
        try:
            cs = build_all_curves(ccy_list=[ccy], val_date=data_date or date.today())
            curve = cs.curves.get(ccy)
            
            if curve is None:
                return pd.DataFrame()
            
            tenors = ["2Y", "5Y", "10Y", "30Y"]
            results = []
            
            for tenor in tenors:
                try:
                    zero_rate = curve.get_zero_rate_tenor(tenor)
                    forward_rate = curve.get_forward_rate_tenor(tenor, _tenor2="10Y")  # 10Y forward
                    
                    results.append({
                        'tenor': tenor,
                        'zero_rate': zero_rate,
                        'forward_rate': forward_rate
                    })
                except Exception as e:
                    logger.error(f"[rv_analyzer] Error getting {tenor} for {ccy}: {e}")
            
            df = pd.DataFrame(results).set_index('tenor')
            
            if len(df) >= 4:
                df['spread_2s10s'] = df.loc['10Y', 'zero_rate'] - df.loc['2Y', 'zero_rate']
                df['spread_5s30s'] = df.loc['30Y', 'zero_rate'] - df.loc['5Y', 'zero_rate']
                
                butterfly_2s5s10s = (df.loc['2Y', 'zero_rate'] + df.loc['30Y', 'zero_rate']) / 2 - df.loc['10Y', 'zero_rate']
                df['butterfly'] = butterfly_2s5s10s
                
                ir_diff = get_interest_rate_differential(cs, ccy, "HKD", "10Y") if ccy == "USD" else None
                df['ir_diff_usd_hkd'] = ir_diff
            
            return df
            
        except Exception as e:
            logger.error(f"[rv_analyzer] compute_curve_spreads error: {e}")
            return pd.DataFrame()
    
    def compute_carry_to_risk(self, pair: str = "USDCNH") -> pd.DataFrame:
        """
        Compute carry-to-risk ratio and z-scores.
        Uses 252-day rolling mean/std for z-score calculation.
        """
        con = self.get_duckdb()
        if con is None:
            return pd.DataFrame()
        
        try:
            query = f"""
                WITH stats AS (
                    SELECT 
                        pair,
                        analysis_date,
                        carry_bps,
                        AVG(carry_bps) OVER (PARTITION BY pair ORDER BY analysis_date 
                            ROWS BETWEEN 252 PRECEDING AND CURRENT ROW) as ma,
                        STDDEV(carry_bps) OVER (PARTITION BY pair ORDER BY analysis_date 
                            ROWS BETWEEN 252 PRECEDING AND CURRENT ROW) as sd
                    FROM fx_carry_analysis
                    WHERE pair = '{pair}'
                )
                SELECT 
                    pair,
                    analysis_date,
                    carry_bps,
                    ma,
                    sd,
                    CASE WHEN sd > 0 THEN (carry_bps - ma) / sd ELSE 0 END as zscore
                FROM stats
                ORDER BY analysis_date DESC
                LIMIT 100
            """
            
            df = con.sql(query).df()
            return df
            
        except Exception as e:
            logger.error(f"[rv_analyzer] compute_carry_to_risk error: {e}")
            return pd.DataFrame()
    
    def compute_zscore_table(self, metric: str = "carry_bps", lookback: int = 252) -> pd.DataFrame:
        """
        Compute z-scores for any metric in fx_carry_analysis.
        Returns table with current value, historical mean, std, and z-score.
        """
        con = self.get_duckdb()
        if con is None:
            return pd.DataFrame()
        
        try:
            query = f"""
                WITH stats AS (
                    SELECT 
                        pair,
                        {metric} as value,
                        AVG({metric}) OVER (PARTITION BY pair ORDER BY analysis_date 
                            ROWS BETWEEN {lookback} PRECEDING AND CURRENT ROW) as ma,
                        STDDEV({metric}) OVER (PARTITION BY pair ORDER BY analysis_date 
                            ROWS BETWEEN {lookback} PRECEDING AND CURRENT ROW) as sd
                    FROM fx_carry_analysis
                )
                SELECT 
                    pair,
                    value,
                    ma,
                    sd,
                    CASE WHEN sd > 0 THEN (value - ma) / sd ELSE 0 END as zscore,
                    CASE WHEN value > ma + 2 * sd THEN 'HIGH' 
                         WHEN value < ma - 2 * sd THEN 'LOW'
                         ELSE 'NORMAL' END as alert
                FROM stats
                WHERE ma IS NOT NULL AND sd IS NOT NULL AND sd > 0
                ORDER BY zscore DESC
            """
            
            df = con.sql(query).df()
            return df
            
        except Exception as e:
            logger.error(f"[rv_analyzer] compute_zscore_table error: {e}")
            return pd.DataFrame()
    
    def get_rv_heatmap_data(self) -> pd.DataFrame:
        """
        Get all curve spreads and carry z-scores for heatmap visualization.
        Returns DataFrame suitable for Plotly heatmap.
        """
        con = self.get_duckdb()
        if con is None:
            return pd.DataFrame()
        
        try:
            query = """
                WITH latest_carry AS (
                    SELECT pair, carry_bps, carry_zscore, fwd_zscore, basis_zscore,
                           ROW_NUMBER() OVER (PARTITION BY pair ORDER BY analysis_date DESC) as rn
                    FROM fx_carry_analysis
                ),
                latest_curves AS (
                    SELECT ccy, tenor, zero_rate,
                           ROW_NUMBER() OVER (PARTITION BY ccy ORDER BY curve_date DESC) as rn
                    FROM ir_curves
                )
                SELECT 
                    lc.pair,
                    lc.carry_bps,
                    lc.carry_zscore,
                    lc.fwd_zscore,
                    lc.basis_zscore
                FROM latest_carry lc
                WHERE lc.rn = 1
                ORDER BY lc.carry_zscore DESC
            """
            
            df = con.sql(query).df()
            return df
            
        except Exception as e:
            logger.error(f"[rv_analyzer] get_rv_heatmap_data error: {e}")
            return pd.DataFrame()
    
    def compute_spread_zscore(self, spread_name: str, ccy: str = "USD", lookback: int = 252) -> Dict:
        """
        Compute z-score for a named spread (e.g., '2s10s', '5s30s').
        Uses historical data to calculate mean and std.
        """
        con = self.get_duckdb()
        if con is None:
            return {}
        
        try:
            spread_cols = {
                '2s10s': 'spread_2s10s',
                '5s30s': 'spread_5s30s',
                'butterfly': 'butterfly'
            }
            
            col = spread_cols.get(spread_name)
            if not col:
                return {}
            
            query = f"""
                WITH spreads AS (
                    SELECT 
                        curve_date,
                        zero_rate as rate_2y,
                        lead(zero_rate) OVER (ORDER BY curve_date) as rate_10y
                    FROM ir_curves 
                    WHERE ccy = '{ccy}' AND tenor IN ('2Y', '10Y')
                    PIVOT (MAX(zero_rate) FOR tenor IN ('2Y', '10Y'))
                ),
                computed_spreads AS (
                    SELECT 
                        curve_date,
                        rate_10y - rate_2y as spread_value
                    FROM spreads
                    WHERE rate_2y IS NOT NULL AND rate_10y IS NOT NULL
                ),
                stats AS (
                    SELECT 
                        AVG(spread_value) as mean,
                        STDDEV(spread_value) as std,
                        (SELECT spread_value FROM computed_spreads ORDER BY curve_date DESC LIMIT 1) as current
                    FROM computed_spreads
                    WHERE curve_date >= CURRENT_DATE - INTERVAL '{lookback}' DAY
                )
                SELECT 
                    mean,
                    std,
                    current,
                    CASE WHEN std > 0 THEN (current - mean) / std ELSE 0 END as zscore
                FROM stats
            """
            
            result = con.sql(query).fetchone()
            if result:
                return {
                    'spread_name': spread_name,
                    'mean': result[0],
                    'std': result[1],
                    'current': result[2],
                    'zscore': result[3]
                }
            return {}
            
        except Exception as e:
            logger.error(f"[rv_analyzer] compute_spread_zscore error: {e}")
            return {}
    
    def get_forward_parity_deviation(self, pair: str = "USDCNH") -> Dict:
        """
        Calculate forward parity deviation for a currency pair.
        Deviation = (Forward Rate - Spot * (1 + domestic_rate * days/360)) / Spot * 10000
        """
        con = self.get_duckdb()
        if con is None:
            return {}
        
        try:
            query = f"""
                WITH latest AS (
                    SELECT spot_rate, forward_points, forward_rate, 
                           ROW_NUMBER() OVER (ORDER BY val_date DESC) as rn
                    FROM fx_forwards
                    WHERE pair = '{pair}' AND tenor = '3M'
                )
                SELECT 
                    spot_rate,
                    forward_points,
                    forward_rate,
                    forward_rate / spot_rate - 1 as deviation_pct,
                    (forward_rate / spot_rate - 1) * 10000 as deviation_bps
                FROM latest
                WHERE rn = 1
            """
            
            result = con.sql(query).fetchone()
            if result:
                return {
                    'pair': pair,
                    'spot': result[0],
                    'forward_points': result[1],
                    'forward_rate': result[2],
                    'deviation_pct': result[3],
                    'deviation_bps': result[4]
                }
            return {}
            
        except Exception as e:
            logger.error(f"[rv_analyzer] get_forward_parity_deviation error: {e}")
            return {}
    
    def get_carry_matrix(self) -> pd.DataFrame:
        """
        Get carry matrix across all pairs and tenors.
        Returns DataFrame with carry in bps and carry-to-risk ratio.
        """
        con = self.get_duckdb()
        if con is None:
            return pd.DataFrame()
        
        try:
            columns_df = con.sql("DESCRIBE fx_carry_analysis").df()
            has_tenor = 'tenor' in columns_df['column_name'].values
            
            if has_tenor:
                query = """
                    WITH latest_carry AS (
                        SELECT 
                            pair,
                            tenor,
                            carry_bps,
                            carry_zscore,
                            analysis_date,
                            ROW_NUMBER() OVER (PARTITION BY pair, tenor ORDER BY analysis_date DESC) as rn
                        FROM fx_carry_analysis
                    )
                    SELECT 
                        pair,
                        tenor,
                        carry_bps,
                        carry_zscore,
                        CASE WHEN carry_zscore > 2 THEN 'OVERvalued'
                             WHEN carry_zscore < -2 THEN 'UNDERvalued'
                             ELSE 'FAIR' END as valuation
                    FROM latest_carry
                    WHERE rn = 1
                    ORDER BY carry_zscore
                """
            else:
                query = """
                    WITH latest_carry AS (
                        SELECT 
                            pair,
                            carry_bps,
                            carry_zscore,
                            analysis_date,
                            ROW_NUMBER() OVER (PARTITION BY pair ORDER BY analysis_date DESC) as rn
                        FROM fx_carry_analysis
                    )
                    SELECT 
                        pair,
                        carry_bps,
                        carry_zscore,
                        CASE WHEN carry_zscore > 2 THEN 'OVERvalued'
                             WHEN carry_zscore < -2 THEN 'UNDERvalued'
                             ELSE 'FAIR' END as valuation
                    FROM latest_carry
                    WHERE rn = 1
                    ORDER BY carry_zscore
                """
            
            df = con.sql(query).df()
            return df
            
        except Exception as e:
            logger.error(f"[rv_analyzer] get_carry_matrix error: {e}")
            return pd.DataFrame()
    
    def get_risk_metrics_summary(self, portfolio_id: str = 'default') -> Dict:
        """
        Get summary of risk metrics (VaR, CVaR, Sharpe).
        """
        con = self.get_duckdb()
        if con is None:
            return {}
        
        try:
            query = """
                WITH latest AS (
                    SELECT
                        var_95, var_99, cvar_95, cvar_99,
                        max_drawdown, sharpe_ratio, sortino_ratio,
                        ROW_NUMBER() OVER (ORDER BY metric_date DESC) as rn
                    FROM risk_metrics
                    WHERE portfolio_id = ?
                )
                SELECT
                    var_95, var_99, cvar_95, cvar_99,
                    max_drawdown, sharpe_ratio, sortino_ratio
                FROM latest
                WHERE rn = 1
            """

            result = con.sql(query, params=[portfolio_id]).fetchone()
            if result:
                return {
                    'var_95': result[0],
                    'var_99': result[1],
                    'cvar_95': result[2],
                    'cvar_99': result[3],
                    'max_drawdown': result[4],
                    'sharpe_ratio': result[5],
                    'sortino_ratio': result[6]
                }
            return {}
            
        except Exception as e:
            logger.error(f"[rv_analyzer] get_risk_metrics_summary error: {e}")
            return {}
            
    def compute_yield_curve_pca(self, ccy: str = "USD", lookback: int = 252) -> Dict:
        """
        Perform Principal Component Analysis (PCA) on the yield curve.
        Extracts Level, Slope, and Curvature components.
        """
        if not HAS_DUCKDB or not HAS_ADVANCED_STATS:
            return {"error": "Missing DuckDB or statsmodels/sklearn"}
            
        con = self.get_duckdb()
        try:
            # Fetch historical curve data
            query = f"""
                SELECT curve_date, tenor, zero_rate 
                FROM ir_curves 
                WHERE ccy = '{ccy}' AND tenor IN ('1Y', '2Y', '5Y', '10Y', '30Y')
                  AND curve_date >= CURRENT_DATE - INTERVAL '{lookback + 50}' DAY
            """
            df = con.sql(query).df()
            if df.empty:
                return {}
                
            # Pivot so dates are index, tenors are columns
            pivot = df.pivot(index='curve_date', columns='tenor', values='zero_rate').dropna()
            
            if len(pivot) < 30:
                return {"error": "Not enough data"}
                
            # Order columns correctly
            cols = ['1Y', '2Y', '5Y', '10Y', '30Y']
            # Ensure all columns exist before filtering
            cols = [c for c in cols if c in pivot.columns]
            if len(cols) < 3:
                return {"error": "Need at least 3 tenors for PCA"}
                
            pivot = pivot[cols]
            
            # Compute daily changes in bps
            diffs = pivot.diff().dropna() * 10000 
            
            # Run PCA
            n_comp = min(3, len(cols))
            pca = PCA(n_components=n_comp)
            pca.fit(diffs)
            
            components = pca.components_
            explained_var = pca.explained_variance_ratio_
            
            # PCs time series
            pcs_ts = pca.transform(diffs)
            
            col_names = ['PC1_Level', 'PC2_Slope', 'PC3_Curvature'][:n_comp]
            
            return {
                "ccy": ccy,
                "tenors": cols,
                "pc1_level_weights": components[0].tolist() if n_comp > 0 else [],
                "pc2_slope_weights": components[1].tolist() if n_comp > 1 else [],
                "pc3_curve_weights": components[2].tolist() if n_comp > 2 else [],
                "explained_variance": explained_var.tolist(),
                "pc_timeseries": pd.DataFrame(pcs_ts, index=diffs.index, columns=col_names)
            }
        except Exception as e:
            logger.error(f"[rv_analyzer] PCA error: {e}")
            return {}

    TABLE_WHITELIST = {
        "fx_carry_analysis", "macro_cycle_scores", "macro_monitor_history",
        "equity_market_history", "fx_forwards", "daily_prices", "rates_curves"
    }

    def compute_pair_cointegration(self, pair1: str, pair2: str, table: str = "fx_carry_analysis", col: str = "carry_bps") -> Dict:
        """
        Test cointegration between two assets/metrics and calculate mean-reversion half-life.
        """
        if table not in self.TABLE_WHITELIST or ";" in table or "--" in table or " " in table:
            return {"error": f"Table '{table}' is not in whitelist"}
            
        if not HAS_DUCKDB or not HAS_ADVANCED_STATS:
            return {"error": "Missing stats libraries"}
            
        con = self.get_duckdb()
        try:
            # Query the target table
            date_col = "analysis_date" if "carry" in table else "date"
            
            query = f"""
                SELECT {date_col} as dt, pair, {col} as val
                FROM {table}
                WHERE pair IN ('{pair1}', '{pair2}')
                ORDER BY dt
            """
            df = con.sql(query).df()
            if df.empty:
                return {"error": "No data found"}
                
            pivot = df.pivot(index='dt', columns='pair', values='val').dropna()
            if len(pivot) < 50:
                return {"error": "Insufficient overlapping data"}
                
            if pair1 not in pivot.columns or pair2 not in pivot.columns:
                return {"error": "Missing pair data"}
                
            y = pivot[pair1]
            x = pivot[pair2]
            
            # 1. Engle-Granger Cointegration Test
            score, pvalue, _ = coint(y, x)
            
            # 2. OLS Regression to find hedge ratio (beta)
            x_const = sm.add_constant(x)
            model = sm.OLS(y, x_const).fit()
            beta = model.params[pair2]
            alpha = model.params['const']
            
            # 3. Calculate Spread
            spread = y - (alpha + beta * x)
            spread_mean = spread.mean()
            spread_std = spread.std()
            zscore = (spread.iloc[-1] - spread_mean) / spread_std if spread_std > 0 else 0
            
            # 4. Calculate Half-Life (Ornstein-Uhlenbeck process)
            spread_lag = spread.shift(1).dropna()
            spread_diff = spread.diff().dropna()
            
            lag_const = sm.add_constant(spread_lag)
            ou_model = sm.OLS(spread_diff, lag_const).fit()
            
            # Prevent out-of-bounds error if params empty
            if len(ou_model.params) > 1:
                lambda_param = ou_model.params.iloc[1]
                half_life = -np.log(2) / lambda_param if lambda_param < 0 else np.inf
            else:
                half_life = np.inf
            
            return {
                "pair_y": pair1,
                "pair_x": pair2,
                "coint_pvalue": float(pvalue),
                "is_cointegrated": bool(pvalue < 0.05),
                "hedge_ratio": float(beta),
                "current_zscore": float(zscore),
                "half_life_days": float(half_life),
                "spread_timeseries": spread
            }
        except Exception as e:
            logger.error(f"[rv_analyzer] Cointegration error: {e}")
            return {"error": str(e)}
    
    def __del__(self):
        if hasattr(self, 'duckdb') and self.duckdb is not None:
            self.duckdb.close()


def get_rv_analyzer() -> RVAnalyzer:
    """Get singleton RVAnalyzer instance."""
    if not hasattr(get_rv_analyzer, '_instance'):
        get_rv_analyzer._instance = RVAnalyzer()
    return get_rv_analyzer._instance


if __name__ == "__main__":
    print("=== RiskV Analyzer Test ===")
    analyzer = RVAnalyzer()
    
    print("\n1. Curve Spreads (USD):")
    spreads = analyzer.compute_curve_spreads("USD")
    print(spreads)
    
    print("\n2. Carry Matrix:")
    carry_matrix = analyzer.get_carry_matrix()
    print(carry_matrix)
    
    print("\n3. Z-Score Table:")
    zscore_table = analyzer.compute_zscore_table()
    print(zscore_table)
    
    print("\n4. Risk Metrics Summary:")
    risk = analyzer.get_risk_metrics_summary()
    print(risk)
    
    print("\n=== Test Complete ===")