import pandas as pd

from src.analytics.engines.trade_idea_funnel_engine import TradeIdeaFunnelEngine


def test_enrich_candidates_for_review_scores_and_sorts_pm_queue():
    candidates = pd.DataFrame(
        [
            {
                "Candidate": "EURUSD SHORT",
                "Asset Class": "FX",
                "Source": "FX Carry",
                "Expression": "Forward",
                "Priority": "Watch",
                "Evidence": "Carry -40 bps | Carry Z -0.4 | Forward Z -0.8",
            },
            {
                "Candidate": "USD 10Y RECEIVE",
                "Asset Class": "Rates",
                "Source": "Rates RV Engine",
                "Expression": "Outright",
                "Priority": "High",
                "Evidence": "USD 10Y at 4.2% (z=+2.4). Carry +3.2 bps confirms.",
            },
        ]
    )

    enriched = TradeIdeaFunnelEngine.enrich_candidates_for_review(candidates)

    assert enriched.iloc[0]["Candidate"] == "USD 10Y RECEIVE"
    assert enriched.iloc[0]["Decision Score"] > enriched.iloc[1]["Decision Score"]
    assert enriched.iloc[0]["PM Action"] == "Prioritize for scenario and risk review"
    assert enriched.iloc[1]["PM Action"] == "Review expression and backtest fit"
    assert "High priority" in enriched.iloc[0]["Rank Reason"]


def test_enrich_candidates_for_review_does_not_treat_plain_bps_as_zscore_dislocation():
    candidates = pd.DataFrame(
        [
            {
                "Candidate": "EURUSD SHORT",
                "Asset Class": "FX",
                "Source": "FX Carry",
                "Expression": "Forward",
                "Priority": "Watch",
                "Evidence": "Carry -40 bps | Carry Z -0.4 | Forward Z -0.8",
            }
        ]
    )

    enriched = TradeIdeaFunnelEngine.enrich_candidates_for_review(candidates)

    assert enriched.iloc[0]["Decision Score"] < 80
    assert "large dislocation" not in enriched.iloc[0]["Rank Reason"]


def test_enrich_candidates_for_review_preserves_empty_schema_with_review_columns():
    enriched = TradeIdeaFunnelEngine.enrich_candidates_for_review(pd.DataFrame())

    assert enriched.empty
    assert list(enriched.columns) == TradeIdeaFunnelEngine.REVIEW_COLUMNS


def test_candidate_to_backtest_prefill_maps_fx_carry_candidate_to_fx_validation():
    prefill = TradeIdeaFunnelEngine.candidate_to_backtest_prefill(
        {
            "Candidate": "USDJPY LONG",
            "Asset Class": "FX",
            "Source": "FX Carry",
            "Expression": "Forward",
            "Evidence": "Carry +125 bps | Carry Z +2.1 | Forward Z +0.3",
        }
    )

    assert prefill["bt_symbol"] == "USDJPY Curncy"
    assert prefill["bt_strategy"] == "momentum"
    assert prefill["bt_mode"] == "vectorized"
    assert prefill["bt_params"]["mom_period"] == 20
    assert "FX directional validation" in prefill["bt_validation_note"]


def test_candidate_to_backtest_prefill_maps_rates_candidate_to_rates_validation():
    prefill = TradeIdeaFunnelEngine.candidate_to_backtest_prefill(
        {
            "Candidate": "USD 10Y RECEIVE",
            "Asset Class": "Rates",
            "Source": "Rates RV Engine",
            "Expression": "Outright",
            "Evidence": "USD 10Y at 4.2% (z=+2.4).",
        }
    )

    assert prefill["bt_symbol"] == "USD 10Y"
    assert prefill["bt_strategy"] == "global_rates_pca"
    assert prefill["bt_params"]["z_window"] == 60
    assert "Rates validation" in prefill["bt_validation_note"]


def test_enrich_candidates_for_review_includes_validation_handoff_columns():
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

    enriched = TradeIdeaFunnelEngine.enrich_candidates_for_review(candidates)

    assert enriched.iloc[0]["Validation Target"] == "USDJPY Curncy"
    assert enriched.iloc[0]["Validation Strategy"] == "momentum"


