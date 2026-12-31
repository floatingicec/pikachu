from datetime import datetime, timezone
import pandas as pd
from src.backtest.strategy import Strategy
from src.data import dao, unified_dao
from src.data.access.types import AccessPolicy


def _end_of_day_cutoff(df: pd.DataFrame) -> datetime:
    end_d = pd.to_datetime(df.index.max()).date()
    return datetime(end_d.year, end_d.month, end_d.day, 23, 59, 59, tzinfo=timezone.utc)


def _bounded_ffill(obj, limit: int = 5):
    return obj.ffill(limit=limit)

class KRWFlowAdapter(Strategy):
    def __init__(self, p, *, data_access=dao, unified_access=unified_dao):
        super().__init__("KRWFlowBasket", p)
        self._dao = data_access
        self._unified_dao = unified_access if unified_access is not unified_dao else data_access
        from src.strategies.krw_flow_basket import KRWFlowBasketSignal
        self.krw_model = KRWFlowBasketSignal(rolling_window=p.get("rolling_window", 60))
        self.method = p.get("method", "ridge")
        self.z_window = p.get("z_window", 21)
        
    def generate_signals(self, data=None):
        df = data if data is not None else self.data
        cutoff = _end_of_day_cutoff(df)
        hist_client = self._unified_dao if hasattr(self._unified_dao, "market") else unified_dao

        # --- Fetch the full basket of peer currencies for multi-asset regression ---
        basket_tickers = list(self.krw_model.basket_tickers) + [self.krw_model.target_ticker]
        basket_data = hist_client.market.history(
            symbols=tuple(basket_tickers),
            start=df.index.min().date(),
            end=df.index.max().date(),
            fields=("close_price",),
            policy=AccessPolicy.BACKTEST,
            knowledge_cutoff=cutoff,
        ).require_usable()

        # Build a price DataFrame from MultiIndex columns or flat columns
        if isinstance(basket_data.columns, pd.MultiIndex):
            df_prices = pd.DataFrame({
                ticker: pd.to_numeric(basket_data.get((ticker, "close_price"), pd.Series(dtype=float)), errors="coerce")
                for ticker in basket_tickers
                if (ticker, "close_price") in basket_data.columns
            }, index=basket_data.index)
        else:
            df_prices = basket_data.copy()
        df_prices = _bounded_ffill(df_prices.reindex(df.index))

        # --- Fetch KOSPFNET foreign flow data ---
        flow_data = hist_client.market.history(
            symbols=("KOSPFNET Index",),
            start=df.index.min().date(),
            end=df.index.max().date(),
            policy=AccessPolicy.BACKTEST,
            knowledge_cutoff=cutoff,
        ).require_usable()
        if "KOSPFNET Index" not in flow_data.columns:
            raise RuntimeError("Canonical Korean foreign-flow history is incomplete")
        df_kospfnet = _bounded_ffill(flow_data["KOSPFNET Index"].reindex(df.index))
        if df_kospfnet.isna().any():
            raise RuntimeError(
                "Canonical Korean foreign-flow history does not cover the "
                "backtest window"
            )
            
        df_sig = self.krw_model.generate_flow_signal(
            df_prices, df_kospfnet, method=self.method, z_window=self.z_window
        )
        signals = pd.DataFrame(index=df.index)
        signals['signal'] = 0
        if 'target_position' in df_sig.columns:
            pos = _bounded_ffill(pd.to_numeric(df_sig['target_position'], errors='coerce').reindex(df.index)).fillna(0.0)
            signals['target_position'] = pos
            pos_change = pos.diff().fillna(0.0)
            signals.loc[pos_change > 0, 'signal'] = 1
            signals.loc[pos_change < 0, 'signal'] = -1
        self.signals = signals
        return signals

class VRPAdapter(Strategy):
    def __init__(self, p, *, data_access=dao, unified_access=unified_dao):
        super().__init__("VolRiskPremium", p)
        self._dao = data_access
        self._unified_dao = unified_access if unified_access is not unified_dao else data_access
        from src.strategies.vol_risk_premium import VolatilityRiskPremium
        self.vrp_model = VolatilityRiskPremium(rv_window=p.get("rv_window", 20), z_threshold=p.get("z_threshold", 1.5))
        
    def generate_signals(self, data=None):
        df = data if data is not None else self.data
        cutoff = _end_of_day_cutoff(df)
        hist_client = self._unified_dao if hasattr(self._unified_dao, "market") else unified_dao
        vol_data = hist_client.market.history(
            symbols=("VIX Index",),
            start=df.index.min().date(),
            end=df.index.max().date(),
            policy=AccessPolicy.BACKTEST,
            knowledge_cutoff=cutoff,
        ).require_usable()
        if "VIX Index" not in vol_data.columns:
            raise RuntimeError("Canonical VIX history is incomplete")
        df_implied_vol = _bounded_ffill(vol_data["VIX Index"].reindex(df.index))
        if df_implied_vol.isna().any():
            raise RuntimeError(
                "Canonical VIX history does not cover the backtest window"
            )
            
        df_sig = self.vrp_model.generate_signal(df['close_price'], df_implied_vol)
        signals = pd.DataFrame(index=df.index)
        signals['signal'] = 0
        if 'target_position' in df_sig.columns:
            pos = _bounded_ffill(pd.to_numeric(df_sig['target_position'], errors='coerce').reindex(df.index)).fillna(0.0)
            signals['target_position'] = pos
            pos_change = pos.diff().fillna(0.0)
            signals.loc[pos_change > 0, 'signal'] = 1
            signals.loc[pos_change < 0, 'signal'] = -1
        self.signals = signals
        return signals

