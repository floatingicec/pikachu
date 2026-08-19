from src.dash_app.app import app
from src.dash_app.tabs import ai_command_center_tab  # noqa: F401


def test_dynamic_ai_command_dependencies_are_optional():
    callback = next(
        value
        for key, value in app.callback_map.items()
        if "ai-cmd-content.children" in key
    )

    dynamic_inputs = callback["inputs"][1:]
    assert dynamic_inputs
    assert all(item.get("allow_optional") is True for item in dynamic_inputs)
    assert callback["state"]
    assert all(item.get("allow_optional") is True for item in callback["state"])


def test_vibe_tab_does_not_claim_unverified_live_activity(monkeypatch):
    class _Context:
        triggered = []

    monkeypatch.setattr(ai_command_center_tab, "callback_context", _Context())

    content, *rest = ai_command_center_tab.update_ai_cmd(
        "tab-vibe",
        None,
        None,
        None,
        None,
        None,
        None,
        None,
        None,
        None,
        None,
    )

    rendered = str(content)
    assert "Live agent telemetry" in rendered
    assert "Not connected" in rendered
    assert "14 Today" not in rendered
