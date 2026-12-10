import pandas as pd
import numpy as np
import torch
import torch.nn as nn
from typing import Dict, Tuple

class VolatilityLSTM(nn.Module):
    def __init__(self, input_size: int = 1, hidden_size: int = 64, num_layers: int = 2, dropout: float = 0.2):
        super().__init__()
        self.hidden_size = hidden_size
        self.num_layers = num_layers
        self.lstm = nn.LSTM(input_size, hidden_size, num_layers, batch_first=True, dropout=dropout)
        self.fc = nn.Linear(hidden_size, 1)

    def forward(self, x):
        out, _ = self.lstm(x)
        out = self.fc(out[:, -1, :])  # take last sequence step
        return out

class LSTMRangeEngine:
    """
    Predicts future trading ranges using an LSTM trained on historical realized volatility.
    Based on the architecture of Yu & Li (2018).
    """
    def __init__(self, seq_length: int = 21, epochs: int = 50, lr: float = 0.001):
        self.seq_length = seq_length
        self.epochs = epochs
        self.lr = lr
        self.model = VolatilityLSTM()
        self.device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        self.model.to(self.device)
        
    def _create_sequences(self, data: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        X, y = [], []
        for i in range(len(data) - self.seq_length):
            X.append(data[i:i+self.seq_length])
            y.append(data[i+self.seq_length])
        return np.array(X), np.array(y)
        
    def fit(self, returns: pd.Series):
        """
        Train the LSTM on rolling realized volatility calculated from the returns series.
        """
        # We model rolling realized volatility (annualized)
        rolling_vol = returns.rolling(window=21).std() * np.sqrt(252)
        rolling_vol = rolling_vol.dropna().values.reshape(-1, 1)
        
        if len(rolling_vol) < self.seq_length + 2:
            raise ValueError("Not enough data to train LSTM")
            
        X, y = self._create_sequences(rolling_vol)
        X_tensor = torch.FloatTensor(X).to(self.device)
        y_tensor = torch.FloatTensor(y).to(self.device)
        
        criterion = nn.MSELoss()
        optimizer = torch.optim.Adam(self.model.parameters(), lr=self.lr)
        
        self.model.train()
        for _ in range(self.epochs):
            optimizer.zero_grad()
            outputs = self.model(X_tensor)
            loss = criterion(outputs, y_tensor)
            loss.backward()
            optimizer.step()
            
    def predict_next_vol(self, returns: pd.Series) -> float:
        """
        Predict the annualized volatility for the next step.
        """
        rolling_vol = returns.rolling(window=21).std() * np.sqrt(252)
        rolling_vol = rolling_vol.dropna().values.reshape(-1, 1)
        
        if len(rolling_vol) < self.seq_length:
            raise ValueError("Not enough data to predict")
            
        last_seq = rolling_vol[-self.seq_length:]
        X_test = torch.FloatTensor(last_seq).unsqueeze(0).to(self.device)
        
        self.model.eval()
        with torch.no_grad():
            pred = self.model(X_test).item()
        return max(pred, 0.0) # Volatility cannot be negative
        
    def get_forecasted_range(self, spot: float, returns: pd.Series, forecast_days: int = 5, std_multiplier: float = 2.0) -> Dict[str, float]:
        """
        Calculate the predicted trading range for the next N days.
        Returns a dict with spot, predicted volatility, and the lower/upper bounds.
        """
        pred_ann_vol = self.predict_next_vol(returns)
        
        # Convert annual vol to forecast period vol
        period_vol = pred_ann_vol * np.sqrt(forecast_days / 252.0)
        
        # Calculate range (Normal distribution approximation)
        move = spot * period_vol * std_multiplier
        return {
            "predicted_annual_vol": pred_ann_vol,
            "lower_bound": spot - move,
            "upper_bound": spot + move,
            "spot": spot
        }