def _leg_weight_scale(leg1_weight: float, leg2_weight: float) -> float:
    """Compute relative leg exposure scale factor (1.0 for balanced 50/50 weights)."""
    w1 = max(0.0, float(leg1_weight))
    w2 = max(0.0, float(leg2_weight))
    denom = max(w1 + w2, 1e-6)
    return round(max(0.05, min(2.0, 2.0 * w1 / denom)), 4)


class GlobalRatesPCAAdapter(Strategy):
    def __init__(self, p, *, data_access=dao, unified_access=unified_dao):
        super().__init__("GlobalRatesPCA", p)
        self._dao = data_access
        self._unified_dao = unified_access if unified_access is not unified_dao else data_access
        from src.strategies.global_rates_pca import GlobalRatesPCA
        self.pca_model = GlobalRatesPCA(
            rolling_window=p.get("rolling_window", 120),
            variance_threshold=p.get("variance_threshold", 0.95),
        )
        self.z_window = p.get("z_window", 60)
        self.dv01_ratio = float(p.get("dv01_ratio", 4.2))
        self.leg1_weight = float(p.get("leg1_weight", 50.0))
        self.leg2_weight = float(p.get("leg2_weight", 50.0))
        
    def generate_signals(self, data=None):
        df = data if data is not None else self.data
        cutoff = _end_of_day_cutoff(df)
        hist_client = self._unified_dao if hasattr(self._unified_dao, "market") else unified_dao
        tickers = list(self.pca_model.target_rates)
        yields_data = hist_client.market.history(
            symbols=tuple(tickers),
            start=df.index.min().date(),
            end=df.index.max().date(),
            policy=AccessPolicy.BACKTEST,
            knowledge_cutoff=cutoff,
        ).require_usable()
        missing = [ticker for ticker in tickers if ticker not in yields_data.columns]
        if missing:
            raise RuntimeError(
                "Canonical Treasury curve history is incomplete: "
                + ", ".join(missing)
            )
        df_yields = _bounded_ffill(yields_data.loc[:, tickers].reindex(df.index))
        if df_yields.isna().any().any():
            raise RuntimeError(
                "Canonical Treasury curve history does not cover the "
                "backtest window"
            )
        df_sig = self.pca_model.generate_signal(
            df_yields,
            z_window=self.z_window,
        )
        signals = pd.DataFrame(index=df.index)
        signals['signal'] = 0
        weight_scale = _leg_weight_scale(self.leg1_weight, self.leg2_weight)
        if 'target_position' in df_sig.columns:
            pos = _bounded_ffill(pd.to_numeric(df_sig['target_position'], errors='coerce').reindex(df.index)).fillna(0.0) * weight_scale
            signals['target_position'] = pos
            pos_change = pos.diff().fillna(0.0)
            signals.loc[pos_change > 0, 'signal'] = 1
            signals.loc[pos_change < 0, 'signal'] = -1
        signals.attrs['dv01_ratio'] = self.dv01_ratio
        signals.attrs['leg_weight_scale'] = weight_scale
        self.signals = signals
        return signals

class CrossFXVECMAdapter(Strategy):
    def __init__(self, p):
        super().__init__("CrossFXVECM", p)
        from src.strategies.cross_fx_vecm import CrossFXCointegration
        self.vecm_model = CrossFXCointegration(window=p.get("window", 90), z_threshold=p.get("z_threshold", 2.0))
        self.leg2_symbol = p.get("leg2")
        self.leg1_symbol = p.get("symbol", "DEFAULT")
        self.leg1_weight = float(p.get("leg1_weight", 50.0))
        self.leg2_weight = float(p.get("leg2_weight", 50.0))
        self.dv01_ratio = float(p.get("dv01_ratio", 1.0))
        self._bt_data = p.get("bt_data") 
        
    def generate_signals(self, data=None):
        df_leg1 = data if data is not None else self.data
        
        df_aligned = pd.DataFrame(index=df_leg1.index)
        df_aligned[self.leg1_symbol] = df_leg1['close_price']
        
        if self._bt_data is not None and self.leg2_symbol:
            df_leg2 = self._bt_data.get_symbol_data(self.leg2_symbol)
            if not df_leg2.empty:
                df_aligned[self.leg2_symbol] = df_leg2['close_price']
        
        if self.leg2_symbol not in df_aligned.columns:
            raise RuntimeError(
                f"Canonical second-leg history is unavailable for "
                f"{self.leg2_symbol}"
            )
            
        df_aligned = _bounded_ffill(df_aligned).dropna()
        df_sig = self.vecm_model.generate_signal(df_aligned, leg1=self.leg1_symbol, leg2=self.leg2_symbol)
        
        signals = pd.DataFrame(index=df_leg1.index)
        signals['signal'] = 0
        weight_scale = _leg_weight_scale(self.leg1_weight, self.leg2_weight)
        if 'target_position' in df_sig.columns:
            pos = _bounded_ffill(pd.to_numeric(df_sig['target_position'], errors='coerce').reindex(signals.index)).fillna(0.0) * weight_scale
            signals['target_position'] = pos
            pos_change = pos.diff().fillna(0.0)
            signals.loc[pos_change > 0, 'signal'] = 1
            signals.loc[pos_change < 0, 'signal'] = -1
        signals.attrs['dv01_ratio'] = self.dv01_ratio
        signals.attrs['leg_weight_scale'] = weight_scale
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
    parameters = parameters or {}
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

