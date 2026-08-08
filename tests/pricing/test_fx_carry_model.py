import src.pricing.fx_carry_model as model


def test_normalise_model_pair_accepts_dashboard_pair_formats():
    assert model._normalise_model_pair("USDCNH") == "USD-CNH"
    assert model._normalise_model_pair("EURUSD") == "USD-EUR"
    assert model._normalise_model_pair("GBPUSD") == "USD-GBP"
    assert model._normalise_model_pair("USD-JPY") == "USD-JPY"
    assert model._normalise_model_pair("EURJPY") is None


def test_run_all_regressions_normalises_pairs_and_passes_lag_flag(monkeypatch):
    calls = []

    def fake_run_regression(pair, use_lags=True):
        calls.append((pair, use_lags))
        return None

    monkeypatch.setattr(model, "run_regression", fake_run_regression)

    result = model.run_all_regressions(["USDCNH", "GBPUSD", "EURUSD"], use_lags=False)

    assert result == []
    assert calls == [("USD-CNH", False), ("USD-GBP", False), ("USD-EUR", False)]
