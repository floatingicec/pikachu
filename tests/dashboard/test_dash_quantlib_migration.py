import pandas as pd
import plotly.graph_objects as go

from src.dashboard.engines import quantlib_dash_engine as quantlib_service
from src.dash_app.tabs import quantlib_tab


def _component_ids(component):
    ids = set()
    stack = [component]
    while stack:
        current = stack.pop()
        cid = getattr(current, "id", None)
        if cid:
            ids.add(cid)
        children = getattr(current, "children", None)
        if children is None:
            continue
        if isinstance(children, (list, tuple)):
            stack.extend(children)
        else:
            stack.append(children)
    return ids


def test_quantlib_dash_layout_maps_streamlit_workflows():
    ids = _component_ids(quantlib_tab.layout())

    expected_ids = {
        "ql-store-vol-surface",
        "ql-curve-build-btn",
        "ql-curve-manual-table",
        "ql-fwd-scan-btn",
        "ql-opt-price-btn",
        "ql-vol-surface-btn",
        "ql-iv-solve-btn",
        "ql-xpair-scan-btn",
        "ql-roll-run-btn",
    }

    assert expected_ids <= ids


def test_build_curve_manual_uses_rates_engine(monkeypatch):
    def fake_build_curve(ccy, interp, data_source, rows):
        assert ccy == "HKD"
        assert rows[0]["tenor"] == "1M"
        return {
            "success": True,
            "status": "HKD curve built from manual input.",
            "status_kind": "success",
            "curve_df": pd.DataFrame([{"Tenor": "1M", "Zero Rate (%)": 4.2}]),
            "forward_df": pd.DataFrame(),
            "fig_primary": go.Figure(),
            "fig_secondary": go.Figure(),
        }

    monkeypatch.setattr(quantlib_tab.quantlib_service, "build_curve", fake_build_curve)

    out = quantlib_tab.run_curve_builder(
        1,
        "HKD",
        "Linear",
        "Manual Input",
        [{"tenor": "1M", "rate_pct": 4.2, "instrument": "Deposit"}],
    )

    assert len(out) == 5


def test_vol_surface_solver_and_store(monkeypatch):
    monkeypatch.setattr(
        quantlib_tab.quantlib_service,
        "fetch_vol_surface",
        lambda *args: {"available": True, "pair": "USDCNH", "tenor": "3M"},
    )
    monkeypatch.setattr(
        quantlib_tab.quantlib_service,
        "solve_implied_vol",
        lambda *args: {"success": True, "iv": 0.1234},
    )

    status, data = quantlib_tab.fetch_vol_surface(
        1,
        "USDCNH",
        "3M",
        7.25,
        "2026-10-20",
        5.25,
        2.5,
        ["include_10d"],
    )
    assert "built" in status.children.lower()
    assert data["available"] is True

    result = quantlib_tab.solve_implied_vol(
        1,
        0.1,
        7.25,
        7.3,
        "2026-10-20",
        "call",
        5.25,
    )
    assert "12.340%" in result.children


def test_cross_pair_and_roll_callbacks_use_real_engines(monkeypatch):
    monkeypatch.setattr(
        quantlib_tab.quantlib_service,
        "run_cross_pair_scan_backend",
        lambda pairs: {
            "success": True,
            "df": pd.DataFrame(
                [
                    {
                        "Pair": "USDCNH",
                        "Best Carry (%)": 1.2,
                        "Best Carry-to-Risk": 0.8,
                        "BUY Signals": "1M",
                    }
                ]
            ),
            "pairs_scanned": 1,
            "buy_count": 1,
            "best_carry_pair": "USDCNH",
            "best_carry_value": 1.2,
        },
    )

    xpair_out = quantlib_tab.run_cross_pair_callback(1, "USDCNH, USDHKD")
    assert len(xpair_out) == 3

    monkeypatch.setattr(
        quantlib_tab.quantlib_service,
        "run_roll_monitor_backend",
        lambda *args: {
            "success": True,
            "spot": 7.8,
            "quote_ccy": "CNH",
            "period_days": 7,
            "last_metrics": {
                "quoted_pts": 10.0,
                "realized_pts": 8.0,
                "diff_bps": 2.0,
                "roll_adv": 2.0,
            },
            "df_latest": pd.DataFrame(
                [{"Spot Date": "2026-01-01", "Maturity Date": "2026-01-08", "Diff (bps)": 2.0}]
            ),
            "df_complete": pd.DataFrame([{"Diff (bps)": 2.0}, {"Diff (bps)": -1.0}]),
            "multi": {
                "success": True,
                "df_multi": pd.DataFrame(
                    {"Tenor": ["1W"], "Quoted Prem (%)": [1.0], "Realized Prem (%)": [0.9], "Diff (bps)": [2.0]}
                ),
            },
        },
    )

    roll_out = quantlib_tab.run_roll_monitor(1, "USDCNH", "1W", "TN", 180)
    assert len(roll_out) == 5


def test_backend_service_owns_quantlib_logic_boundary():
    ui_source = quantlib_tab.__loader__.get_source(quantlib_tab.__name__)
    assert "ql_opt.van_opt" not in ui_source
    assert "create_vol_surface_from_market" not in ui_source
    assert "RatesCurveEngine()" not in ui_source
    assert hasattr(quantlib_service, "price_vanilla_option")
