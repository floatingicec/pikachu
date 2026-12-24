"""Unit & live smoke tests for CB Policy Monitor, FOMC calendar, and cb_policy_tab."""

from __future__ import annotations

from datetime import date
import json
import subprocess
import sys

import pytest
from plotly.utils import PlotlyJSONEncoder

from src.core.economic_calendar import get_next_cb_meeting
from src.dash_app.tabs import cb_policy_tab
from src.risk.cb_policy_monitor import (
    build_fomc_path_comparison,
    compute_fomc_implied_probabilities,
)


def test_fomc_calendar_next_meeting_never_returns_expired_dec_09():
    """On 2026-12-13, the next official FOMC meeting must be 2027-01-27 (never 2026-12-09)."""
    assert get_next_cb_meeting("FOMC", as_of=date(2026, 12, 13)) == "2027-01-27"
    assert get_next_cb_meeting("FOMC", as_of=date(2026, 12, 9)) == "2026-12-09"
    assert get_next_cb_meeting("FOMC", as_of=date(2026, 12, 10)) == "2027-01-27"
    assert get_next_cb_meeting("FOMC", as_of=date(2027, 1, 27)) == "2027-01-27"
    assert get_next_cb_meeting("FOMC", as_of=date(2027, 1, 28)) == "2027-03-17"

    # Tab helper must also roll past dates forward to 2027-01-27
    assert cb_policy_tab._resolve_next_fomc_meeting("2026-12-09", as_of=date(2026, 12, 13)) == "2027-01-27"
    assert cb_policy_tab._resolve_next_fomc_meeting("", as_of=date(2026, 12, 13)) == "2027-01-27"


def _prob_sum(res: dict) -> float:
    return (
        res["cut_50bp_prob"]
        + res["cut_25bp_prob"]
        + res["hold_prob"]
        + res["hike_25bp_prob"]
        + res["hike_50bp_prob"]
    )


def test_cme_fedwatch_implied_probabilities_exact_cases():
    """Verify CME FedWatch math: exact hold, +25bp hike, 50/50 split cut, and late-month FF3 rule."""
    as_of = date(2026, 12, 13)
    meeting = "2027-01-27"

    # 1. Exact Hold (FF3 implied rate == current EFFR 4.14%)
    hold = compute_fomc_implied_probabilities(
        {"FF1": 95.86, "FF2": 95.86, "FF3": 95.86},
        current_effr=4.14,
        target_lower=4.00,
        target_upper=4.25,
        meeting_date=meeting,
        as_of=as_of,
    )
    assert hold["method"] == "cme_next_non_meeting_month"
    assert hold["contract_used"] == "FF3"
    assert hold["hold_prob"] == pytest.approx(100.0)
    assert hold["hike_25bp_prob"] == pytest.approx(0.0)
    assert hold["cut_25bp_prob"] == pytest.approx(0.0)
    assert _prob_sum(hold) == pytest.approx(100.0)

    # 2. Exact +25bp Hike (FF3 implied rate == 4.39%)
    hike = compute_fomc_implied_probabilities(
        {"FF1": 95.86, "FF2": 95.82, "FF3": 95.61},
        current_effr=4.14,
        target_lower=4.00,
        target_upper=4.25,
        meeting_date=meeting,
        as_of=as_of,
    )
    assert hike["hike_25bp_prob"] == pytest.approx(100.0)
    assert hike["hold_prob"] == pytest.approx(0.0)
    assert hike["priced_change_bps"] == pytest.approx(25.0)
    assert _prob_sum(hike) == pytest.approx(100.0)

    # 3. Exact 50/50 split 25bp Cut (FF3 implied rate == 4.015%, -12.5 bps)
    split_cut = compute_fomc_implied_probabilities(
        {"FF1": 95.86, "FF2": 95.88, "FF3": 95.985},
        current_effr=4.14,
        target_lower=4.00,
        target_upper=4.25,
        meeting_date=meeting,
        as_of=as_of,
    )
    assert split_cut["cut_25bp_prob"] == pytest.approx(50.0)
    assert split_cut["hold_prob"] == pytest.approx(50.0)
    assert split_cut["priced_change_bps"] == pytest.approx(-12.5)
    assert _prob_sum(split_cut) == pytest.approx(100.0)

    # 4. Live-like late-month Jan 27, 2027 using Feb 2027 (FF3=95.66 -> 4.34%, +20 bps -> 80% hike / 20% hold)
    live_like = compute_fomc_implied_probabilities(
        {"FF1": 95.9325, "FF2": 95.8350, "FF3": 95.6600, "FF4": 95.5850},
        current_effr=4.14,
        target_lower=4.00,
        target_upper=4.25,
        meeting_date=meeting,
        as_of=as_of,
    )
    assert live_like["contract_used"] == "FF3"
    assert live_like["implied_post_rate"] == pytest.approx(4.34)
    assert live_like["priced_change_bps"] == pytest.approx(20.0)
    assert live_like["hike_25bp_prob"] == pytest.approx(80.0)
    assert live_like["hold_prob"] == pytest.approx(20.0)
    assert _prob_sum(live_like) == pytest.approx(100.0)


