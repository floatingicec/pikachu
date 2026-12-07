import pytest
from src.risk.macro_alert_logic import check_alert_thresholds, get_regime_playbook

def test_check_alert_thresholds():
    # Test breach > 1.5
    alert = check_alert_thresholds(current_z=1.6, previous_z=1.0)
    assert alert['is_alert'] is True
    assert "Extreme Expansionary" in alert['message']

    # Test breach < -1.5
    alert = check_alert_thresholds(current_z=-1.6, previous_z=-1.0)
    assert alert['is_alert'] is True
    assert "Extreme Contractionary" in alert['message']

    # Test velocity (change >= 0.5)
    alert = check_alert_thresholds(current_z=0.8, previous_z=0.2)
    assert alert['is_alert'] is True
    assert "1M Z velocity shock" in alert['message']

    # Test no alert
    alert = check_alert_thresholds(current_z=0.5, previous_z=0.4)
    assert alert['is_alert'] is False

def test_get_regime_playbook():
    playbook = get_regime_playbook(regime="Contractionary / Risk-Off", dominant_pillar="Volatility")
    assert "Long USD" in playbook
    assert "Long US 10Y Duration" in playbook

    playbook_exp = get_regime_playbook(regime="Expansionary / Risk-On", dominant_pillar="Chinese Macro")
    assert "Long Copper (HG1)" in playbook_exp
