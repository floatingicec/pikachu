import pandas as pd

from dash import dash_table, dcc

from src.dash_app.tabs import macro_monitor_tab
from src.analytics.engines.macro_monitor_engine import MacroMonitorEngine


def test_build_cycle_map_scores_multiple_marks_style_cycles():
    idx = pd.date_range("2026-01-01", periods=4, freq="D")
    fci_df = pd.DataFrame(
        {
            "FCI": [-0.2, 0.0, 0.3, 0.8],
            "Short_Rates_Contrib": [0.0, 0.1, 0.2, 0.4],
            "Long_Rates_Contrib": [0.0, 0.0, 0.1, 0.2],
            "Credit_Contrib": [0.0, 0.2, 0.4, 0.7],
            "Equity_Contrib": [-0.4, -0.2, 0.0, 0.3],
            "FX_Contrib": [0.0, 0.1, 0.2, 0.4],
        },
        index=idx,
    )
    regime_df = pd.DataFrame(
        {
            "Recovery": [0.1, 0.1, 0.1, 0.1],
            "Expansion": [0.6, 0.5, 0.3, 0.2],
            "Slowdown": [0.2, 0.3, 0.5, 0.6],
            "Contraction": [0.1, 0.1, 0.1, 0.1],
            "Dominant_Regime": ["Expansion", "Expansion", "Slowdown", "Slowdown"],
        },
        index=idx,
    )
    ff_df = pd.DataFrame(
        {
            "Contract": ["FF1 Comdty", "FF2 Comdty", "FF3 Comdty"],
            "Implied Rate": [4.75, 4.60, 4.40],
        }
    )

    result = MacroMonitorEngine.build_cycle_map(fci_df, regime_df, ff_df)
    summary = result["summary"]
    history = result["history"]

    assert set(summary["Cycle"]) == {
        "Business Cycle",
        "Credit Cycle",
        "Liquidity Cycle",
        "Policy Cycle",
        "Valuation Cycle",
        "Risk Appetite Cycle",
        "Capital Markets Cycle",
    }
    assert summary.loc[summary["Cycle"] == "Credit Cycle", "Phase"].iloc[0] == "Tightening"
    assert summary.loc[summary["Cycle"] == "Policy Cycle", "Direction"].iloc[0] == "Easing"
    assert history.index.equals(idx)
    assert "Credit Cycle" in history.columns


def test_build_cycle_map_returns_empty_schema_without_inputs():
    result = MacroMonitorEngine.build_cycle_map(pd.DataFrame(), pd.DataFrame(), pd.DataFrame())

    assert result["summary"].empty
    assert list(result["summary"].columns) == [
        "Country",
        "Cycle",
        "Score",
        "Phase",
        "Direction",
        "Key Evidence",
        "Market Bias",
        "Confidence",
    ]
    assert result["history"].empty


def test_cycle_map_country_options_include_major_regions():
    options = MacroMonitorEngine.get_cycle_country_options()

    assert options[0] == {"label": "United States", "value": "US"}
    assert {"label": "China", "value": "CN"} in options
    assert {"label": "Eurozone", "value": "EZ"} in options
    assert {"label": "Hong Kong", "value": "HK"} in options


def test_get_cycle_map_data_passes_country_context_to_builder(monkeypatch):
    from src.analytics.engines import macro_monitor_engine as mme

    captured = {}

    def fake_build(fci_df, regime_df, ff_df=None, country_code="US", country_market_df=None):
        captured["country_code"] = country_code
        return {"summary": pd.DataFrame({"Cycle": ["Business Cycle"]}), "history": pd.DataFrame({"Business Cycle": [0.0]})}

    monkeypatch.setattr(MacroMonitorEngine, "_cached_cycle", {})
    monkeypatch.setattr(MacroMonitorEngine, "get_fci_data", lambda lookback_days: pd.DataFrame({"FCI": [0.0]}))
    monkeypatch.setattr(MacroMonitorEngine, "get_regime_probabilities", lambda lookback_days: pd.DataFrame({"Dominant_Regime": ["Expansion"]}))
    monkeypatch.setattr(MacroMonitorEngine, "fetch_fed_funds_futures", lambda: pd.DataFrame())
    monkeypatch.setattr(mme, "_load_close_history", lambda *a, **k: pd.DataFrame())
    monkeypatch.setattr(MacroMonitorEngine, "build_cycle_map", staticmethod(fake_build))

    MacroMonitorEngine.get_cycle_map_data(365, country_code="CN")

    assert captured["country_code"] == "CN"


