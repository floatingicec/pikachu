import importlib
import sys

import dash_bootstrap_components as dbc


def test_vision_quant_imports_without_openai_package():
    sys.modules.pop("src.dash_app.tabs.vision_quant_tab", None)

    module = importlib.import_module("src.dash_app.tabs.vision_quant_tab")

    assert callable(module.layout)


def test_vision_quant_reports_missing_openai_package(monkeypatch):
    sys.modules.pop("src.dash_app.tabs.vision_quant_tab", None)
    monkeypatch.setitem(sys.modules, "openai", None)
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    module = importlib.import_module("src.dash_app.tabs.vision_quant_tab")

    result = module.analyze_image(
        1,
        "data:image/png;base64,AAAA",
        "Explain the chart.",
    )

    assert isinstance(result, dbc.Alert)
    assert "OpenAI package is not installed" in str(result.children)
