from src.dash_app.tabs import event_study_tab


def test_custom_event_dates_control_remains_mounted_when_not_selected():
    custom_input = event_study_tab.update_custom_input("Central Bank Rate Changes")

    assert getattr(custom_input, "style", {}).get("display") == "none"
    assert getattr(custom_input.children[1], "id", None) == "ev-custom-dates"


def test_custom_event_dates_control_is_visible_when_selected():
    custom_input = event_study_tab.update_custom_input("Custom Event Dates")

    assert getattr(custom_input, "style", {}).get("display") == "block"
    assert getattr(custom_input.children[1], "id", None) == "ev-custom-dates"
