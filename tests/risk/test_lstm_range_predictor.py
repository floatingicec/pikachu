import pytest
import pandas as pd
import numpy as np
torch = pytest.importorskip("torch", reason="PyTorch is an optional LSTM dependency")
from src.risk.lstm_range_predictor import VolatilityLSTM, LSTMRangeEngine

def test_volatility_lstm_forward():
    model = VolatilityLSTM(input_size=1, hidden_size=16, num_layers=1, dropout=0.0)
    
    # Batch size 2, seq_length 21, input_size 1
    dummy_input = torch.randn(2, 21, 1)
    output = model(dummy_input)
    
    # Output should be (batch_size, 1)
    assert output.shape == (2, 1)

def test_lstm_range_engine_fit_and_predict():
    engine = LSTMRangeEngine(seq_length=10, epochs=2, lr=0.01)
    
    # Create dummy returns (sine wave to simulate volatility cycle)
    t = np.linspace(0, 100, 200)
    returns_data = np.sin(t) * 0.01
    returns = pd.Series(returns_data)
    
    # Fit the engine
    engine.fit(returns)
    
    # Predict next volatility
    pred_vol = engine.predict_next_vol(returns)
    assert isinstance(pred_vol, float)
    assert pred_vol >= 0.0
    
    # Get range
    spot = 100.0
    forecast_days = 5
    result = engine.get_forecasted_range(spot, returns, forecast_days, std_multiplier=2.0)
    
    assert "predicted_annual_vol" in result
    assert "lower_bound" in result
    assert "upper_bound" in result
    
    assert result["lower_bound"] <= spot
    assert result["upper_bound"] >= spot
    assert result["spot"] == spot
