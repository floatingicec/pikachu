# -*- coding: utf-8 -*-
"""Unit tests for Unified-DAO-routed Korea Customs 10D/20D/Monthly ingestion and UI rendering."""
from __future__ import annotations

from datetime import date
from types import SimpleNamespace
from unittest.mock import MagicMock

import pandas as pd
import pytest

from src.dash_app.components.korea_flows_pit import (
    build_pit_availability_matrix,
    build_pit_flow_bridge_figure,
    compute_dynamic_freshness_badges,
)
from src.dash_app.tabs.korea_flows_views import _extract_post_bop_flash_cards
from src.data.korea_flows import bop


def _mock_dao_customs_frame() -> pd.DataFrame:
    idx = pd.to_datetime(["2026-10-31", "2026-11-30", "2026-12-31"])
    return pd.DataFrame(
        {
            "KOEXTOT Index": [115375.457, 121673.763, float("nan")],
            "KOIMTOT Index": [72747.973, 73023.538, float("nan")],
            "KOTRBAL Index": [42627.0, 48650.0, float("nan")],
            "KOTVESEM Index": [56438.0, 62977.0, float("nan")],
            "KOTBEXP Index": [61688.0, 77414.0, 78858.0],
            "KOTBIMP Index": [47104.0, 50272.0, 50098.0],
            "KOTBBAL Index": [14584.0, 27142.0, 28760.0],
            "KOEXDTOT Index": [26138467.0, 33439700.0, 37667937.0],
            "KOIMDTOT Index": [22310958.0, 24597869.0, 26539122.0],
            "KOEXDSEM Index": [12194383.0, 16629075.0, 18122652.0],
        },
        index=idx,
    )


def test_bop_has_zero_direct_xbbg_or_blpapi_imports() -> None:
    import inspect

    src = inspect.getsource(bop)
    assert "import xbbg" not in src
    assert "from xbbg" not in src
    assert "import blpapi" not in src
    assert "data_access.market.ensure_history" in src
    assert "from src.data import unified_dao" in src


def test_fetch_customs_trade_via_dao_remaps_dates_units_and_enforces_pit() -> None:
    captured: dict = {}

    def _fake_ensure_history(*, symbols, start, end, fields, allow_ingest, force_refresh):
        captured["symbols"] = tuple(symbols)
        captured["start"] = start
        captured["end"] = end
        captured["allow_ingest"] = allow_ingest
        return SimpleNamespace(data=_mock_dao_customs_frame())

    fake_dao = SimpleNamespace(market=SimpleNamespace(ensure_history=_fake_ensure_history))

    flash_df, monthly_df = bop.fetch_customs_trade_via_dao(
        start_date="2026-10-01",
        end_date="2026-12-22",
        allow_ingest=False,
        data_access=fake_dao,
    )
    assert captured["end"] == date(2026, 12, 31)
    assert captured["allow_ingest"] is False
    assert "KOEXTOT Index" in captured["symbols"]
    assert "KOTBEXP Index" in captured["symbols"]
    assert "KOEXDTOT Index" in captured["symbols"]

    # Monthly table has Oct & Nov (no future Dec M)
    assert list(monthly_df["report_date"]) == ["2026-10-31", "2026-11-30"]
    nov_m = monthly_df.loc[monthly_df["report_date"] == "2026-11-30"].iloc[0]
    assert nov_m["total_export_usd_mn"] == pytest.approx(121673.8)
    assert nov_m["trade_balance_usd_mn"] == pytest.approx(48650.0)

    # Flash table includes Dec 10D (scaled from Thou USD -> Mio USD) and Dec 20D
    by_rd = flash_df.set_index("report_date")
    assert "2026-12-10" in by_rd.index
    assert by_rd.loc["2026-12-10", "period_type"] == "10D"
    assert by_rd.loc["2026-12-10", "total_export_usd_mn"] == pytest.approx(37667.9)
    assert by_rd.loc["2026-12-10", "semiconductor_usd_mn"] == pytest.approx(18122.7)
    assert by_rd.loc["2026-12-10", "trade_balance_usd_mn"] == pytest.approx(11128.8)

    assert "2026-12-20" in by_rd.index
    assert by_rd.loc["2026-12-20", "period_type"] == "20D"
    assert by_rd.loc["2026-12-20", "total_export_usd_mn"] == pytest.approx(78858.0)
    assert by_rd.loc["2026-12-20", "trade_balance_usd_mn"] == pytest.approx(28760.0)
    assert "2026-12-31" not in by_rd.index

    # Strict PIT clamp: as of Dec 15, Dec 20D must NOT appear
    flash_pit, _ = bop.fetch_customs_trade_via_dao(
        start_date="2026-10-01",
        end_date="2026-12-15",
        data_access=fake_dao,
    )
    assert "2026-12-10" in set(flash_pit["report_date"])
    assert "2026-12-20" not in set(flash_pit["report_date"])