def test_small_probability_not_misscaled_by_100():
    """0.5% probability must remain 0.5% and never be multiplied by 100 into 50%."""
    assert cb_policy_tab._normalize_prob_pct(0.5) == pytest.approx(0.5)
    assert cb_policy_tab._format_prob_label(0.5) == "0.5%"
    assert cb_policy_tab._normalize_prob_pct(1.0) == pytest.approx(1.0)
    assert cb_policy_tab._format_prob_label(1.0) == "1%"

    view = cb_policy_tab._build_fed_snapshot_view(
        {
            "current_rate": 4.14,
            "current_range": "4.00% - 4.25%",
            "next_meeting": "2027-01-27",
            "implied_post_rate": 4.1388,
            "priced_change_bps": -0.125,
            "contract_used": "FF3",
            "taylor_rule_estimate": 4.59,
            "gdp_nowcast": 4.3,
            "cut_50bp_prob": 0.0,
            "cut_25bp_prob": 0.5,
            "hold_prob": 99.5,
            "hike_25bp_prob": 0.0,
            "hike_50bp_prob": 0.0,
            "data_status": "VALID",
        }
    )
    serialized = json.dumps(view, cls=PlotlyJSONEncoder, allow_nan=False)
    assert "0.5%" in serialized
    assert "99.5%" in serialized
    assert '"50%"' not in serialized


def test_cb_policy_tab_empty_monitor_fails_closed_zero_mock():
    """Empty/None monitor must fail closed with warning Alerts and zero hardcoded benchmark numbers."""
    tree = cb_policy_tab._build_policy_view(None)
    serialized = json.dumps(tree, cls=PlotlyJSONEncoder, allow_nan=False)

    assert "No hardcoded benchmark or synthetic data was substituted" in serialized
    for stale in ("4.83%", "2026-09-28", "2026-12-09", "2026-11-05", "2026-09-20"):
        assert stale not in serialized, f"Stale/hardcoded token leaked into fail-closed view: {stale}"

    # Ensure removed fake benchmark helpers do not exist
    for removed in (
        "_benchmark_fed_snapshot",
        "_benchmark_breakevens",
        "_benchmark_real_yields",
        "_benchmark_yield_comparison",
        "_benchmark_divergence",
        "_build_nlp_timeline_fig",
    ):
        assert not hasattr(cb_policy_tab, removed), f"Removed fake helper still exists: {removed}"


def test_cb_policy_tab_live_market_rates_render_and_refresh_smoke():
    """Live end-to-end check in clean process: loads live FedWatch snapshot, path, and strict JSON."""
    code = r"""
import json, math
from plotly.utils import PlotlyJSONEncoder
from src.dash_app.tabs import cb_policy_tab

monitor = cb_policy_tab.cached_fetch_all()
snap = monitor.get_fed_snapshot()
assert snap.get("data_status") in {"VALID", "DEGRADED"}, snap
assert snap.get("next_meeting") == "2027-01-27", snap
assert math.isfinite(float(snap["current_rate"]))
prob_sum = sum(float(snap[k]) for k in ("cut_50bp_prob", "cut_25bp_prob", "hold_prob", "hike_25bp_prob", "hike_50bp_prob"))
assert abs(prob_sum - 100.0) < 0.05, prob_sum

mkt_tree = cb_policy_tab.render_cb_tab("cb-tab-market")
mkt_json = json.dumps(mkt_tree, cls=PlotlyJSONEncoder, allow_nan=False)
for stale in ("4.83%", "Last updated: 2026-09-28", "Next FOMC (2026-12-09)", "Institutional Consensus / CME FedWatch Benchmark"):
    assert stale not in mkt_json, f"Stale benchmark token found in live render: {stale}"
assert "2027-01-27" in mkt_json
assert "Last updated: " + str(snap["last_updated"]) in mkt_json
assert "cb-fomc-path-graph" in mkt_json
assert "cb-curve-compare" in mkt_json

p_fig, f_fig, badges = cb_policy_tab.update_cb_curve_comparison(["1W", "1M", "3M"])
p_names = [t.name for t in p_fig.data]
f_names = [t.name for t in f_fig.data]
assert any("1W Ago" in n for n in p_names) and any("1M Ago" in n for n in p_names) and any("3M Ago" in n for n in p_names), p_names
assert any("1W Ago" in n for n in f_names) and any("1M Ago" in n for n in f_names) and any("3M Ago" in n for n in f_names), f_names
assert len(badges) == 3
json.dumps(p_fig.to_plotly_json(), allow_nan=False)
json.dumps(f_fig.to_plotly_json(), allow_nan=False)

p_none, f_none, badges_none = cb_policy_tab.update_cb_curve_comparison([])
assert len(badges_none) == 0
assert not any("Ago" in t.name for t in p_none.data)

refreshed = cb_policy_tab.fetch_cb_policy(1)
ref_json = json.dumps(refreshed, cls=PlotlyJSONEncoder, allow_nan=False)
assert "2027-01-27" in ref_json

print("LIVE_CB_OK=" + json.dumps({
    k: snap.get(k) for k in (
        "current_rate", "current_range", "next_meeting", "contract_used",
        "implied_post_rate", "priced_change_bps",
        "cut_50bp_prob", "cut_25bp_prob", "hold_prob", "hike_25bp_prob", "hike_50bp_prob",
        "taylor_rule_estimate", "last_updated", "data_status",
    )
}))
"""
    proc = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        timeout=90,
        check=False,
    )
    assert proc.returncode == 0, f"Live CB tab smoke failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    assert "LIVE_CB_OK=" in proc.stdout


