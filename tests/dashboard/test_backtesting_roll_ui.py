from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
BACKTEST_SOURCE = (ROOT / "src/dash_app/tabs/backtest_tab.py").read_text(encoding="utf-8")
EVENT_SOURCE = (ROOT / "src/dash_app/tabs/event_study_tab.py").read_text(encoding="utf-8")


def test_backtesting_tabs_expose_explicit_roll_controls_and_status():
    for source, mode_id, value_id in (
        (BACKTEST_SOURCE, "bt-roll-mode", "bt-roll-value"),
        (EVENT_SOURCE, "ev-roll-mode", "ev-roll-value"),
    ):
        assert mode_id in source
        assert value_id in source
        assert "Spot only (no roll)" in source
        assert "canonical_annualized_bps" in source
        assert "P&L vector status" in source


def test_backtest_tab_does_not_fabricate_trade_rows_or_expose_tracebacks():
    assert "2023-01-05" not in BACKTEST_SOURCE
    assert "initial_capital * 0.082" not in BACKTEST_SOURCE
    assert "traceback.format_exc" not in BACKTEST_SOURCE
    assert "traceback.format_exc" not in EVENT_SOURCE


def test_backtest_tab_renders_canonical_attribution_components():
    for column in (
        "daily_spot_pnl",
        "daily_roll_pnl",
        "daily_transaction_cost",
        "daily_residual_pnl",
        "daily_total_pnl",
    ):
        assert column in BACKTEST_SOURCE