def test_candidate_to_signal_prefill_maps_fx_carry_candidate_to_signal_config():
    signal = TradeIdeaFunnelEngine.candidate_to_signal_prefill(
        {
            "Candidate": "USDJPY LONG",
            "Asset Class": "FX",
            "Source": "FX Carry",
            "Expression": "Forward",
            "Evidence": "Carry +125 bps | Carry Z +2.1",
        }
    )

    assert signal["sig_name"] == "USDJPY_LONG_FX_Carry"
    assert signal["sig_target"] == "USDJPY Curncy"
    assert signal["sig_engine"] == "TermStructureCarry"
    assert signal["sig_params"]["rolling_window"] == 60
    assert signal["sig_params"]["z_threshold"] == 2.0
    assert "Carry +125 bps" in signal["sig_desc"]


def test_candidate_to_signal_prefill_maps_fx_vol_candidate_to_vol_signal_config():
    signal = TradeIdeaFunnelEngine.candidate_to_signal_prefill(
        {
            "Candidate": "EURUSD LONG",
            "Asset Class": "FX",
            "Source": "FX Vol Engine",
            "Expression": "Vol Risk Premium",
            "Evidence": "3M vol percentile 92",
        }
    )

    assert signal["sig_target"] == "EURUSD Curncy"
    assert signal["sig_engine"] == "VolatilityRiskPremium"
    assert signal["sig_params"]["z_threshold"] == 1.5


def test_enrich_candidates_for_review_includes_signal_tracking_columns():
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

    enriched = TradeIdeaFunnelEngine.enrich_candidates_for_review(candidates)

    assert enriched.iloc[0]["Signal Target"] == "USDJPY Curncy"
    assert enriched.iloc[0]["Signal Engine"] == "TermStructureCarry"


def test_candidate_to_action_pack_collects_pm_workflow_handoffs():
    pack = TradeIdeaFunnelEngine.candidate_to_action_pack(
        {
            "Candidate": "USDJPY LONG",
            "Asset Class": "FX",
            "Source": "FX Carry",
            "Expression": "Forward",
            "Priority": "High",
            "Evidence": "Carry +125 bps | Carry Z +2.1",
        }
    )

    assert pack["candidate"] == "USDJPY LONG"
    assert [action["route"] for action in pack["actions"]] == ["/scenario", "/backtest", "/signals"]
    assert pack["actions"][0]["payload"]["idea_direction"] == "LONG"
    assert pack["actions"][1]["payload"]["bt_symbol"] == "USDJPY Curncy"
    assert pack["actions"][2]["payload"]["sig_engine"] == "TermStructureCarry"


def test_candidate_to_action_pack_adds_round_trippable_prefill_hrefs():
    pack = TradeIdeaFunnelEngine.candidate_to_action_pack(
        {
            "Candidate": "USDJPY LONG",
            "Asset Class": "FX",
            "Source": "FX Carry",
            "Expression": "Forward",
            "Priority": "High",
            "Evidence": "Carry +125 bps | Carry Z +2.1",
        }
    )

    for action in pack["actions"]:
        assert action["href"].startswith(f"{action['route']}?prefill=")
        decoded = TradeIdeaFunnelEngine.decode_prefill_payload(action["href"].split("?", maxsplit=1)[1])
        assert decoded == action["payload"]


def test_decode_prefill_payload_returns_empty_dict_for_missing_or_bad_payload():
    assert TradeIdeaFunnelEngine.decode_prefill_payload(None) == {}
    assert TradeIdeaFunnelEngine.decode_prefill_payload("") == {}
    assert TradeIdeaFunnelEngine.decode_prefill_payload("?prefill=not-valid-json") == {}


def test_top_action_packs_uses_ranked_review_order_and_limit():
    candidates = pd.DataFrame(
        [
            {
                "Candidate": "EURUSD SHORT",
                "Asset Class": "FX",
                "Source": "FX Carry",
                "Expression": "Forward",
                "Priority": "Watch",
                "Evidence": "Carry -40 bps | Carry Z -0.4",
            },
            {
                "Candidate": "USDJPY LONG",
                "Asset Class": "FX",
                "Source": "FX Carry",
                "Expression": "Forward",
                "Priority": "High",
                "Evidence": "Carry +125 bps | Carry Z +2.1",
            },
        ]
    )

    packs = TradeIdeaFunnelEngine.top_action_packs(candidates, limit=1)

    assert len(packs) == 1
    assert packs[0]["candidate"] == "USDJPY LONG"