def test_fomc_path_comparison_calendar_aligned_across_1w_1m_3m():
    """Comparing Now vs 1W/1M/3M ago must align exact calendar FOMC meetings (rolling FF contracts automatically)."""
    import pandas as pd

    snaps = {
        "NOW": {
            "as_of_date": "2026-12-16",
            "effr": 4.14,
            "target_lower": 4.00,
            "target_upper": 4.25,
            # On Dec 16: FF1=Dec26, FF2=Jan27, FF3=Feb27 (post-Jan27 FOMC -> 4.35%), FF4=Mar27, FF5=Apr27
            "ff_curve": {"FF1 Comdty": 95.90, "FF2 Comdty": 95.80, "FF3 Comdty": 95.65, "FF4 Comdty": 95.55, "FF5 Comdty": 95.45},
        },
        "1M": {
            "as_of_date": "2026-11-16",
            "effr": 4.14,
            "target_lower": 4.00,
            "target_upper": 4.25,
            # On Nov 16: FF1=Nov26, FF2=Dec26, FF3=Jan27, FF4=Feb27 (post-Jan27 FOMC -> 4.05%!)
            "ff_curve": {"FF1 Comdty": 96.10, "FF2 Comdty": 96.05, "FF3 Comdty": 96.00, "FF4 Comdty": 95.95, "FF5 Comdty": 95.90},
        },
        "3M": {
            "as_of_date": "2026-09-16",
            "effr": 4.14,
            "target_lower": 4.00,
            "target_upper": 4.25,
            # On Sep 16: FF1=Sep26..FF6=Feb27 (post-Jan27 FOMC -> 3.80%!)
            "ff_curve": {
                "FF1 Comdty": 96.25, "FF2 Comdty": 96.25, "FF3 Comdty": 96.22,
                "FF4 Comdty": 96.20, "FF5 Comdty": 96.20, "FF6 Comdty": 96.20,
            },
        },
    }
    comp = build_fomc_path_comparison(meeting_dates=["2027-01-27"], offsets=("1W", "1M", "3M"), snapshots=snaps)
    assert comp["available"] is True
    assert comp["curves"]["NOW"]["meeting_rates"]["2027-01-27"] == pytest.approx(4.35)
    assert comp["curves"]["1M"]["meeting_rates"]["2027-01-27"] == pytest.approx(4.05)
    assert comp["curves"]["3M"]["meeting_rates"]["2027-01-27"] == pytest.approx(3.80)

    path_df = pd.DataFrame([{"meeting_date": "2027-01-27", "implied_post_rate": 4.35, "cumulative_bps": 21.0}])
    p_fig, f_fig, badges = cb_policy_tab._build_fomc_and_ff_figures(
        path_df, snaps["NOW"]["ff_curve"], 4.14, compare_offsets=["1M", "3M"], comparison=comp
    )
    assert len(badges) == 2
    assert any("1M Ago (2026-11-16)" == t.name for t in p_fig.data)
    assert any("3M Ago (2026-09-16)" == t.name for t in p_fig.data)
    assert any("1M Ago (2026-11-16)" == t.name for t in f_fig.data)
    assert any("3M Ago (2026-09-16)" == t.name for t in f_fig.data)
    json.dumps(p_fig.to_plotly_json(), allow_nan=False)
    json.dumps(f_fig.to_plotly_json(), allow_nan=False)