def test_post_bop_flash_cards_and_pit_badge_surface_20d_when_month_incomplete() -> None:
    flash_df = pd.DataFrame([
        {"report_date": "2026-11-30", "period": "11/30/2026", "period_type": "M", "total_export_usd_mn": 121673.8, "semiconductor_usd_mn": 62977.0, "total_import_usd_mn": 73023.5, "trade_balance_usd_mn": 48650.0},
        {"report_date": "2026-12-10", "period": "12/10/2026", "period_type": "10D", "total_export_usd_mn": 37667.9, "semiconductor_usd_mn": 18122.7, "total_import_usd_mn": 26539.1, "trade_balance_usd_mn": 11128.8},
        {"report_date": "2026-12-20", "period": "12/20/2026", "period_type": "20D", "total_export_usd_mn": 78858.0, "semiconductor_usd_mn": float("nan"), "total_import_usd_mn": 50098.0, "trade_balance_usd_mn": 28760.0},
    ])
    flash_df["report_date"] = pd.to_datetime(flash_df["report_date"])

    cards = _extract_post_bop_flash_cards(flash_df, pd.Timestamp("2026-11-01"))
    assert cards[0][0] == "Nov 2026 Customs Bal"
    assert cards[0][1] == "+$48.65B"
    assert cards[0][4] == "FLASH"

    assert cards[1][0] == "Dec 2026 (20D) Customs"
    assert cards[1][1] == "+$28.76B"
    assert "Exp $78.86B / Imp $50.10B" in cards[1][2]
    assert cards[1][4] == "20D FLASH"

    hist_df = pd.DataFrame([
        {"report_date": pd.Timestamp("2026-10-31"), "total_export_usd_mn": 115410.0, "total_import_usd_mn": 72764.8, "trade_balance_usd_mn": 42645.2},
        {"report_date": pd.Timestamp("2026-11-30"), "total_export_usd_mn": 121673.8, "total_import_usd_mn": 73023.5, "trade_balance_usd_mn": 48650.0},
    ])
    badges = compute_dynamic_freshness_badges({"customs_flash": flash_df, "customs_hist": hist_df}, as_of=None)
    assert ("Customs: 2026-12 20D", "flash") in badges

    mat = build_pit_availability_matrix({"customs_flash": flash_df, "customs_hist": hist_df}, as_of=None)
    assert len(mat) == 11
    by_p = mat.set_index("pillar")
    assert by_p.loc["Customs Trade Balance", "latest_num"] == pytest.approx(48.65)
    assert "20D: +$28.8B" in str(by_p.loc["Customs Trade Balance", "latest_display"])
    assert "12/20 20D" in str(by_p.loc["Customs Trade Balance", "data_thru"])
    assert "10D: +$18.1B" in str(by_p.loc["Semiconductor Exports", "latest_display"])

    # PIT bridge includes hatched 20D bar for Dec
    bpm6 = pd.DataFrame(
        {"ca": [61457.5, 50359.0], "fdi_net": [4910.3, 1662.1], "pi_asset": [16626.1, 16895.1], "pi_liab": [-13809.4, -17396.9]},
        index=pd.to_datetime(["2026-09-30", "2026-10-31"]),
    )
    fig = build_pit_flow_bridge_figure(bpm6, flash_df, pd.DataFrame(), pd.DataFrame(), pd.DataFrame(), pd.DataFrame(), as_of=None)
    names = {tr.name for tr in fig.data}
    assert "Customs Flash Trade (USD Bn)" in names
    assert "Customs 20D Flash (USD Bn)" in names


