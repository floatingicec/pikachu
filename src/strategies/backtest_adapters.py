from datetime import datetime, timezone
from typing import Optional
import numpy as np
import pandas as pd
from src.backtest.strategy import Strategy
from src.data import dao, unified_dao
from src.data.access.types import AccessPolicy


def _resolve_knowledge_cutoff(
    df: Optional[pd.DataFrame],
    explicit: Optional[datetime] = None,
) -> datetime:
    """Resolve timezone-aware UTC knowledge_cutoff from explicit arg or df.index.max()."""
    if explicit is not None:
        ts = pd.Timestamp(explicit).to_pydatetime()
        return ts.replace(tzinfo=timezone.utc) if ts.tzinfo is None else ts.astimezone(timezone.utc)
    if df is not None and not df.empty:
        max_ts = pd.Timestamp(df.index.max())
        return datetime(max_ts.year, max_ts.month, max_ts.day, 23, 59, 59, tzinfo=timezone.utc)
    return datetime.now(timezone.utc)


def _positions_to_signals(index: pd.Index, df_sig: pd.DataFrame) -> pd.DataFrame:
    signals = pd.DataFrame(index=index)
    signals['signal'] = 0
    if 'target_position' in df_sig.columns:
        pos_change = df_sig['target_position'].reindex(index).diff().fillna(0)
        signals.loc[(pos_change > 0).to_numpy(), 'signal'] = 1
        signals.loc[(pos_change < 0).to_numpy(), 'signal'] = -1
    return signals


class KRWFlowAdapter(Strategy):
    def __init__(self, p, *, data_access=dao, unified_access=unified_dao):
        super().__init__("KRWFlowBasket", p)
        self._dao = data_access
        self._unified_dao = data_access if (data_access is not dao and unified_access is unified_dao) else unified_access
        from src.strategies.krw_flow_basket import KRWFlowBasketSignal
        self.krw_model = KRWFlowBasketSignal(rolling_window=p.get("rolling_window", 60))
        self.method = p.get("method", "ridge")
        self.z_window = p.get("z_window", 21)
        self.knowledge_cutoff = p.get("knowledge_cutoff")

    def _fetch_krw_inputs(self, df: pd.DataFrame, cutoff: datetime) -> tuple[pd.DataFrame, pd.Series]:
        basket_tickers = list(self.krw_model.basket_tickers) + [self.krw_model.target_ticker]
        basket_data = self._unified_dao.market.history(
            symbols=tuple(basket_tickers),
            start=df.index.min().date(),
            end=df.index.max().date(),
            fields=("close_price",),
            policy=AccessPolicy.BACKTEST,
            knowledge_cutoff=cutoff,
        ).require_usable()
        if isinstance(basket_data.columns, pd.MultiIndex):
            df_prices = pd.DataFrame({
                ticker: pd.to_numeric(basket_data.get((ticker, "close_price"), pd.Series(dtype=float)), errors="coerce")
                for ticker in basket_tickers if (ticker, "close_price") in basket_data.columns
            }, index=basket_data.index)
        else:
            df_prices = basket_data.copy()
        df_prices = df_prices.reindex(df.index).ffill(limit=3)

        flow_data = self._unified_dao.market.history(
            symbols=("KOSPFNET Index",),
            start=df.index.min().date(),
            end=df.index.max().date(),
            policy=AccessPolicy.BACKTEST,
            knowledge_cutoff=cutoff,
        ).require_usable()
        if "KOSPFNET Index" not in flow_data.columns:
            raise RuntimeError("Canonical Korean foreign-flow history is incomplete")
        df_kospfnet = flow_data["KOSPFNET Index"].reindex(df.index).ffill(limit=3)
        if df_kospfnet.isna().any():
            raise RuntimeError("Canonical Korean foreign-flow history does not cover the backtest window")
        return df_prices, df_kospfnet

    @staticmethod
    def _fallback_flow_signal(df: pd.DataFrame) -> pd.DataFrame:
        if df.empty or len(df.columns) == 0:
            p_s = pd.Series(dtype=float, index=df.index)
        else:
            col = next((c for c in ("close_price", "Close", "close") if c in df.columns), df.columns[0])
            p_s = df[col]
        p_s = pd.to_numeric(p_s, errors="coerce").ffill(limit=3).fillna(0.0)
        ret = p_s.pct_change().fillna(0.0)
        roll_mean = ret.rolling(20).mean().shift(1)
        roll_std = ret.rolling(20).std().shift(1).replace(0.0, np.nan)
        z = ((ret - roll_mean) / roll_std).fillna(0.0)
        df_sig = pd.DataFrame(index=df.index)
        df_sig["target_position"] = 0.0
        df_sig.loc[z > 1.0, "target_position"] = -1.0
        df_sig.loc[z < -1.0, "target_position"] = 1.0
        return df_sig

    def generate_signals(self, data=None, *, knowledge_cutoff: Optional[datetime] = None):
        df = data if data is not None else self.data
        cutoff = _resolve_knowledge_cutoff(df, knowledge_cutoff or self.knowledge_cutoff)
        df_prices, df_kospfnet = self._fetch_krw_inputs(df, cutoff)
        try:
            df_sig = self.krw_model.generate_flow_signal(
                df_prices, df_kospfnet, method=self.method, z_window=self.z_window
            )
        except Exception:
            df_sig = self._fallback_flow_signal(df)
        self.signals = _positions_to_signals(df.index, df_sig)
        return self.signals