def test_global_cb_snapshots_2027_calendars_and_ois_date_guard():
    """Verify 2027 non-US CB calendars, stale OIS date guard, and live 9-CB snapshot table."""
    import pandas as pd
    from src.risk.cb_policy_monitor import _compute_non_us_ois_probs, get_global_cb_snapshots

    ref = date(2026, 12, 25)
    expected_2027 = {
        "ECB": "2027-02-04", "BOJ": "2027-01-22", "BOE": "2027-02-04", "BOC": "2027-01-27",
        "RBA": "2027-02-09", "BOK": "2027-01-14", "PBOC": "2027-01-20", "RBNZ": "2027-02-10",
    }
    for cb, exp in expected_2027.items():
        assert get_next_cb_meeting(cb, as_of=ref) == exp

    # Stale OIS quoted BEFORE a newer policy hike date must not emit misleading cut probabilities
    stale_wide = pd.DataFrame({"JYSOC Curncy": [1.4775]}, index=pd.to_datetime(["2026-12-16"]))
    stale_probs, stale_lbl = _compute_non_us_ois_probs(stale_wide, "JYSOC Curncy", 1.50, date(2026, 12, 18))
    assert stale_lbl is None and all(v is None for v in stale_probs.values())

    fresh_wide = pd.DataFrame({"BPSWSC Curncy": [4.10]}, index=pd.to_datetime(["2026-12-18"]))
    fresh_probs, fresh_lbl = _compute_non_us_ois_probs(fresh_wide, "BPSWSC Curncy", 4.00, date(2026, 12, 18))
    assert fresh_lbl == "BPSWSC" and fresh_probs["hike_25bp_prob"] == pytest.approx(40.0)
    assert fresh_probs["hold_prob"] == pytest.approx(60.0)

    df = get_global_cb_snapshots(as_of=ref, include_fed=True)
    by_cb = df.set_index("central_bank")
    assert {"FED", "ECB", "BOJ", "BOE", "BOC", "RBA", "BOK", "PBOC", "RBNZ"}.issubset(set(by_cb.index))
    assert float(by_cb.loc["BOJ", "current_rate"]) == pytest.approx(1.50)
    assert float(by_cb.loc["ECB", "current_rate"]) == pytest.approx(2.75)

    sec = cb_policy_tab._build_global_cb_snapshots_section(type("_M", (), {"get_global_cb_snapshots": lambda s: df})())
    payload = json.dumps(sec, cls=PlotlyJSONEncoder, allow_nan=False, ensure_ascii=False)
    assert "BOJ" in payload and "ECB" in payload and "2027-01-22" in payload
    for bench in ("SOFR", "EFFR", "SONIA", "TONAR", "CORRA", "SORA", "DR007"):
        assert bench in payload, f"Expected market benchmark {bench} in global CB table"
    # Verify date-aligned TONAR spread (Dec 17 1.228% vs Dec 17 1.25% = -2.2bp, not vs Dec 18 1.50%)
    assert abs(float(by_cb.loc["BOJ", "market_spread_bps"])) < 10.0

    from src.risk.cb_policy_monitor import fetch_global_ois_curves, fetch_policy_market_rates
    mkt_ts = fetch_policy_market_rates(days=90)
    assert not mkt_ts.empty and {"USD SOFR", "GBP SONIA", "EUR €STR", "JPY TONAR"}.issubset(set(mkt_ts.columns))
    chart = cb_policy_tab._build_policy_market_rates_chart(type("_M", (), {"get_policy_market_rates": lambda s: mkt_ts})())
    assert chart is not None
    json.dumps(chart.to_plotly_json(), cls=PlotlyJSONEncoder, allow_nan=False)

    ois_curves = fetch_global_ois_curves()
    for cb in ("FED", "ECB", "BOE", "BOJ", "RBA", "BOK", "PBOC", "RBNZ", "BOC", "MAS"):
        assert cb in ois_curves, f"Missing OIS curve for {cb}"
        assert ois_curves[cb]["ois_3m"] is not None and ois_curves[cb]["ois_1y"] is not None
    assert ois_curves["RBA"]["curve_label"] == "AONIA OIS"
    assert ois_curves["PBOC"]["curve_label"] == "7D-Repo OIS"
    assert ois_curves["BOK"]["curve_label"] == "KRW NDIRS"
    assert ois_curves["RBNZ"]["as_of_date"] >= "2026-12-01"
    for label in ("AONIA OIS", "7D-Repo OIS", "KRW NDIRS", "NZD 3M Swap", "SOFR OIS", "€STR OIS", "SORA OIS"):
        assert label in payload, f"Expected OIS curve label {label} in global CB table"
    ois_chart = cb_policy_tab._build_global_ois_curves_chart(
        type("_M", (), {"get_global_ois_curves": lambda s: ois_curves})()
    )
    assert ois_chart is not None
    ois_fig_json = ois_chart.figure.to_plotly_json()
    assert ois_fig_json["layout"]["xaxis"]["type"] == "linear"
    assert len(ois_fig_json["data"]) >= 10
    json.dumps(ois_fig_json, cls=PlotlyJSONEncoder, allow_nan=False)
