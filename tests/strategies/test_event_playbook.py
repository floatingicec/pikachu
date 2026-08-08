import datetime as dt

import pandas as pd

from src.strategies.event_playbook import EventPlaybook, EventRelease


def _build_playbook() -> EventPlaybook:
    return EventPlaybook()


def test_get_release_history_table_returns_display_ready_rows(monkeypatch):
    playbook = _build_playbook()
    releases = [
        EventRelease(
            event_name="US CPI MoM",
            release_date=dt.date(2026, 7, 1),
            actual_pit=0.3,
            actual_revised=0.31,
            survey=0.2,
            whisper=0.25,
            preliminary_revision=0.02,
            final_revision=0.01,
            surprise=0.1,
            surprise_pct=50.0,
            bucket="BEAT",
        )
    ]
    monkeypatch.setattr(playbook, "get_releases", lambda event_name, lookback_years: releases)

    df = playbook.get_release_history_table("US CPI MoM", lookback_years=3)

    assert not df.empty
    assert "release_id" in df.columns
    assert df.iloc[0]["Bucket"] == "BEAT"
    assert df.iloc[0]["Initial Print (PIT)"] == 0.3


def test_get_release_detail_returns_reaction_path(monkeypatch):
    playbook = _build_playbook()
    releases = [
        EventRelease(
            event_name="US CPI MoM",
            release_date=dt.date(2026, 7, 1),
            actual_pit=0.3,
            actual_revised=0.31,
            survey=0.2,
            whisper=None,
            preliminary_revision=None,
            final_revision=None,
            surprise=0.1,
            surprise_pct=50.0,
            bucket="BEAT",
        )
    ]
    prices = pd.Series(
        [99.0, 100.0, 101.0, 103.0],
        index=pd.to_datetime(["2026-06-30", "2026-07-01", "2026-07-02", "2026-07-06"]),
        dtype=float,
    )
    monkeypatch.setattr(playbook, "get_releases", lambda event_name, lookback_years: releases)
    monkeypatch.setattr(playbook, "_fetch_asset_prices", lambda ticker, lookback_years: prices)

    detail = playbook.get_release_detail(
        "US CPI MoM",
        "USDCNH",
        dt.date(2026, 7, 1),
        lookback_years=3,
        horizons=[-1, 0, 1],
    )

    assert detail is not None
    assert detail.release_price == 100.0
    assert round(detail.t_minus_1_return, 3) == -1.0
    assert round(detail.t_plus_1_return, 3) == 1.0
    assert list(detail.reaction_path.index) == [-1, 0, 1]


def test_get_release_detail_uses_yield_change_for_rates(monkeypatch):
    playbook = _build_playbook()
    releases = [
        EventRelease(
            event_name="US CPI MoM",
            release_date=dt.date(2026, 7, 1),
            actual_pit=0.3,
            actual_revised=0.31,
            survey=0.2,
            surprise=0.1,
            surprise_pct=50.0,
            bucket="BEAT",
        )
    ]
    prices = pd.Series(
        [4.20, 4.25, 4.30],
        index=pd.to_datetime(["2026-06-30", "2026-07-01", "2026-07-02"]),
        dtype=float,
    )
    monkeypatch.setattr(playbook, "get_releases", lambda event_name, lookback_years: releases)
    monkeypatch.setattr(playbook, "_fetch_asset_prices", lambda ticker, lookback_years: prices)

    detail = playbook.get_release_detail(
        "US CPI MoM",
        "US 10Y",
        dt.date(2026, 7, 1),
        lookback_years=3,
        horizons=[-1, 0, 1],
    )

    assert detail is not None
    assert detail.metric_unit == "bps"
    assert round(detail.t_minus_1_return, 3) == -5.0
    assert round(detail.t_plus_1_return, 3) == 5.0


def test_playbook_summary_includes_metric_unit_for_rates_and_fx(monkeypatch):
    playbook = _build_playbook()

    def fake_run_playbook(event_name, assets, lookback_years):
        return [
            playbook.analyze_reaction(event_name, asset, lookback_years) for asset in assets
        ]

    releases = [
        EventRelease(
            event_name="US CPI MoM",
            release_date=dt.date(2026, 7, 1),
            actual_pit=0.3,
            actual_revised=0.31,
            survey=0.2,
            surprise=0.1,
            surprise_pct=50.0,
            bucket="BEAT",
        )
    ]
    fx_prices = pd.Series([99.0, 100.0, 101.0], index=pd.to_datetime(["2026-06-30", "2026-07-01", "2026-07-02"]), dtype=float)
    rate_prices = pd.Series([4.20, 4.25, 4.30], index=pd.to_datetime(["2026-06-30", "2026-07-01", "2026-07-02"]), dtype=float)
    monkeypatch.setattr(playbook, "get_releases", lambda event_name, lookback_years: releases)
    monkeypatch.setattr(
        playbook,
        "_fetch_asset_prices",
        lambda ticker, lookback_years: rate_prices if ticker == "USGG10YR Index" else fx_prices,
    )

    df = playbook.get_playbook_summary("US CPI MoM", assets=["USDCNH", "US 10Y"], lookback_years=3)

    assert set(df["Move Unit"]) == {"%", "bps"}
