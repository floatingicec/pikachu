import pandas as pd
import dash_bootstrap_components as dbc

from src.dash_app.tabs.trade_idea_funnel_tab import _action_pack_cards


def _walk(component):
    if isinstance(component, (list, tuple)):
        for child in component:
            yield from _walk(child)
        return
    if component is None:
        return
    yield component
    children = getattr(component, "children", None)
    if children is not None:
        yield from _walk(children)


def test_action_pack_cards_use_prefill_href_from_engine():
    candidates = pd.DataFrame(
        [
            {
                "Candidate": "USDJPY LONG",
                "Asset Class": "FX",
                "Source": "FX Carry",
                "Expression": "Forward",
                "Priority": "High",
                "Evidence": "Carry +125 bps | Carry Z +2.1",
            }
        ]
    )

    rendered = _action_pack_cards(candidates)

    buttons = [component for component in _walk(rendered) if isinstance(component, dbc.Button)]
    hrefs = [button.href for button in buttons]

    assert any(href.startswith("/scenario?prefill=") for href in hrefs)
    assert any(href.startswith("/backtest?prefill=") for href in hrefs)
    assert any(href.startswith("/signals?prefill=") for href in hrefs)
