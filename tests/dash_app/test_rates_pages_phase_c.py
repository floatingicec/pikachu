# -*- coding: utf-8 -*-
"""Wave 2 Phase C tests: Singapore, Interbank Liquidity, Bond Issuance Zero-Mock, and Rates Copilot Relays."""

from __future__ import annotations

import ast
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import dash
import pandas as pd
from plotly.utils import PlotlyJSONEncoder
import pytest

from src.core.copilot_commands import build_desk_page_command

REPO_ROOT = Path(__file__).resolve().parents[2]
SG_PATH = REPO_ROOT / "src" / "dash_app" / "tabs" / "singapore_rates_tab.py"
IL_PATH = REPO_ROOT / "src" / "dash_app" / "tabs" / "interbank_liquidity_tab.py"
BI_PATH = REPO_ROOT / "src" / "dash_app" / "tabs" / "bond_issuance_tab.py"
RATES_PATH = REPO_ROOT / "src" / "dash_app" / "tabs" / "rates_tab.py"
RRV_PATH = REPO_ROOT / "src" / "dash_app" / "tabs" / "rates_rv_scanner_tab.py"
CH_PATH = REPO_ROOT / "src" / "dash_app" / "tabs" / "curve_hub_tab.py"
CB_PATH = REPO_ROOT / "src" / "dash_app" / "tabs" / "cb_policy_tab.py"


def _dump(node) -> str:
    return json.dumps(node, cls=PlotlyJSONEncoder, ensure_ascii=False)


def _assert_funcs_max_50_lines(path: Path, names: tuple[str, ...], limit: int = 50) -> None:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found = {
        n.name: (n.end_lineno or n.lineno) - n.lineno + 1
        for n in ast.walk(tree)
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name in names
    }
    missing = [name for name in names if name not in found]
    assert not missing, f"Missing functions in {path.name}: {missing}"
    over = [f"{name}={lines}" for name, lines in found.items() if lines > limit]
    assert not over, f"Functions over {limit} lines in {path.name}: {over}"


def test_phase_c_new_functions_ast_max_50_lines() -> None:
    _assert_funcs_max_50_lines(
        SG_PATH,
        ("_build_sg_provenance_bar", "_add_unavailable_annotation", "_build_sg_workbench_legs", "stage_singapore_trade_idea"),
    )
    _assert_funcs_max_50_lines(IL_PATH, ("_render_singapore_redirect_card", "render_tab_content"))
    _assert_funcs_max_50_lines(
        BI_PATH,
        (
            "_resolve_live_fx_divisors",
            "_is_positive_finite",
            "_compute_overhang_frame",
            "_build_concession_section",
            "_build_currency_overhang_card",
            "stage_auction_concession",
        ),
    )
    _assert_funcs_max_50_lines(RATES_PATH, ("_resolve_rates_irs_currency", "apply_rates_copilot_command"))
    _assert_funcs_max_50_lines(RRV_PATH, ("apply_rates_rv_copilot_command",))
    _assert_funcs_max_50_lines(
        CH_PATH,
        ("_resolve_curve_key_option", "_normalize_curve_view_mode", "apply_curve_hub_copilot_command"),
    )
    _assert_funcs_max_50_lines(CB_PATH, ("_map_country_to_taylor_region", "apply_cb_policy_copilot_command"))


