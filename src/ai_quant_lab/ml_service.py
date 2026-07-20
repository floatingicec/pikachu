# -*- coding: utf-8 -*-
"""
AI Quant Lab - Machine Learning Signal Service
Provides feature engineering, model training, validation, and signal prediction using LightGBM, XGBoost, and Scikit-Learn.
"""

import os
import sys
import numpy as np
import pandas as pd
from datetime import datetime, timedelta
import joblib
from typing import Dict, List, Any, Tuple, Optional

# Ensure project root is in path
project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), '../..'))
if project_root not in sys.path: sys.path.insert(0, project_root)
from src.core.config import MODELS_DIR

# Try importing ML libraries
try:
    from sklearn.linear_model import Ridge
    from sklearn.preprocessing import StandardScaler
    import lightgbm as lgb
    import xgboost as xgb
    ML_AVAILABLE = True
except ImportError:
    ML_AVAILABLE = False

from src.core.config import MODELS_DIR


class MLSignalService:
    """
    Service for training machine learning models to forecast forward returns and generate trading signals.
    """
    def __init__(self, model_dir: str = str(MODELS_DIR)):
        self.model_dir = model_dir
        os.makedirs(self.model_dir, exist_ok=True)
        
    def build_features(self, df: pd.DataFrame, label_horizon: int = 5) -> Tuple[pd.DataFrame, pd.Series]:
        """
        Build technical features and target labels for ML training.
        
        Args:
            df: DataFrame containing Close, Open, High, Low, and Volume.
            label_horizon: Forward days to predict returns (target).
            
        Returns:
            X (features), y (target returns)
        """
        # Ensure we have standard names
        df = df.copy()
        if "Close" not in df.columns:
            # Try to map columns
            col_map = {c.lower(): c for c in df.columns}
            if "close" in col_map:
                df = df.rename(columns={col_map["close"]: "Close"})
            else:
                # Fallback to the first numeric column
                numeric_cols = df.select_dtypes(include=[np.number]).columns
                if len(numeric_cols) > 0:
                    df["Close"] = df[numeric_cols[0]]
                else:
                    raise ValueError("No numeric Close price column found.")

        close = df["Close"]
        
        features = pd.DataFrame(index=df.index)
        
        # 1. Lags & Returns
        for lag in [1, 2, 3, 5, 10, 20]:
            features[f"return_lag_{lag}"] = close.pct_change(lag)
            
        # 2. Moving Average Ratios
        for ma in [10, 20, 50, 100]:
            features[f"ma_ratio_{ma}"] = close / close.rolling(ma).mean() - 1.0
            
        # 3. Rolling Volatility
        for vol in [5, 10, 20, 60]:
            features[f"vol_{vol}"] = close.pct_change().rolling(vol).std()
            
        # 4. RSI (Relative Strength Index)
        delta = close.diff()
        for rsi_len in [14, 28]:
            gain = delta.where(delta > 0, 0.0)
            loss = -delta.where(delta < 0, 0.0)
            avg_gain = gain.ewm(span=rsi_len, adjust=False).mean()
            avg_loss = loss.ewm(span=rsi_len, adjust=False).mean()
            rs = avg_gain / (avg_loss + 1e-10)
            features[f"rsi_{rsi_len}"] = 100.0 - (100.0 / (1.0 + rs))

        # 5. MACD (Moving Average Convergence Divergence)
        ema_12 = close.ewm(span=12, adjust=False).mean()
        ema_26 = close.ewm(span=26, adjust=False).mean()
        macd_line = ema_12 - ema_26
        signal_line = macd_line.ewm(span=9, adjust=False).mean()
        features["macd_hist"] = macd_line - signal_line
        
        # Target: Forward n-day return
        target = close.shift(-label_horizon).pct_change(label_horizon)
        
        # Align features and target
        features.dropna(inplace=True)
        # Drop last few rows where forward target is NaN
        valid_idx = target.dropna().index.intersection(features.index)
        
        X = features.loc[valid_idx]
        y = target.loc[valid_idx]
        
        return X, y

    def train_model(self, X: pd.DataFrame, y: pd.Series, model_type: str = "lightgbm", test_size: float = 0.2) -> Dict[str, Any]:
        """
        Train an ML model and validate on out-of-sample data.
        
        Args:
            X: Features DataFrame
            y: Target Series
            model_type: "lightgbm", "xgboost", or "ridge"
            test_size: Ratio of data used for validation
            
        Returns:
            Dict containing performance metrics and paths of saved model artifacts.
        """
        if not ML_AVAILABLE:
            raise RuntimeError("ML libraries not installed or failed to import.")
            
        # Time-series split (no lookahead bias)
        split_idx = int(len(X) * (1 - test_size))
        
        X_train, X_val = X.iloc[:split_idx], X.iloc[split_idx:]
        y_train, y_val = y.iloc[:split_idx], y.iloc[split_idx:]
        
        # Scale features
        scaler = StandardScaler()
        X_train_scaled = scaler.fit_transform(X_train)
        X_val_scaled = scaler.transform(X_val)
        
        if model_type == "lightgbm":
            model = lgb.LGBMRegressor(n_estimators=100, learning_rate=0.05, random_state=42, verbose=-1)
            model.fit(X_train_scaled, y_train)
        elif model_type == "xgboost":
            model = xgb.XGBRegressor(n_estimators=100, learning_rate=0.05, random_state=42, verbosity=0)
            model.fit(X_train_scaled, y_train)
        elif model_type == "ridge":
            model = Ridge(alpha=1.0)
            model.fit(X_train_scaled, y_train)
        else:
            raise ValueError(f"Unknown model type: {model_type}")
            
        # Evaluate
        train_preds = model.predict(X_train_scaled)
        val_preds = model.predict(X_val_scaled)
        
        # Directional accuracy (sign of returns)
        train_dir = np.sign(train_preds) == np.sign(y_train)
        val_dir = np.sign(val_preds) == np.sign(y_val)
        
        metrics = {
            "train_rmse": float(np.sqrt(np.mean((train_preds - y_train) ** 2))),
            "val_rmse": float(np.sqrt(np.mean((val_preds - y_val) ** 2))),
            "train_accuracy": float(np.mean(train_dir)),
            "val_accuracy": float(np.mean(val_dir)),
            "split_date": str(X.index[split_idx].date() if isinstance(X.index, pd.DatetimeIndex) else split_idx)
        }
        
        # Save model and scaler artifacts
        model_filename = os.path.join(self.model_dir, f"{model_type}_model.joblib")
        scaler_filename = os.path.join(self.model_dir, f"{model_type}_scaler.joblib")
        
        joblib.dump(model, model_filename)
        joblib.dump(scaler, scaler_filename)
        
        metrics["model_path"] = model_filename
        metrics["scaler_path"] = scaler_filename
        
        return metrics

    def predict_signal(self, df: pd.DataFrame, model_type: str = "lightgbm") -> Dict[str, Any]:
        """
        Generate signal recommendations using a saved model and scaler.
        
        Args:
            df: DataFrame containing price history.
            model_type: Model name to load ("lightgbm", "xgboost", "ridge")
            
        Returns:
            Dict containing predicted return and recommended action.
        """
        model_filename = os.path.join(self.model_dir, f"{model_type}_model.joblib")
        scaler_filename = os.path.join(self.model_dir, f"{model_type}_scaler.joblib")
        
        if not os.path.exists(model_filename) or not os.path.exists(scaler_filename):
            raise FileNotFoundError(f"No trained {model_type} model found. Please train a model first.")
            
        model = joblib.load(model_filename)
        scaler = joblib.load(scaler_filename)
        
        # Build features (pass label_horizon=5, but we only need features)
        X, _ = self.build_features(df, label_horizon=5)
        if X.empty:
            raise ValueError("Insufficient data to build features for prediction.")
            
        # Standardize the latest row of features
        latest_features = X.tail(1)
        latest_scaled = scaler.transform(latest_features)
        
        # Predict forward return
        pred_return = float(model.predict(latest_scaled)[0])
        
        # Decide action (buy if predicted return positive, sell if negative, wait if close to zero)
        # Assuming threshold is 0.05% change
        threshold = 0.0005
        if pred_return > threshold:
            action = "BUY"
            confidence = min(0.95, 0.5 + abs(pred_return) * 100.0)
        elif pred_return < -threshold:
            action = "SELL"
            confidence = min(0.95, 0.5 + abs(pred_return) * 100.0)
        else:
            action = "WAIT"
            confidence = 0.5
            
        return {
            "predicted_return": round(pred_return, 6),
            "action": action,
            "confidence": round(confidence, 3),
            "date": str(df.index[-1].date() if isinstance(df.index, pd.DatetimeIndex) else df.index[-1])
        }
