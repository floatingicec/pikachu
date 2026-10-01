# tests/dashboard/test_trade_scoring_tab.py
import pytest
from src.dash_app.tabs.trade_scoring_tab import UNIVERSE_PRESETS, render_trade_scoring_tab
from src.strategies.trade_scoring_engine import TradeScoringWeights


def test_universe_presets_exist():
    assert "Asian Equities (HSI, NKY, KOSPI2, XU1, SHSZ300, TWSE)" in UNIVERSE_PRESETS
    assert "G10 FX" in UNIVERSE_PRESETS
    assert "Asian NDFs / FX (CNH, KRW, TWD, INR, IDR, SGD)" in UNIVERSE_PRESETS
    assert len(UNIVERSE_PRESETS["G10 FX"]) >= 5


def test_weights_dataclass_defaults():
    w = TradeScoringWeights()
    assert w.momentum_weight == 0.20
    assert w.carry_weight == 0.30
    assert w.value_weight == 0.20
