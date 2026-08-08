import importlib


def test_pikachu_dash_debug_defaults_to_false(monkeypatch):
    monkeypatch.delenv("DASH_DEBUG", raising=False)
    pikachu_dash = importlib.import_module("pikachu_dash")

    assert pikachu_dash._dash_debug_enabled() is False


def test_pikachu_dash_debug_can_be_enabled(monkeypatch):
    monkeypatch.setenv("DASH_DEBUG", "1")
    pikachu_dash = importlib.import_module("pikachu_dash")

    assert pikachu_dash._dash_debug_enabled() is True
