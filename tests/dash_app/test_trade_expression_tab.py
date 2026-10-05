from src.dash_app.tabs.trade_expression_tab import evaluate_trade


def test_trade_expression_tab_renders_payoff_matrix():
    output = evaluate_trade(
        n_clicks=1,
        asset="EURUSD Curncy",
        view="bullish",
        target=1.15,
        horizon=90
    )
    assert output is not None
    output_str = str(output)
    assert "Payoff Architecture Matrix" in output_str
    assert "Execution Instrument Comparison" in output_str
    assert "Asymmetric Payoff & Carry Profiling" in output_str
