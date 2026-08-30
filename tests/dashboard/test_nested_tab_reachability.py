from src.dash_app.tabs import (
    bond_issuance_tab,
    equity_tab,
    pikachu_pretrade_tabs,
    quantlib_tab,
    seasonality_tab,
)


def _assert_tabs(tabs, active_tab, tab_ids):
    assert tabs.active_tab == active_tab
    assert [tab.tab_id for tab in tabs.children] == tab_ids


def test_bond_issuance_tabs_are_reachable():
    tabs = bond_issuance_tab.layout().children[2]
    _assert_tabs(
        tabs,
        "bond-issuance-tab",
        ["bond-issuance-tab", "bond-pricing-tab"],
    )


def test_equity_tabs_are_reachable():
    tabs = equity_tab.layout().children[2]
    _assert_tabs(
        tabs,
        "equity-index-tracker-tab",
        [
            "equity-index-tracker-tab",
            "equity-daily-analysis-tab",
            "equity-china-edb-tab",
            "equity-akshare-tab",
            "equity-qlib-tab",
            "equity-return-decomp-tab",
            "equity-vol-surface-tab",
            "equity-etf-flows-tab",
            "equity-em-screen-tab",
        ],
    )


def test_pretrade_tabs_are_reachable_at_every_level():
    top_tabs = pikachu_pretrade_tabs.layout().children[2]
    _assert_tabs(
        top_tabs,
        "pretrade-positioning-tab",
        ["pretrade-positioning-tab", "pretrade-event-playbooks-tab", "pretrade-staging-tab"],
    )

    positioning_tabs = (
        pikachu_pretrade_tabs._create_positioning_layout().children[0]
    )
    _assert_tabs(
        positioning_tabs,
        "positioning-heatmap-tab",
        [
            "positioning-heatmap-tab",
            "positioning-timeseries-tab",
            "positioning-gamma-tab",
        ],
    )

    event_tabs = (
        pikachu_pretrade_tabs._create_event_playbook_layout().children[0]
    )
    _assert_tabs(
        event_tabs,
        "event-playbook-summary-tab",
        [
            "event-playbook-summary-tab",
            "event-playbook-reaction-tab",
            "event-playbook-releases-tab",
        ],
    )


def test_quantlib_tabs_are_reachable_at_every_level():
    top_tabs = quantlib_tab.layout().children[2]
    _assert_tabs(
        top_tabs,
        "quantlib-ir-curves-tab",
        [
            "quantlib-ir-curves-tab",
            "quantlib-fx-forward-tab",
            "quantlib-options-tab",
            "quantlib-cross-pair-tab",
            "quantlib-roll-monitor-tab",
        ],
    )

    options_tabs = quantlib_tab._create_options_pricer_layout().children[1]
    _assert_tabs(
        options_tabs,
        "quantlib-vanilla-option-tab",
        [
            "quantlib-vanilla-option-tab",
            "quantlib-vol-surface-tab",
            "quantlib-implied-vol-tab",
        ],
    )


def test_seasonality_tabs_are_reachable():
    tabs = seasonality_tab.layout().children[2]
    _assert_tabs(
        tabs,
        "seasonality-briefing-tab",
        ["seasonality-briefing-tab", "seasonality-workbench-tab"],
    )