def test_singapore_rates_provenance_annotations_and_staging() -> None:
    from src.dash_app.tabs import singapore_rates_tab as sg

    fake_liq = {
        "as_of_date": "2026-12-29",
        "data_status": "DEGRADED",
        "unavailable_feeds": ["fx_swap_roll_wall", "mas_bill_pipeline"],
        "sora_on_pct": 2.45,
        "sora_1y_pct": 2.20,
        "composite_z": 0.15,
        "regime_label": "Neutral",
        "badge_color": "info",
        "delta_1d": -0.02,
        "delta_1d_text": "-0.02σ",
        "factors": [],
        "fx_swap_roll_wall": [],
        "mas_bill_pipeline": [],
    }
    root_s = _dump(sg.layout())
    assert "rates-provenance-bar" in root_s
    assert "sg-stage-trade-btn" in root_s
    assert "sg-stage-feedback" in root_s

    with patch.object(sg.SingaporeRatesEngine, "compute_sgd_liquidity_gauge", return_value=fake_liq):
        out = sg.update_singapore_rates_tab(None, "swaps", None, None)
    assert len(out) == 9
    _, liq_banner, _, _, _, _, _, fig3, fig4 = out
    assert "DEGRADED" in _dump(liq_banner)
    assert "UNAVAILABLE — MAS FX Swap Roll Wall" in fig3.layout.annotations[0].text
    assert "<br>" in fig3.layout.annotations[0].text
    assert fig3.layout.annotations[0].align == "center"
    assert "UNAVAILABLE — MAS Bill Issuance vs Maturity Pipeline" in fig4.layout.annotations[0].text
    assert "<br>" in fig4.layout.annotations[0].text
    assert fig4.layout.annotations[0].align == "center"
    assert len(fig3.data) == 0
    assert len(fig4.data) == 0

    with patch.object(sg, "stage_rates_trade_idea", return_value="STAGED_OK") as mock_stage:
        res = sg.stage_singapore_trade_idea(
            1, "RECEIVE", "SGD-OIS", "5Y", 2.15, 25000, "PAY", "USD-OIS", "5Y", 4.05, 25000, 25.0, 10.0, 3,
        )
    assert res == "STAGED_OK"
    assert mock_stage.call_count == 1
    assert mock_stage.call_args.kwargs["source_page"] == "/singapore-rates"
    assert mock_stage.call_args.kwargs["currency"] == "SGD"


def test_interbank_liquidity_redirect_and_router_alias() -> None:
    from src.dash_app import router
    from src.dash_app.tabs import interbank_liquidity_tab as il

    assert not hasattr(il, "_render_singapore_view")
    assert router.TAB_MAP.get("/india-rates") == "interbank_liquidity_tab"
    assert router.TAB_MAP.get("/interbank-liquidity") == "interbank_liquidity_tab"
    assert router.TAB_MAP.get("/singapore-rates") == "singapore_rates_tab"

    root_s = _dump(il.layout())
    assert "RBI & APAC" in root_s
    assert "/singapore-rates" in root_s
    assert "rates-provenance-bar" in root_s
    assert '"active_tab": "tab-india"' in root_s

    redir = _dump(il.render_tab_content("tab-singapore", 90, None))
    assert "/singapore-rates" in redir


def test_bond_issuance_zero_mock_and_live_fx_handling() -> None:
    from src.dash_app.tabs import bond_issuance_tab as bi

    for removed in ("_get_canonical_issuance_calendar", "_get_canonical_issuance_volume", "_USD_FX_DIVISOR"):
        assert not hasattr(bi, removed), f"Legacy mock helper still present: {removed}"

    with patch.object(bi, "_load_issuance_calendar", return_value=pd.DataFrame()):
        cal_empty = _dump(bi.fetch_calendar(1))
    assert "UNAVAILABLE" in cal_empty
    assert "US Treasury 2Y" not in cal_empty

    with patch.object(bi, "_load_issuance_volume", return_value=pd.DataFrame()):
        vol_empty = _dump(bi.fetch_volume(1))
    assert "UNAVAILABLE" in vol_empty
    assert "bonds.issuance.volume" in vol_empty

    fake_dao = SimpleNamespace(
        market=SimpleNamespace(
            latest_quotes=lambda **kw: SimpleNamespace(data={"EURUSD Curncy": 1.10, "USDKRW Curncy": 1350.0})
        )
    )
    divs, missing = bi._resolve_live_fx_divisors(["USD", "EUR", "KRW", "JPY"], data_access=fake_dao)
    assert divs["USD"] == pytest.approx(1.0)
    assert divs["EUR"] == pytest.approx(1.0 / 1.10)
    assert divs["KRW"] == pytest.approx(1350.0)
    assert "JPY" not in divs
    assert missing == ["JPY"]

    sample_cal = pd.DataFrame([
        {"issuer": "UST 10Y", "issue_date": "2026-10-15", "maturity_date": "2036-10-15", "amount": 10000.0, "coupon": 4.0, "currency": "USD", "rating": "AAA"},
        {"issuer": "JGB 10Y", "issue_date": "2026-10-01", "maturity_date": "2036-10-01", "amount": 27000.0, "coupon": 1.0, "currency": "JPY", "rating": "A+"},
    ])
    with patch.object(bi, "_load_issuance_calendar", return_value=sample_cal), \
         patch.object(bi, "_resolve_live_fx_divisors", return_value=({"USD": 1.0}, ["JPY"])):
        cal_live = _dump(bi.fetch_calendar(1))
    assert "DEGRADED" in cal_live
    assert "N/A (Live FX unavailable)" in cal_live
    assert "$26.3M" not in cal_live
    assert "bond-stage-btn" in cal_live
    assert "bond-calendar-table" in cal_live
    assert "bond-overhang-store" in cal_live

    with patch.object(bi, "stage_rates_trade_idea", return_value="BOND_STAGED") as mock_stage:
        res = bi.stage_auction_concession(1, {"structure": "USD Auction", "legs": "Pay USD", "dv01": 8000000.0, "currency": "USD"})
    assert res == "BOND_STAGED"
    assert mock_stage.call_args.kwargs["source_page"] == "/bond-issuance"

    priced = _dump(bi.calculate_bond_price(1, 100.0, 3.5, 4.0, "semiannual", "2021-11-22", "2031-11-20", "2026-11-21"))
    assert "97.7" in priced


