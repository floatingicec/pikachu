import pandas as pd
import numpy as np
import logging
from typing import Dict, Any, List, Tuple, Union, Optional

logger = logging.getLogger(__name__)

def _get_price_series(df: Union[pd.DataFrame, pd.Series]) -> pd.Series:
    """Safely extract the primary numeric price series from a DataFrame or Series."""
    if isinstance(df, pd.Series):
        return pd.to_numeric(df, errors='coerce').dropna()
    if df.empty:
        return pd.Series(dtype=float)
    if 'close_price' in df.columns:
        return pd.to_numeric(df['close_price'], errors='coerce').dropna()
    lower_map = {str(c).lower().strip(): c for c in df.columns}
    for candidate in ['close', 'px_last', 'price', 'last', 'adj close', 'adj_close', 'value']:
        if candidate in lower_map:
            return pd.to_numeric(df[lower_map[candidate]], errors='coerce').dropna()
    num_df = df.select_dtypes(include='number')
    if not num_df.empty:
        for c in num_df.columns:
            if str(c).lower() not in ['volume', 'vol', 'open_interest', 'open_int', 'index', 'level_0']:
                return pd.to_numeric(num_df[c], errors='coerce').dropna()
        return pd.to_numeric(num_df.iloc[:, 0], errors='coerce').dropna()
    return pd.to_numeric(df.iloc[:, 0], errors='coerce').dropna()

