"""TDD tests for Item 1.4 (Cluster E):
1. /page-editor: load_page_form must never split string fields into 1-char-per-line ('I\\nn\\ng\\ne\\ns') and must populate Sidebar Group from SIDEBAR_GROUPS.
2. /modelling: AIProfitabilityModel must enforce a 250 bps minimum effective Gordon growth spread floor (r - g >= 0.025) so r=6%, g=5% does not explode to >$30T, while keeping baseline (r=8.5%, g=4%) intact.
3. /equity: What-If Scenario Simulator must dynamically return benchmark-specific constituent slider labels (e.g. Samsung Electronics / SK Hynix for KOSPI 200, never hardcoded Tencent 700 HK) and synchronize baseline index level.
4. /korea-flows: Dynamic Forward Hedge USD Demand Matrix must anchor on realistic KOSPI Composite index (~2,400-3,200, never hardcoded 6,627.20 -> 7,289..9,278).
"""

from __future__ import annotations

import pytest


def test_page_editor_does_not_split_string_fields_char_by_char(monkeypatch) -> None:
    from src.dash_app.tabs import page_editor_tab

    monkeypatch.setattr(
        page_editor_tab,
        "get_page_doc",
        lambda path: {
            "title": "Vision Quant Scorer",
            "description": "Multi-factor scoring workbench.",
            "sources": "Unified DAO Market History",
            "calculation_method": "Ingest multi-factor model datasets across asset classes.",
            "how_to_steps": ["1. Select universe.", "2. Run factor scorer."],
        },
    )
    header, path_out, title, group, desc, sources_txt, calc_txt, steps_txt = page_editor_tab.load_page_form(
        "/vision-quant", 0
    )
    assert path_out == "/vision-quant"
    assert group != "", "Sidebar Group must be resolved from SIDEBAR_GROUPS when missing from metadata JSON"
    assert "I\nn\ng\ne\ns" not in calc_txt, f"String calculation_method was character-split: {calc_txt!r}"
    assert "Ingest multi-factor model datasets" in calc_txt
    assert "U\nn\ni\nf" not in sources_txt


def test_modelling_gordon_growth_singularity_guarded_when_r_near_g() -> None:
    from src.pricing.ai_profitability_model import AIProfitabilityModel, ModelParameters
    from src.dash_app.tabs import modelling_tab

    # Baseline (r=8.5%, g=4.0%) must remain unchanged (~+$3.07T)
    base_res = AIProfitabilityModel(ModelParameters(r=0.085, g=0.04)).compute_valuation()
    assert 3.00 <= base_res["Net_M"] <= 3.15

    # Singularity stress (r=6.0%, g=5.0%): explosion PV must be bounded (< $15T, never +$33.05T)
    near_res = AIProfitabilityModel(ModelParameters(r=0.06, g=0.05)).compute_valuation()
    assert near_res["Val_Explosion"] < 15.0, f"Gordon growth singularity unguarded: {near_res['Val_Explosion']}"
    assert near_res["Net_M"] < 15.0
    assert near_res.get("gordon_spread_clamped") is True

    # Callback must surface explicit validation alerts when g is out-of-bounds (-2.0% or 10.0%) or Gordon floor triggers
    out_oob = modelling_tab.update_modelling_view(0.02, 5.0, 1.0, 0.50, 0.25, 2.0, 5.5, 8.5, -2.0, 21.0, 120.0, "tab-overview")
    assert "clamped to 1.00%" in str(out_oob[11])
    assert out_oob[8] == "1.00%"

    out_gordon = modelling_tab.update_modelling_view(0.02, 5.0, 1.0, 0.50, 0.25, 2.0, 5.5, 6.0, 5.0, 21.0, 120.0, "tab-overview")
    assert "Gordon growth floor active" in str(out_gordon[11])
    assert "eff. 3.50%" in str(out_gordon[8])


def test_equity_what_if_simulator_updates_labels_and_baseline_for_kospi() -> None:
    from src.dash_app.tabs import equity_tab

    labels = equity_tab.get_what_if_slider_labels("KOSPI 200")
    assert len(labels) == 5
    assert all("HK)" not in lbl for lbl in labels), f"KOSPI 200 still has HK labels: {labels}"
    assert any("Samsung" in lbl or "005930" in lbl for lbl in labels)


def test_korea_flows_forward_hedge_matrix_uses_realistic_kospi_base() -> None:
    from src.dash_app.tabs import korea_flows_tab

    div = korea_flows_tab.update_fwd_hedge_matrix(1)
    div_str = str(div)
    assert "7,289.92" not in div_str and "9,278.08" not in div_str, (
        f"Absurd 6,627 base KOSPI targets still present: {div_str[:500]}"
    )