def test_derive_customs_levels_from_yoy_forward_backward_and_pit() -> None:
    """Verify automatic YoY% -> USD level derivation for 20D/10D exports, imports & semiconductors."""
    # 1. Pure forward + backward helper check
    derived = bop.derive_customs_levels_from_yoy(
        known_levels={(2026, 12): 39279.0},
        yoy_pct={(2026, 12): 237.3, (2027, 12): 20.0},
    )
    assert derived[(2025, 12)] == pytest.approx(11645.1)  # 39279 / 3.373
    assert derived[(2027, 12)] == pytest.approx(47134.8)  # 39279 * 1.20

    # 2. End-to-end fetch_customs_trade_via_dao:
    #    - 2027-01 20D total exports/imports missing direct KOTBEXP/KOTBIMP -> derived via KOTBEXPY/KOTBIMPY
    #    - 2027-01 20D semiconductors derived via KOTBSEMY + 2026-01 anchor (10730.0)
    #    - 2027-01 10D total exports/imports/semis derived via KOEXDTOY/KOIMDTOY/KOEXDSEY + 2026-01 10D actuals
    idx = pd.to_datetime(["2026-01-31", "2027-01-31"])
    df_stub = pd.DataFrame(
        {
            "KOTBEXP Index": [36329.0, float("nan")],
            "KOTBIMP Index": [36972.0, float("nan")],
            "KOTBEXPY Index": [float("nan"), 25.0],
            "KOTBIMPY Index": [float("nan"), 10.0],
            "KOTBSEMY Index": [70.2, 50.0],
            "KOEXDTOT Index": [15572400.0, float("nan")],
            "KOIMDTOT Index": [18357400.0, float("nan")],
            "KOEXDSEM Index": [4636500.0, float("nan")],
            "KOEXDTOY Index": [float("nan"), 20.0],
            "KOIMDTOY Index": [float("nan"), 10.0],
            "KOEXDSEY Index": [float("nan"), 40.0],
        },
        index=idx,
    )
    fake_dao = SimpleNamespace(
        market=SimpleNamespace(
            ensure_history=lambda **kw: SimpleNamespace(data=df_stub)
        )
    )

    flash_df, _ = bop.fetch_customs_trade_via_dao(
        start_date="2026-01-01",
        end_date="2027-01-25",
        data_access=fake_dao,
        existing_20d_semi_anchors={(2026, 1): 10730.0},
        use_builtin_20d_semi_anchors=False,
    )
    by_rd = flash_df.set_index("report_date")

    # 2027-01-10 derived from 2026-01-10 * (1 + YoY/100)
    assert by_rd.loc["2027-01-10", "total_export_usd_mn"] == pytest.approx(round(15572.4 * 1.20, 1))
    assert by_rd.loc["2027-01-10", "total_import_usd_mn"] == pytest.approx(round(18357.4 * 1.10, 1))
    assert by_rd.loc["2027-01-10", "semiconductor_usd_mn"] == pytest.approx(round(4636.5 * 1.40, 1))

    # 2027-01-20 derived from 2026-01-20 * (1 + YoY/100)
    assert by_rd.loc["2027-01-20", "total_export_usd_mn"] == pytest.approx(round(36329.0 * 1.25, 1))
    assert by_rd.loc["2027-01-20", "total_import_usd_mn"] == pytest.approx(round(36972.0 * 1.10, 1))
    assert by_rd.loc["2027-01-20", "semiconductor_usd_mn"] == pytest.approx(round(10730.0 * 1.50, 1))
    assert by_rd.loc["2027-01-20", "trade_balance_usd_mn"] == pytest.approx(
        round(round(36329.0 * 1.25, 1) - round(36972.0 * 1.10, 1), 1)
    )

    # Strict PIT guard: as of 2027-01-15, 2027-01-10 appears while 2027-01-20 is excluded
    flash_pit, _ = bop.fetch_customs_trade_via_dao(
        start_date="2026-01-01",
        end_date="2027-01-15",
        data_access=fake_dao,
        existing_20d_semi_anchors={(2026, 1): 10730.0},
        use_builtin_20d_semi_anchors=False,
    )
    assert "2027-01-10" in set(flash_pit["report_date"])
    assert "2027-01-20" not in set(flash_pit["report_date"])