def test_build_cycle_map_labels_non_us_policy_as_proxy_context():
    idx = pd.date_range("2026-01-01", periods=2, freq="D")
    fci_df = pd.DataFrame(
        {
            "FCI": [0.0, 0.1],
            "Short_Rates_Contrib": [0.0, 0.1],
            "Long_Rates_Contrib": [0.0, 0.1],
            "Credit_Contrib": [0.0, 0.1],
            "Equity_Contrib": [0.0, 0.1],
            "FX_Contrib": [0.0, 0.1],
        },
        index=idx,
    )
    regime_df = pd.DataFrame(
        {
            "Expansion": [0.6, 0.5],
            "Recovery": [0.1, 0.1],
            "Slowdown": [0.2, 0.3],
            "Contraction": [0.1, 0.1],
            "Dominant_Regime": ["Expansion", "Expansion"],
        },
        index=idx,
    )

    result = MacroMonitorEngine.build_cycle_map(fci_df, regime_df, pd.DataFrame(), country_code="CN")
    summary = result["summary"]

    assert (summary["Country"] == "China").all()
    policy_evidence = summary.loc[summary["Cycle"] == "Policy Cycle", "Key Evidence"].iloc[0]
    assert "China proxy" in policy_evidence


def test_macro_monitor_cycle_map_tab_renders_charts_and_table(monkeypatch):
    idx = pd.date_range("2026-01-01", periods=2, freq="D")
    summary = pd.DataFrame(
        [
            {
                "Cycle": "Credit Cycle",
                "Score": -1.2,
                "Phase": "Tightening",
                "Direction": "Tightening",
                "Key Evidence": "Credit FCI contribution +0.60",
                "Market Bias": "Risk-off headwind",
                "Confidence": "Medium",
            }
        ]
    )
    history = pd.DataFrame({"Credit Cycle": [-0.8, -1.2]}, index=idx)
    monkeypatch.setattr(
        macro_monitor_tab,
        "cached_get_cycle_map_data",
        lambda lookback_days=365, country_code="US": {"summary": summary, "history": history},
    )

    content = macro_monitor_tab.render_macro_monitor_content("tab-cycle-map", "US")
    tables = []
    stack = [content]
    while stack:
        node = stack.pop()
        if isinstance(node, dash_table.DataTable):
            tables.append(node)
        children = getattr(node, "children", None)
        if isinstance(children, (list, tuple)):
            stack.extend(children)
        elif children is not None and not isinstance(children, (str, bytes)):
            stack.append(children)

    assert "Howard Marks-Style Cycle Map" in content.children[0].children
    assert len(tables) == 1
    assert tables[0].data[0]["Cycle"] == "Credit Cycle"


def test_macro_monitor_cycle_map_tab_renders_country_selector(monkeypatch):
    stack = [macro_monitor_tab.layout]
    dropdowns = []
    while stack:
        component = stack.pop()
        if isinstance(component, dcc.Dropdown):
            dropdowns.append(component)
        children = getattr(component, "children", None)
        if isinstance(children, (list, tuple)):
            stack.extend(children)
        elif children is not None and not isinstance(children, str):
            stack.append(children)

    dropdown = next(item for item in dropdowns if item.id == "cycle-map-country")

    assert dropdown.value == "US"
    assert {"label": "China", "value": "CN"} in dropdown.options