def test_copilot_relay_consumers_and_route_mismatch_guards() -> None:
    from src.dash_app.tabs import cb_policy_tab as cb, curve_hub_tab as ch, rates_rv_scanner_tab as rrv, rates_tab as rt

    rates_cmd = build_desk_page_command("/rates", params={"currency": "eur"}, subtab="irs").model_dump()
    assert rt.apply_rates_copilot_command(rates_cmd, "/rates") == "tab-irs"
    assert rt.apply_rates_copilot_command(rates_cmd, "/rates-rv") is dash.no_update
    assert rt._resolve_rates_irs_currency(rates_cmd) == "EUR"
    irs_tree = rt.render_rates_content("tab-irs", copilot_cmd=rates_cmd)
    assert '"id": "irs-currency"' in _dump(irs_tree)
    assert '"value": "EUR"' in _dump(irs_tree)

    rrv_cmd = build_desk_page_command("/rates-rv", params={"currency": "krw", "model": "pca_2f", "xccy_pair": "USD/KRW"}).model_dump()
    assert rrv.apply_rates_rv_copilot_command(rrv_cmd, "/rates-rv") == ("KRW", "pca_2f", "USDKRW")
    assert rrv.apply_rates_rv_copilot_command(rrv_cmd, "/rates") == (dash.no_update, dash.no_update, dash.no_update)
    bad_rrv = {"target_route": "/rates-rv", "params": {"currency": "ZZZ", "model": "bogus", "xccy_pair": "NOPE"}}
    assert rrv.apply_rates_rv_copilot_command(bad_rrv, "/rates-rv") == (dash.no_update, dash.no_update, dash.no_update)

    ch_cmd = build_desk_page_command("/curve-hub", params={"curve_key": "USD_OIS", "view_mode": "forward"}, subtab="spreads").model_dump()
    opts = [{"label": "USD-OIS", "value": "USD-OIS"}, {"label": "SGD-OIS", "value": "SGD-OIS"}]
    assert ch.apply_curve_hub_copilot_command(ch_cmd, "/curve-hub", opts) == ("curve-hub-tab-spreads", "USD-OIS", "fwd1y")
    assert ch.apply_curve_hub_copilot_command(ch_cmd, "/curve-hub", []) == ("curve-hub-tab-spreads", "USD-OIS", "fwd1y")
    assert ch.apply_curve_hub_copilot_command(ch_cmd, "/rates", opts) == (dash.no_update, dash.no_update, dash.no_update)
    assert "allow_duplicate=True" in CH_PATH.read_text(encoding="utf-8")

    cb_cmd = build_desk_page_command("/cb-policy", params={"country": "KR"}, subtab="taylor").model_dump()
    assert cb.apply_cb_policy_copilot_command(cb_cmd, "/cb-policy") == "cb-tab-taylor"
    assert cb.apply_cb_policy_copilot_command(cb_cmd, "/rates") is dash.no_update
    assert cb._map_country_to_taylor_region("US") == "G7"
    assert cb._map_country_to_taylor_region("SG") == "Asia"
    assert cb._map_country_to_taylor_region("ZZ") == "ALL"
    taylor_tree = _dump(cb.render_cb_tab("cb-tab-taylor", copilot_cmd=cb_cmd))
    assert '"value": "Asia"' in taylor_tree
    assert cb.render_cb_tab("cb-tab-hawk-dove") is not None
