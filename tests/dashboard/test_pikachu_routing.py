import importlib


def test_trade_expression_section_routes_to_renderer(monkeypatch):
    pikachu = importlib.import_module("src.dashboard.pikachu")

    calls = []
    monkeypatch.setattr(
        pikachu,
        "render_trade_expression_tab",
        lambda: calls.append("trade_expression"),
    )

    pikachu._render_section("trade_expression")

    assert calls == ["trade_expression"]


def test_ai_command_center_section_routes_to_renderer(monkeypatch):
    pikachu = importlib.import_module("src.dashboard.pikachu")

    calls = []
    monkeypatch.setattr(
        pikachu,
        "render_ai_command_center_tab",
        lambda: calls.append("ai_command_center"),
        raising=False,
    )

    pikachu._render_section("ai_command_center")

    assert calls == ["ai_command_center"]


def test_ai_reference_library_section_routes_to_renderer(monkeypatch):
    pikachu = importlib.import_module("src.dashboard.pikachu")

    calls = []
    monkeypatch.setattr(
        pikachu,
        "render_ai_reference_library_tab",
        lambda: calls.append("ai_reference_library"),
        raising=False,
    )

    pikachu._render_section("ai_reference_library")

    assert calls == ["ai_reference_library"]