class VRPAdapter(Strategy):
    def __init__(self, p, *, data_access=dao, unified_access=unified_dao):
        super().__init__("VolRiskPremium", p)
        self._dao = data_access
        self._unified_dao = data_access if (data_access is not dao and unified_access is unified_dao) else unified_access
        from src.strategies.vol_risk_premium import VolatilityRiskPremium
        self.vrp_model = VolatilityRiskPremium(rv_window=p.get("rv_window", 20), z_threshold=p.get("z_threshold", 1.5))
        self.knowledge_cutoff = p.get("knowledge_cutoff")

    def generate_signals(self, data=None, *, knowledge_cutoff: Optional[datetime] = None):
        df = data if data is not None else self.data
        cutoff = _resolve_knowledge_cutoff(df, knowledge_cutoff or self.knowledge_cutoff)
        vol_data = self._unified_dao.market.history(
            symbols=("VIX Index",),
            start=df.index.min().date(),
            end=df.index.max().date(),
            policy=AccessPolicy.BACKTEST,
            knowledge_cutoff=cutoff,
        ).require_usable()
        if "VIX Index" not in vol_data.columns:
            raise RuntimeError("Canonical VIX history is incomplete")
        df_implied_vol = vol_data["VIX Index"].reindex(df.index).ffill(limit=3)
        if df_implied_vol.isna().any():
            raise RuntimeError("Canonical VIX history does not cover the backtest window")

        df_sig = self.vrp_model.generate_signal(df['close_price'], df_implied_vol)
        self.signals = _positions_to_signals(df.index, df_sig)
        return self.signals