class DataAnalysisEngine:
    """MVC Engine for data analysis operations."""
    
    def generate_sample_data(self) -> pd.DataFrame:
        """Load institutional USD/JPY market history via UnifiedDAO (Zero-Mock compliant)."""
        try:
            from datetime import date
            from src.data import unified_dao
            from src.data.access import AccessPolicy
            res = unified_dao.market.history(
                symbols=('USDJPY Curncy',),
                start=date(2023, 1, 1),
                end=date.today(),
                fields=('close_price',),
                policy=AccessPolicy.BACKTEST,
            )
            df = getattr(res, 'data', None)
            if df is not None and not df.empty:
                s = pd.to_numeric(df.iloc[:, 0], errors='coerce').dropna()
                out = pd.DataFrame({'close_price': s}, index=s.index)
                out.index.name = 'datetime'
                return out
        except Exception as exc:
            logger.warning("generate_sample_data DAO lookup failed: %s", exc)
        return pd.DataFrame(columns=['close_price'])

    def run_risk_scoring(self, df: pd.DataFrame, periods: Optional[List[int]] = None, confidence: float = 0.95) -> pd.DataFrame:
        from src.data.analytics.risk_metrics import RiskMetrics
        if periods is None:
            periods = [5, 20]
        if isinstance(periods, (int, float)):
            periods = [int(periods)]
        
        series = _get_price_series(df)
        if series.empty or len(series) < 2:
            return pd.DataFrame(columns=["VAR", "CVAR"])
            
        results = {}
        for p in periods:
            p_val = max(1, int(p))
            rets = series.pct_change(p_val).dropna()
            if rets.empty:
                var = 0.0
                cvar = 0.0
            else:
                var = RiskMetrics.var_historical(rets, confidence)
                cvar = RiskMetrics.cvar_historical(rets, confidence)
            results[f"{p_val}D"] = {"VAR": float(var), "CVAR": float(cvar)}
            
        df_res = pd.DataFrame(results).T
        return df_res
        
    def run_historical_event_analysis(self, df: pd.DataFrame, event_dates: List[str], period: Any = [-3, -1, 0, 1, 3, 5, 10], mode: str = "A") -> pd.DataFrame:
        from src.data.analytics.event_impact import EventImpactAnalysis
        event_list = [str(d).strip() for d in event_dates if str(d).strip()]
        result = EventImpactAnalysis.hist(df, event_list, period=period, mode=mode)
        return result
        
    def run_momentum_analysis(self, df: pd.DataFrame, lb: int = 2500, zlb: int = 252, avg: str = 'S', **kwargs) -> pd.DataFrame:
        lb_val = kwargs.get('lookback', lb)
        zlb_val = kwargs.get('z_lookback', zlb)
        avg_val = kwargs.get('avg_type', avg)
        from src.data.analytics.momentum import MomentumAnalytics
        result_css, result_out = MomentumAnalytics.momentum(df, lb=lb_val, zlb=zlb_val, avg=avg_val)
        if result_out and len(result_out) == 1:
            return result_out[0]
        if not result_css.empty:
            return result_css
        if result_out:
            return result_out[0]
        return pd.DataFrame()
        
    def run_stress_test(self, df: pd.DataFrame, shocks: Optional[List[float]] = None) -> pd.DataFrame:
        if shocks is None:
            shocks = [-5.0, -10.0, -15.0, -20.0, -25.0]
        series = _get_price_series(df)
        if series.empty:
            return pd.DataFrame(columns=["shock_pct", "loss_amount", "stressed_price"])
            
        last_price = float(series.iloc[-1])
        results = []
        for shock in shocks:
            shock_f = float(shock)
            loss = last_price * (shock_f / 100.0)
            results.append({
                "shock_pct": shock_f,
                "loss_amount": float(loss),
                "stressed_price": float(last_price + loss)
            })
        return pd.DataFrame(results)

    def run_jpy_intervention_detector(self, df: pd.DataFrame, vol_z_thresh: float = 2.0, px_pct_thresh: float = -1.5, **kwargs) -> pd.DataFrame:
        """
        Identify suspected FX / JPY intervention events based on volume surges and rapid price swings.
        """
        vol_z_cutoff = float(kwargs.get('vol_z_threshold', kwargs.get('vol_z', vol_z_thresh)))
        px_pct_cutoff = float(kwargs.get('px_pct_threshold', kwargs.get('px_pct', px_pct_thresh)))
        if df is None or df.empty:
            return pd.DataFrame()
            
        df_work = df.copy()
        px_series = _get_price_series(df_work)
        if px_series.empty or len(px_series) < 5:
            return pd.DataFrame()
            
        # Extract or simulate volume
        vol_col = None
        for c in df_work.columns:
            if str(c).lower() in ['volume', 'vol', 'px_volume']:
                vol_col = c
                break
                
        # Extract real volume if present and non-degenerate; otherwise use OTC FX realized volatility shock proxy
        vol_col = None
        for c in df_work.columns:
            if str(c).lower() in ['volume', 'vol', 'px_volume']:
                vol_col = c
                break

        px_chg_pct = px_series.pct_change() * 100.0
        has_real_volume = False
        if vol_col is not None:
            raw_vol = pd.to_numeric(df_work[vol_col], errors='coerce').reindex(px_series.index)
            if raw_vol.dropna().std() and float(raw_vol.dropna().std()) > 0:
                vol_series = raw_vol.ffill().fillna(0.0)
                has_real_volume = True

        if has_real_volume:
            trail_mean = vol_series.shift(1).rolling(20, min_periods=3).mean()
            trail_std = vol_series.shift(1).rolling(20, min_periods=3).std().replace(0, np.nan)
            vol_z_score = ((vol_series - trail_mean) / trail_std).fillna(0.0)
            vol_display = vol_series.round(0)
        else:
            # Zero-Mock OTC FX fallback: use 1-day absolute return / realized vol surge Z-score (never static 1,000,000)
            abs_ret = px_chg_pct.abs()
            trail_mean = abs_ret.shift(1).rolling(20, min_periods=3).mean()
            trail_std = abs_ret.shift(1).rolling(20, min_periods=3).std().replace(0, np.nan)
            vol_z_score = ((abs_ret - trail_mean) / trail_std).fillna(0.0)
            vol_display = (abs_ret * np.sqrt(252.0)).round(2)

        # Detection criteria: sharp drop in USDJPY (strengthening JPY) with volume / volatility surge
        is_intervention = (vol_z_score >= vol_z_cutoff) & (px_chg_pct <= px_pct_cutoff)

        confidence_level = np.where(
            (vol_z_score >= vol_z_cutoff * 1.5) & (px_chg_pct <= px_pct_cutoff * 1.5),
            "High Probability (Intervention)",
            np.where(is_intervention, "Suspected Intervention", "Normal Market Flow")
        )

        res = pd.DataFrame({
            'Price': px_series.round(4),
            'Return (%)': px_chg_pct.round(2),
            'Volume': vol_display,
            'Volume_ZScore': vol_z_score.round(2),
            'Is_Intervention': is_intervention,
            'Confidence': confidence_level
        }, index=px_series.index)
        return res

    def run_bubble_detection(self, df: pd.DataFrame) -> pd.DataFrame:
        """Detect speculative asset bubbles using moving average distance and momentum expansion."""
        series = _get_price_series(df)
        if series.empty or len(series) < 20:
            return pd.DataFrame()
            
        ma_20 = series.rolling(20, min_periods=5).mean()
        ma_50 = series.rolling(50, min_periods=10).mean()
        ma_200 = series.rolling(200, min_periods=20).mean()
        mom_1m = series.pct_change(21) * 100.0
        mom_3m = series.pct_change(63) * 100.0
        vol_20 = series.pct_change().rolling(20).std() * np.sqrt(252) * 100.0
        
        dist_200 = ((series - ma_200) / ma_200) * 100.0
        
        bubble_score = (
            np.clip(dist_200 * 0.8, 0, 40) +
            np.clip(mom_3m * 0.5, 0, 30) +
            np.clip((vol_20 - 15) * 0.5, 0, 30)
        ).fillna(0.0)
        
        status = np.where(bubble_score >= 70, "Severe Bubble", np.where(bubble_score >= 40, "Potential Bubble", "Normal"))
        
        return pd.DataFrame({
            'Price': series.round(4),
            'MA200 Dist (%)': dist_200.round(2),
            '3M Momentum (%)': mom_3m.round(2),
            'Annualized Vol (%)': vol_20.round(2),
            'Bubble Score': bubble_score.round(1),
            'Bubble Status': status
        }, index=series.index)

