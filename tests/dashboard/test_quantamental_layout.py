from src.dash_app.tabs import quantamental_tab


def test_quantamental_layout_has_reachable_function_tabs():
    page = quantamental_tab.layout()
    tabs = page.children[2]

    assert tabs.active_tab == "quantamental-vintage-tab"
    assert [tab.tab_id for tab in tabs.children] == [
        "quantamental-vintage-tab",
        "quantamental-macro-beta-tab",
        "quantamental-ranking-tab",
    ]