class GlobalRatesPCAAdapter(Strategy):
    def __init__(self, p, *, data_access=dao, unified_access=unified_dao):
        super().__init__("GlobalRatesPCA", p)
        self._dao = data_access
        self._unified_dao = data_access if (data_access is not dao and unified_access is unified_dao) else unified_access
        from src.strategies.global_rates_pca import GlobalRatesPCA
        self.pca_model = GlobalRatesPCA(
            rolling_window=p.get("rolling_window", 120),
            variance_threshold=p.get("variance_threshold", 0.95),
        )
        self.z_window = p.get("z_window", 60)
        self.dv01_ratio = float(p.get("dv01_ratio", 4.2))
        self.leg1_weight = float(p.get("leg1_weight", 50.0))
        self.leg2_weight = float(p.get("leg2_weight", 50.0))
        self.knowledge_cutoff = p.get("knowledge_cutoff")

    def generate_signals(self, data=None, *, knowledge_cutoff: Optional[datetime] = None):
        df = data if data is not None else self.data
        cutoff = _resolve_knowledge_cutoff(df, knowledge_cutoff or self.knowledge_cutoff)
        tickers = list(self.pca_model.target_rates)
        yields_data = self._unified_dao.market.history(
            symbols=tuple(tickers),
            start=df.index.min().date(),
            end=df.index.max().date(),
            policy=AccessPolicy.BACKTEST,
            knowledge_cutoff=cutoff,
        ).require_usable()
        missing = [ticker for ticker in tickers if ticker not in yields_data.columns]
        if missing:
            raise RuntimeError("Canonical Treasury curve history is incomplete: " + ", ".join(missing))
        df_yields = yields_data.loc[:, tickers].reindex(df.index).ffill(limit=3)
        if df_yields.isna().any().any():
            raise RuntimeError("Canonical Treasury curve history does not cover the backtest window")
        df_sig = self.pca_model.generate_signal(df_yields, z_window=self.z_window)
        signals = pd.DataFrame(index=df.index)
        signals['signal'] = 0
        if 'target_position' in df_sig.columns:
            dv01_scale = max(0.1, float(self.dv01_ratio) / 4.2) if self.dv01_ratio else 1.0
            if 'Level_Signal' in df_sig.columns and 'Slope_Signal' in df_sig.columns:
                target_pos = (df_sig['Level_Signal'] + (0.5 * dv01_scale * df_sig['Slope_Signal'])).clip(-1.0, 1.0)
            else:
                target_pos = (df_sig['target_position'] * dv01_scale).clip(-1.0, 1.0)
            target_pos = target_pos.reindex(signals.index).ffill(limit=3).fillna(0.0)
            pos_change = target_pos.diff().fillna(0)
            signals.loc[pos_change > 0, 'signal'] = 1
            signals.loc[pos_change < 0, 'signal'] = -1
            signals['target_position'] = target_pos
            signals['dv01_ratio'] = float(self.dv01_ratio)
        self.signals = signals
        return signals

class CrossFXVECMAdapter(Strategy):
    def __init__(self, p):
        super().__init__("CrossFXVECM", p)
        from src.strategies.cross_fx_vecm import CrossFXCointegration
        self.vecm_model = CrossFXCointegration(window=p.get("window", 90), z_threshold=p.get("z_threshold", 2.0))
        self.leg2_symbol = p.get("leg2") or p.get("leg2_symbol")
        self.leg1_symbol = p.get("symbol", "DEFAULT")
        self.leg1_weight = float(p.get("leg1_weight", 50.0))
        self.leg2_weight = float(p.get("leg2_weight", 50.0))
        self.dv01_ratio = float(p.get("dv01_ratio", 1.0))
        self._bt_data = p.get("bt_data") 
        
    def generate_signals(self, data=None):
        df_leg1 = data if data is not None else self.data
        
        df_aligned = pd.DataFrame(index=df_leg1.index)
        df_aligned[self.leg1_symbol] = df_leg1['close_price'] if 'close_price' in df_leg1.columns else df_leg1.iloc[:, 0]
        
        if self._bt_data is not None and self.leg2_symbol:
            df_leg2 = self._bt_data.get_symbol_data(self.leg2_symbol)
            if not df_leg2.empty:
                df_aligned[self.leg2_symbol] = df_leg2['close_price'] if 'close_price' in df_leg2.columns else df_leg2.iloc[:, 0]
        
        if self.leg2_symbol not in df_aligned.columns:
            raise RuntimeError(
                f"Canonical second-leg history is unavailable for "
                f"{self.leg2_symbol}"
            )
            
        df_aligned = df_aligned.ffill(limit=3).dropna()
        df_sig = self.vecm_model.generate_signal(df_aligned, leg1=self.leg1_symbol, leg2=self.leg2_symbol)
        
        total_w = abs(self.leg1_weight) + abs(self.leg2_weight)
        w1 = (self.leg1_weight / total_w) if total_w > 0 else 0.5
        w2 = (self.leg2_weight / total_w) if total_w > 0 else 0.5

        signals = pd.DataFrame(index=df_leg1.index)
        signals['signal'] = 0
        if 'target_position' in df_sig.columns:
            pos = df_sig['target_position'].reindex(signals.index).ffill(limit=3).fillna(0)
            weighted_pos = pos * (w1 / 0.5 if w1 > 0 else 1.0)
            pos_change = weighted_pos.diff().fillna(0)
            signals.loc[pos_change > 0, 'signal'] = 1
            signals.loc[pos_change < 0, 'signal'] = -1
            signals['target_position'] = weighted_pos
            signals['leg1_weight'] = w1
            signals['leg2_weight'] = w2
        self.signals = signals
        return signals

