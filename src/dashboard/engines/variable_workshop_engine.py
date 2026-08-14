import os
import json
import pandas as pd
import numpy as np
from src.core.config import UNIVERSE_FILE, CUSTOM_VAR_FILE

UNIVERSE_FILE = str(UNIVERSE_FILE)
CUSTOM_VAR_FILE = str(CUSTOM_VAR_FILE)

class VariableWorkshopEngine:
    TRANSFORM_OPTIONS = [
        "Z-Score", "Pct Change", "Log Returns", "Momentum",
        "Rolling Sharpe", "Drawdown", "RSI", "MA Crossover Signal",
        "Mean Reversion Signal", "Percentile Rank", "Cumulative Return",
        "Min-Max Normalization", "Log Transform", "Standardize",
        "Winsorize", "Forward Returns"
    ]

    def load_universes(self) -> dict:
        data = {}
        fallback_path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(__file__)))), "config", "data", "universes.json")
        if os.path.exists(fallback_path):
            try:
                with open(fallback_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
            except Exception:
                pass
        
        if os.path.exists(UNIVERSE_FILE):
            try:
                with open(UNIVERSE_FILE, "r", encoding="utf-8") as f:
                    user_data = json.load(f)
                    if user_data:
                        for k, v in user_data.items():
                            if v or k not in data:
                                data[k] = v
            except Exception:
                pass
        return data or {"Custom": []}

    def save_universes(self, data: dict):
        os.makedirs(os.path.dirname(UNIVERSE_FILE), exist_ok=True)
        with open(UNIVERSE_FILE, "w") as f:
            json.dump(data, f, indent=2)

    def load_custom_vars(self) -> dict:
        try:
            with open(CUSTOM_VAR_FILE, "r") as f:
                return json.load(f)
        except Exception:
            return {}

    def save_custom_var(self, name: str, meta: dict):
        data = self.load_custom_vars()
        data[name] = meta
        os.makedirs(os.path.dirname(CUSTOM_VAR_FILE), exist_ok=True)
        with open(CUSTOM_VAR_FILE, "w") as f:
            json.dump(data, f, indent=2)

    def apply_transform(self, series: pd.Series, transform: str, params: dict) -> pd.Series:
        p = params.get("period", 30)
        if transform == "Z-Score":
            return ((series - series.rolling(p).mean()) / series.rolling(p).std()).round(4)
        elif transform == "Pct Change":
            return series.pct_change(params.get("period", 1)).round(4)
        elif transform == "Log Returns":
            return np.log(series / series.shift(1)).round(4)
        elif transform == "Momentum":
            return (series.rolling(params.get("long", 30)).mean() - series.rolling(params.get("short", 10)).mean()).round(4)
        elif transform == "Rolling Sharpe":
            ret = series.ffill().pct_change()
            return (ret.rolling(p).mean() / ret.rolling(p).std()).round(4)
        elif transform == "Drawdown":
            return ((series - series.expanding().max()) / series.expanding().max() * 100).round(4)
        elif transform == "RSI":
            delta = series.diff()
            gain = delta.where(delta > 0, 0).rolling(p).mean()
            loss = (-delta.where(delta < 0, 0)).rolling(p).mean()
            rs = gain / loss
            return (100 - (100 / (1 + rs))).round(2)
        elif transform == "MA Crossover Signal":
            sma = series.rolling(params.get("short", 10)).mean()
            lma = series.rolling(params.get("long", 30)).mean()
            return pd.Series(np.where(sma > lma, 1, np.where(sma < lma, -1, 0)), index=series.index)
        elif transform == "Mean Reversion Signal":
            z = ((series - series.rolling(p).mean()) / series.rolling(p).std())
            return pd.Series(np.where(z < -2, 1, np.where(z > 2, -1, 0)), index=series.index)
        elif transform == "Percentile Rank":
            return series.rolling(p).apply(lambda x: pd.Series(x).rank(pct=True).iloc[-1] * 100, raw=False).round(2)
        elif transform == "Cumulative Return":
            return ((1 + series.ffill().pct_change()).cumprod() - 1).round(4)
        elif transform == "Min-Max Normalization":
            mn = series.rolling(p).min()
            mx = series.rolling(p).max()
            return ((series - mn) / (mx - mn)).round(4)
        elif transform == "Log Transform":
            return np.log(series).round(4)
        elif transform == "Standardize":
            return ((series - series.mean()) / series.std()).round(4)
        elif transform == "Winsorize":
            lower = params.get("lower", 0.01)
            upper = params.get("upper", 0.99)
            return series.clip(lower=series.quantile(lower), upper=series.quantile(upper)).round(4)
        elif transform == "Forward Returns":
            fwd = params.get("fwd", 5)
            return (series.shift(-fwd) / series - 1).round(4)
        
        return series
