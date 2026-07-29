from src.dash_app.tabs.trade_scanner_tab import _compute_confidence


def test_trade_scanner_uses_explicit_confidence():
    assert _compute_confidence({"confidence": 72.5, "value": 9}) == 72.5


def test_trade_scanner_does_not_invent_missing_confidence():
    assert _compute_confidence({"value": 2.5}) is None
