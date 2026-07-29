from __future__ import annotations

import inspect

from src.dash_app.tabs import rates_tab


def test_rates_tab_does_not_load_swaption_data_at_import_time():
    source = inspect.getsource(rates_tab)

    assert "swaption_pricer = SwaptionPricer()" not in source


def test_swaption_pricer_is_created_lazily_and_reused(monkeypatch):
    created = []

    class _Pricer:
        def __init__(self):
            created.append(self)

    monkeypatch.setattr(rates_tab, "SwaptionPricer", _Pricer)
    rates_tab._get_swaption_pricer.cache_clear()

    first = rates_tab._get_swaption_pricer()
    second = rates_tab._get_swaption_pricer()

    assert first is second
    assert len(created) == 1
