import sys
import os
import pandas as pd
import numpy as np
import logging
from typing import Dict, Any, Optional

# Configure logging
logger = logging.getLogger(__name__)

class KronosEngine:
    """
    MVC Engine that wraps the Kronos Foundation Model for Financial Time Series.
    It handles model loading, data preprocessing, and forecast generation.
    """
    def __init__(self, model_size: str = "base", max_context: int = 512, device: str = "cpu"):
        """
        Initialize the Kronos predictor.
        
        Args:
            model_size: "mini" (4.1M), "small" (24.7M), or "base" (102.3M)
            max_context: Maximum sequence length (512 for base/small)
            device: 'cpu' or 'cuda'
        """
        self.model_size = model_size
        self.max_context = max_context
        self.device = device
        self.predictor = None
        self.tokenizer = None
        self.model = None
        
        # We need to dynamically add the kronos repo to sys.path so we can import its modules
        kronos_path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "models", "kronos")
        if kronos_path not in sys.path:
            sys.path.append(kronos_path)

    def _load_model(self) -> bool:
        """Lazy load the huggingface model to save memory until a forecast is requested."""
        if self.predictor is not None:
            return True
            
        try:
            # These imports come from the floatingicec/kronos repository
            from model import Kronos, KronosTokenizer, KronosPredictor
            
            # Map size string to HuggingFace repo path
            model_path = f"NeoQuasar/Kronos-{self.model_size}"
            
            # Mini uses a 2k tokenizer, small/base/large use the base tokenizer
            tok_path = "NeoQuasar/Kronos-Tokenizer-2k" if self.model_size == "mini" else "NeoQuasar/Kronos-Tokenizer-base"
            
            logger.info(f"Loading Kronos tokenizer from {tok_path}...")
            self.tokenizer = KronosTokenizer.from_pretrained(tok_path)
            
            logger.info(f"Loading Kronos {self.model_size} model from {model_path}...")
            self.model = Kronos.from_pretrained(model_path)
            
            self.predictor = KronosPredictor(self.model, self.tokenizer, max_context=self.max_context, device=self.device)
            return True
        except ImportError as e:
            logger.error(f"Failed to import Kronos modules. Ensure src/models/kronos exists. {e}")
            return False
        except Exception as e:
            logger.error(f"Failed to load Kronos model: {e}")
            return False

    def forecast(self, 
                 df_prices: pd.DataFrame, 
                 lookback_days: int = 400, 
                 predict_days: int = 10,
                 temperature: float = 1.0,
                 top_p: float = 0.9,
                 samples: int = 1) -> Dict[str, Any]:
        """
        Generate future price paths using the Kronos Foundation Model.
        
        Args:
            df_prices: DataFrame with columns [open, high, low, close] (or legacy open_price, etc.)
            lookback_days: Number of historical days to feed as context
            predict_days: Number of future days to forecast
            temperature: Sampling temperature (higher = more variance)
            top_p: Nucleus sampling probability
            samples: Number of paths to generate and average
            
        Returns:
            Dictionary with the forecasted DataFrame and metadata.
        """
        if not self._load_model():
            return {"success": False, "msg": "Failed to load Kronos model"}
            
        if len(df_prices) < lookback_days:
            lookback_days = len(df_prices)
            
        try:
            # 1. Format DataFrame for Kronos
            df = df_prices.copy()
            if 'datetime' in df.columns:
                df = df.set_index('datetime')
                
            # Map legacy column names if necessary
            col_map = {
                'open_price': 'open', 'high_price': 'high', 
                'low_price': 'low', 'close_price': 'close'
            }
            df = df.rename(columns=col_map)
            
            # Ensure required columns exist
            required = ['open', 'high', 'low', 'close']
            for col in required:
                if col not in df.columns:
                    # Fallback if only close price exists
                    if 'close' in df.columns:
                        df[col] = df['close']
                    else:
                        return {"success": False, "msg": f"Missing required column: {col}"}
            
            # Kronos uses 'timestamps' column natively in its example pipeline
            df = df.reset_index()
            df = df.rename(columns={df.columns[0]: 'timestamps'})
            df['timestamps'] = pd.to_datetime(df['timestamps'])
            
            # 2. Slice the lookback window
            # Kronos expects exactly the lookback amount
            df_history = df.tail(lookback_days).reset_index(drop=True)
            
            x_df = df_history[['open', 'high', 'low', 'close']]
            if 'volume' in df_history.columns:
                x_df['volume'] = df_history['volume']
            if 'amount' in df_history.columns:
                x_df['amount'] = df_history['amount']
                
            x_timestamp = df_history['timestamps']
            
            # 3. Generate future timestamps (skipping weekends for financial data)
            last_date = x_timestamp.iloc[-1]
            future_dates = pd.bdate_range(start=last_date + pd.Timedelta(days=1), periods=predict_days)
            y_timestamp = pd.Series(future_dates)
            
            # 4. Predict
            pred_df = self.predictor.predict(
                df=x_df,
                x_timestamp=x_timestamp,
                y_timestamp=y_timestamp,
                pred_len=predict_days,
                T=temperature,
                top_p=top_p,
                sample_count=samples
            )
            
            return {
                "success": True,
                "historical_df": df_history.set_index("timestamps"),
                "forecast_df": pred_df,
                "last_price": x_df['close'].iloc[-1],
                "forecast_target": pred_df['close'].iloc[-1]
            }
            
        except Exception as e:
            return {"success": False, "msg": f"Forecast execution failed: {e}"}