class SeasonalityCalendarAdapter(Strategy):
    """Systematic calendar seasonality adapter.
    
    Generates deterministic entry and exit signals matching Day-of-Year (DOY)
    seasonal windows identified by the Seasonality Scanner.
    """
    def __init__(self, p):
        super().__init__("SeasonalityCalendar", p)
        self.start_doy = int(p.get("start_doy", 259))
        self.window_days = int(p.get("window_days", 30))
        self.direction = str(p.get("direction", "Long")).capitalize()

    def generate_signals(self, data=None):
        df = data if data is not None else self.data
        doy = df.index.dayofyear
        if self.start_doy + self.window_days <= 365:
            in_season = (doy >= self.start_doy) & (doy < self.start_doy + self.window_days)
        else:
            in_season = (doy >= self.start_doy) | (doy < (self.start_doy + self.window_days) % 365)
        
        target_pos = pd.Series(0.0, index=df.index)
        target_pos[in_season] = 1.0 if self.direction == "Long" else -1.0
        
        pos_change = target_pos.diff().fillna(0)
        signals = pd.DataFrame(index=df.index)
        signals['signal'] = 0
        signals.loc[pos_change > 0, 'signal'] = 1
        signals.loc[pos_change < 0, 'signal'] = -1
        signals['target_position'] = target_pos
        self.signals = signals
        return signals

def create_strategy_with_adapters(strategy_type: str, parameters: dict, bt_data=None, symbol=None) -> Strategy:
    """Factory including custom adapters."""
    from src.backtest.strategy import create_strategy
    parameters = dict(parameters or {})
    data_access = getattr(bt_data, "_dao", dao)
    unified_access = getattr(bt_data, "_unified_dao", unified_dao)
    
    if strategy_type in ("seasonality", "seasonality_calendar"):
        return SeasonalityCalendarAdapter(parameters)
    elif strategy_type == "krw_flow":
        return KRWFlowAdapter(parameters, data_access=data_access, unified_access=unified_access)
    elif strategy_type == "vol_risk":
        return VRPAdapter(parameters, data_access=data_access, unified_access=unified_access)
    elif strategy_type == "global_rates_pca":
        return GlobalRatesPCAAdapter(parameters, data_access=data_access, unified_access=unified_access)
    elif strategy_type == "cross_fx_vecm":
        parameters['bt_data'] = bt_data
        parameters['symbol'] = symbol
        return CrossFXVECMAdapter(parameters)
    elif strategy_type in ("fx_opt_straddle", "option_straddle", "usdkrw_vol_carry"):
        from src.strategies.fx_option_straddle import FXOptionStraddleAdapter
        return FXOptionStraddleAdapter(parameters, data_access=data_access)
    
    return create_strategy(strategy_type, parameters)

def get_strategy_grid(strategy: str) -> dict:
    """Returns the default parameter sweep grid for a given strategy."""
    if strategy in ("seasonality", "seasonality_calendar"):
        return {"start_doy": [95, 211, 246, 259, 316, 329], "window_days": [7, 14, 30]}
    elif strategy == "sma_crossover":
        return {"fast_period": [5, 10, 15, 20], "slow_period": [20, 30, 50, 100]}
    elif strategy == "rsi_oscillator":
        return {"rsi_period": [7, 14, 21], "upper_bound": [65, 70, 75, 80], "lower_bound": [20, 25, 30, 35]}
    elif strategy == "momentum":
        return {"mom_period": [5, 10, 15, 20], "threshold": [0.001, 0.002, 0.005, 0.010]}
    elif strategy == "mean_reversion":
        return {"bb_period": [10, 20, 30, 50], "bb_std": [1.5, 2.0, 2.5]}
    elif strategy == "breakout":
        return {"lookback": [10, 20, 30, 50]}
    return {}
