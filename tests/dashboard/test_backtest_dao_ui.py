import inspect

from src.dash_app.tabs import backtest_tab


def test_backtest_background_job_is_user_triggered_only():
    source = inspect.getsource(backtest_tab)
    callback_prefix = source.split("def run_backtest_callback", 1)[0]
    callback_decorator = callback_prefix.rsplit("@app.callback(", 1)[1]

    assert "prevent_initial_call=True" in callback_decorator


def test_backtest_outage_message_names_unified_dao():
    source = inspect.getsource(backtest_tab.run_backtest_callback)

    assert "unified DAO inputs" in source
    assert "traceback.format_exc" not in source
