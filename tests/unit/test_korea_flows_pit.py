# -*- coding: utf-8 -*-
"""Unit tests for Point-in-Time (PIT) Korea FX Flow Trend & Data-Availability module."""
from __future__ import annotations

import shutil
from datetime import date
from pathlib import Path
from typing import Any

try:
    import dash_ag_grid as dag
except ImportError:  # pragma: no cover - optional package in base env
    dag = None
import dash_bootstrap_components as dbc
import duckdb
import numpy as np
import pandas as pd
import plotly.graph_objects as go
import pytest
from dash import dash_table, dcc, html

from src.dash_app.components.korea_flows_pit import (
    build_as_of_options,
    build_industrial_trade_trend_figure,
    build_pit_availability_matrix,
    build_pit_flow_bridge_figure,
    build_pit_trend_panel,
    classify_flow_trend,
    compute_dynamic_freshness_badges,
    slice_as_of,
)

REQUIRED_MATRIX_COLS = [
    "pillar",
    "frequency",
    "vintage",
    "data_thru",
    "lag_days",
    "latest_display",
    "delta_display",
    "trend_3m_display",
    "trend_12m_or_z_display",
    "trend_signal",
    "trend_color",
    "latest_num",
]


def _make_sample_datasets(include_post_sep: bool = True) -> dict[str, pd.DataFrame]:
    """Build deterministic multi-frequency Korea FX flow datasets in repo schema units."""
    bop_dates = pd.date_range("2025-10-31", "2026-09-30", freq="ME")
    n_bop = len(bop_dates)
    bpm6 = pd.DataFrame(
        {
            "ca": np.linspace(10_000.0, 60_000.0, n_bop),
            "goods": np.linspace(9_000.0, 52_000.0, n_bop),
            "fdi_net": np.full(n_bop, 3_000.0),
            "pi_asset": np.linspace(5_000.0, 12_000.0, n_bop),
            "pi_liab": np.linspace(2_000.0, 6_000.0, n_bop),
        },
        index=bop_dates,
    )
    bpm6.index.name = "report_date"

    hist_dates = pd.date_range("2025-10-31", "2026-09-30", freq="ME")
    customs_hist = pd.DataFrame(
        {
            "report_date": hist_dates,
            "total_export_usd_mn": np.linspace(60_000.0, 110_000.0, len(hist_dates)),
            "total_import_usd_mn": np.linspace(50_000.0, 68_000.0, len(hist_dates)),
            "trade_balance_usd_mn": np.linspace(10_000.0, 42_000.0, len(hist_dates)),
        }
    )

    flash_rows = [
        {"report_date": "2026-07-31", "period": "7/31/2026", "period_type": "M", "total_export_usd_mn": 95_000.0, "semiconductor_usd_mn": 40_000.0, "total_import_usd_mn": 65_000.0, "trade_balance_usd_mn": 30_000.0},
        {"report_date": "2026-08-31", "period": "8/31/2026", "period_type": "M", "total_export_usd_mn": 100_000.0, "semiconductor_usd_mn": 46_000.0, "total_import_usd_mn": 66_000.0, "trade_balance_usd_mn": 34_000.0},
        {"report_date": "2026-09-20", "period": "9/20/2026", "period_type": "20D", "total_export_usd_mn": 70_000.0, "semiconductor_usd_mn": 32_000.0, "total_import_usd_mn": 46_000.0, "trade_balance_usd_mn": 24_000.0},
        {"report_date": "2026-09-30", "period": "9/30/2026", "period_type": "M", "total_export_usd_mn": 110_000.0, "semiconductor_usd_mn": 55_000.0, "total_import_usd_mn": 68_000.0, "trade_balance_usd_mn": 42_000.0},
    ]
    if include_post_sep:
        flash_rows.extend(
            [
                {"report_date": "2026-10-10", "period": "10/10/2026", "period_type": "10D", "total_export_usd_mn": 26_000.0, "semiconductor_usd_mn": 12_000.0, "total_import_usd_mn": 22_000.0, "trade_balance_usd_mn": 4_000.0},
                {"report_date": "2026-10-31", "period": "10/31/2026", "period_type": "M", "total_export_usd_mn": 115_000.0, "semiconductor_usd_mn": 56_000.0, "total_import_usd_mn": 72_000.0, "trade_balance_usd_mn": 43_000.0},
                {"report_date": "2026-11-30", "period": "11/30/2026", "period_type": "M", "total_export_usd_mn": 121_000.0, "semiconductor_usd_mn": 62_000.0, "total_import_usd_mn": 73_000.0, "trade_balance_usd_mn": 48_000.0},
            ]
        )
    customs_flash = pd.DataFrame(flash_rows)
    customs_flash["report_date"] = pd.to_datetime(customs_flash["report_date"])

    res_end = "2026-11-30" if include_post_sep else "2026-09-30"
    res_dates = pd.date_range("2025-10-31", res_end, freq="ME")
    reserves = pd.DataFrame(
        {
            "report_date": res_dates,
            "total_usd_mn": 410_000.0 + np.arange(len(res_dates)) * 1_500.0,
        }
    )

    dep_end = "2026-10-31" if include_post_sep else "2026-09-30"
    dep_dates = pd.date_range("2025-10-31", dep_end, freq="ME")
    fx_deposits = pd.DataFrame(
        {
            "report_date": dep_dates,
            "fx_deposits_krw_bn": 130_000.0 + np.arange(len(dep_dates)) * 1_200.0,
        }
    )

    iip_dates = pd.to_datetime(["2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"])
    iip = pd.DataFrame(
        {
            "report_date": iip_dates,
            "quarter": ["2025Q4", "2026Q1", "2026Q2", "2026Q3"],
            "net_iip_usd_mn": [900_000.0, 940_000.0, 980_000.0, 1_050_000.0],
        }
    )

    tot_end = "2026-10-31" if include_post_sep else "2026-09-30"
    tot_dates = pd.date_range("2025-10-31", tot_end, freq="ME")
    tot = pd.DataFrame(
        {
            "report_date": tot_dates,
            "net_barter_tot": np.linspace(92.0, 108.0, len(tot_dates)),
            "income_tot": np.linspace(105.0, 130.0, len(tot_dates)),
        }
    )

    fx_end = "2026-11-30" if include_post_sep else "2026-09-30"
    fx_dates = pd.date_range("2025-10-31", fx_end, freq="ME")
    usdkrw_m = pd.DataFrame(
        {
            "report_date": fx_dates,
            "usdkrw": np.linspace(1420.0, 1330.0, len(fx_dates)),
        }
    )

    daily_end = "2026-12-04" if include_post_sep else "2026-09-30"
    daily_dates = pd.bdate_range("2026-08-03", daily_end)
    krx_kospi = pd.DataFrame(
        {
            "trade_date": daily_dates,
            "flow_krw_bn": np.where(daily_dates <= "2026-09-30", -200.0, -350.0),
        }
    )
    krx_kosdaq = pd.DataFrame(
        {
            "date": daily_dates,
            "foreign_cash_krw": np.where(daily_dates <= "2026-09-30", -50.0, 70.0),
        }
    )
    seibro = pd.DataFrame(
        {
            "trade_date": daily_dates,
            "outbound_net_flow": np.where(daily_dates <= "2026-09-30", 120.0, 200.0),
        }
    )

    return {
        "bpm6": bpm6,
        "customs_hist": customs_hist,
        "customs_flash": customs_flash,
        "reserves": reserves,
        "fx_deposits": fx_deposits,
        "iip": iip,
        "tot": tot,
        "usdkrw_m": usdkrw_m,
        "krx_kospi": krx_kospi,
        "krx_kosdaq": krx_kosdaq,
        "seibro": seibro,
    }


def _trace_snapshot(fig: go.Figure) -> list[dict[str, Any]]:
    """Serialize trace names and x/y arrays for strict equality assertions."""
    snap = []
    for tr in fig.data:
        x_vals = [str(v) for v in list(tr.x)] if tr.x is not None else []
        y_vals = [
            None if (v is None or (isinstance(v, float) and np.isnan(v))) else round(float(v), 10)
            for v in list(tr.y)
        ] if tr.y is not None else []
        snap.append({"type": tr.type, "name": tr.name, "x": x_vals, "y": y_vals})
    return snap


def _walk_dash_tree(node: Any) -> list[Any]:
    """Collect all Dash components in a component tree."""
    if node is None or isinstance(node, (str, int, float, bool)):
        return []
    if isinstance(node, (list, tuple)):
        out: list[Any] = []
        for item in node:
            out.extend(_walk_dash_tree(item))
        return out
    out = [node]
    children = getattr(node, "children", None)
    if children is not None:
        out.extend(_walk_dash_tree(children))
    return out


# ---------------------------------------------------------------------------
# 1. slice_as_of
# ---------------------------------------------------------------------------


def test_slice_as_of_handles_none_and_empty() -> None:
    assert slice_as_of(None, "2026-09-30").empty
    assert slice_as_of(None, None).empty
    empty = pd.DataFrame(columns=["report_date", "val"])
    assert slice_as_of(empty, "2026-09-30").empty


def test_slice_as_of_datetime_index_intraday_and_non_mutation() -> None:
    idx = pd.to_datetime(["2026-09-29", "2026-09-30 16:45:00", "2026-10-01 00:00:00"], format="mixed")
    orig = pd.DataFrame({"val": [1.0, 2.0, 3.0]}, index=idx)
    snapshot = orig.copy(deep=True)

    sliced = slice_as_of(orig, date(2026, 9, 30))
    assert list(sliced["val"]) == [1.0, 2.0]
    sliced["extra"] = 99.0
    pd.testing.assert_frame_equal(orig, snapshot)

    unfiltered = slice_as_of(orig, None)
    assert len(unfiltered) == 3
    assert unfiltered is not orig

    # Mixed ISO date/datetime strings in a column also slice cleanly
    mixed_col = pd.DataFrame({"date": ["2026-09-29", "2026-09-30 16:45:00", "2026-10-01"], "v": [1, 2, 3]})
    assert list(slice_as_of(mixed_col, "2026-09-30")["v"]) == [1, 2]


def test_slice_as_of_autodetects_date_columns_and_explicit_col() -> None:
    for col in ("report_date", "date", "trade_date"):
        df = pd.DataFrame({col: ["2026-09-30", "2026-10-01"], "v": [10, 20]})
        out = slice_as_of(df, "2026-09-30")
        assert list(out["v"]) == [10]

    custom = pd.DataFrame({"obs_dt": ["2026-09-15", "2026-10-15"], "v": [5, 6]})
    assert list(slice_as_of(custom, "2026-09-30", date_col="obs_dt")["v"]) == [5]
    assert slice_as_of(custom, "2026-09-30", date_col="missing_col").empty
    # No known date col and non-DatetimeIndex -> fail closed (no leakage)
    assert slice_as_of(custom, "2026-09-30").empty


def test_slice_as_of_handles_tz_aware_timestamps() -> None:
    idx = pd.date_range("2026-09-29", periods=3, freq="D", tz="UTC")
    df = pd.DataFrame({"v": [1, 2, 3]}, index=idx)
    out = slice_as_of(df, "2026-09-30")
    assert list(out["v"]) == [1, 2]


# ---------------------------------------------------------------------------
# 2. build_as_of_options
# ---------------------------------------------------------------------------


def test_build_as_of_options_order_and_labels() -> None:
    idx = pd.to_datetime(["2026-07-31", "2026-08-31", "2026-09-30"])
    bpm6 = pd.DataFrame({"ca": [1.0, 2.0, 3.0]}, index=idx)

    opts = build_as_of_options(bpm6, max_live_date="2026-12-04")
    assert opts[0] == {"label": "Latest Live (All Released)", "value": "LATEST"}

    values = [o["value"] for o in opts[1:]]
    assert values == ["2026-11-30", "2026-10-31", "2026-09-30", "2026-08-31", "2026-07-31"]
    assert "Provisional / Flash" in opts[1]["label"] and "2026-11" in opts[1]["label"]
    assert "Provisional / Flash" in opts[2]["label"] and "2026-10" in opts[2]["label"]
    assert "Closed BoP" in opts[3]["label"] and "2026-09" in opts[3]["label"]


def test_build_as_of_options_empty_bpm6() -> None:
    opts = build_as_of_options(pd.DataFrame())
    assert opts == [{"label": "Latest Live (All Released)", "value": "LATEST"}]


# ---------------------------------------------------------------------------
# 3. compute_dynamic_freshness_badges
# ---------------------------------------------------------------------------


def test_compute_dynamic_freshness_badges_live_and_historical() -> None:
    ds = _make_sample_datasets(include_post_sep=True)

    live_badges = compute_dynamic_freshness_badges(ds, as_of=None)
    assert ("BoP: 2026-09", "final") in live_badges
    assert ("Customs: 2026-11 Flash", "flash") in live_badges
    assert ("Reserves: 2026-11", "final") in live_badges
    assert ("IIP: 2026Q3", "final") in live_badges
    assert ("Daily T+1: 2026-12-04", "live") in live_badges
    assert not any(lbl.startswith("AS-OF") for lbl, _ in live_badges)

    pit_badges = compute_dynamic_freshness_badges(ds, as_of="2026-09-30")
    assert pit_badges[0] == ("AS-OF 2026-09-30", "model")
    assert ("BoP: 2026-09", "final") in pit_badges
    assert ("Customs: 2026-09", "final") in pit_badges
    assert ("Reserves: 2026-09", "final") in pit_badges
    assert ("IIP: 2026Q3", "final") in pit_badges
    assert ("Daily T+1: 2026-09-30", "live") in pit_badges


def test_compute_dynamic_freshness_badges_empty_datasets() -> None:
    badges = compute_dynamic_freshness_badges({}, as_of="2026-09-30")
    assert badges == [
        ("AS-OF 2026-09-30", "model"),
        ("BoP: N/A", "secondary"),
        ("Customs: N/A", "secondary"),
        ("Reserves: N/A", "secondary"),
        ("IIP: N/A", "secondary"),
        ("Daily T+1: N/A", "secondary"),
    ]


# ---------------------------------------------------------------------------
# 4. classify_flow_trend (all 6 regimes)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("latest", "prev", "r3", "r12", "expected"),
    [
        (25.0, 20.0, 22.0, 15.0, ("▲ Accelerating +KRW", "#20c997")),
        (12.0, 10.0, 8.0, 15.0, ("▲ Accelerating +KRW", "#20c997")),
        (10.0, 15.0, 12.0, 18.0, ("↗ Modest +KRW", "#63e6be")),
        (5.0, 10.0, -2.0, 8.0, ("↗ Modest +KRW", "#63e6be")),
        (-25.0, -20.0, -22.0, -15.0, ("▼ Accelerating −KRW", "#fa5252")),
        (-12.0, -10.0, -8.0, -15.0, ("▼ Accelerating −KRW", "#fa5252")),
        (-10.0, -15.0, -12.0, -18.0, ("↘ Modest −KRW", "#ff922b")),
        (-5.0, -10.0, 2.0, -8.0, ("↘ Modest −KRW", "#ff922b")),
        (0.0, 1.0, 0.5, 0.2, ("↔ Neutral", "#8d96a8")),
        (5e-7, -5e-7, 1e-7, 0.0, ("↔ Neutral", "#8d96a8")),
        (0.002, -0.002, -0.001, 0.0, ("↔ Neutral", "#8d96a8")),
        (None, 1.0, 1.0, 1.0, ("— Unavailable", "#8d96a8")),
        (float("nan"), 1.0, 1.0, 1.0, ("— Unavailable", "#8d96a8")),
        (float("inf"), 1.0, 1.0, 1.0, ("— Unavailable", "#8d96a8")),
    ],
)
def test_classify_flow_trend_all_regimes(
    latest: float | None,
    prev: float | None,
    r3: float | None,
    r12: float | None,
    expected: tuple[str, str],
) -> None:
    assert classify_flow_trend(latest, prev, r3, r12) == expected


# ---------------------------------------------------------------------------
# 5. build_pit_availability_matrix & zero hardcoded future fallbacks
# ---------------------------------------------------------------------------


def test_build_pit_availability_matrix_pillars_signs_and_units() -> None:
    ds = _make_sample_datasets(include_post_sep=True)
    mat = build_pit_availability_matrix(ds, as_of="2026-12-04", usdkrw_spot=1400.0)

    assert list(mat.columns) == REQUIRED_MATRIX_COLS
    assert len(mat) == 11

    by_pillar = mat.set_index("pillar")
    assert by_pillar.loc["Current Account", "latest_num"] == pytest.approx(60.0)
    assert by_pillar.loc["Basic Balance", "latest_num"] == pytest.approx(57.0)
    # ca(60) - fdi(3) - pi_asset(12) + pi_liab(6) = 51.0
    assert by_pillar.loc["Broad Basic Balance", "latest_num"] == pytest.approx(51.0)
    assert by_pillar.loc["Resident PI Outflow", "latest_num"] == pytest.approx(-12.0)
    assert by_pillar.loc["Foreign PI Inflow", "latest_num"] == pytest.approx(6.0)
    assert by_pillar.loc["Customs Trade Balance", "latest_num"] == pytest.approx(48.0)
    assert by_pillar.loc["Customs Trade Balance", "vintage"] == "Flash"
    assert by_pillar.loc["Semiconductor Exports", "latest_num"] == pytest.approx(62.0)
    assert "%" in str(by_pillar.loc["Semiconductor Exports", "latest_display"])
    assert by_pillar.loc["FX Reserves", "latest_num"] == pytest.approx(1.5)
    assert by_pillar.loc["Onshore FX Deposits", "latest_num"] == pytest.approx(1.2)
    # Post-sep KRX combined daily = -350 + 70 = -280 KRW Bn/day -> 20D = -5600 / 1400 = -4.0 USD Bn
    assert by_pillar.loc["KRX Foreign Equity", "latest_num"] == pytest.approx(-4.0)
    # Post-sep SEIBRO outbound = +200 Mn/day -> FX sign -0.2 Bn/day -> 20D = -4.0 USD Bn
    assert by_pillar.loc["KSD SEIBRO Outbound", "latest_num"] == pytest.approx(-4.0)

    # Without spot FX, KRX falls back to KRW Tn (-5.6 Tn)
    mat_krw = build_pit_availability_matrix(ds, as_of="2026-12-04", usdkrw_spot=None).set_index("pillar")
    assert mat_krw.loc["KRX Foreign Equity", "latest_num"] == pytest.approx(-5.6)
    assert "T" in str(mat_krw.loc["KRX Foreign Equity", "latest_display"])


def test_zero_hardcoded_future_fallbacks_at_sep_cutoff() -> None:
    ds = _make_sample_datasets(include_post_sep=True)
    # Restrict customs_flash to Oct/Nov only so nothing exists <= 2026-09-30
    ds["customs_flash"] = ds["customs_flash"][ds["customs_flash"]["report_date"] >= "2026-10-01"].copy()

    mat = build_pit_availability_matrix(ds, as_of="2026-09-30", usdkrw_spot=1400.0).set_index("pillar")
    semi = mat.loc["Semiconductor Exports"]
    assert semi["data_thru"] == "N/A"
    assert semi["latest_display"] == "N/A"
    assert pd.isna(semi["latest_num"])
    assert semi["trend_signal"] == "— Unavailable"
    assert mat.loc["Customs Trade Balance", "data_thru"] == "2026-09"
    assert mat.loc["Customs Trade Balance", "vintage"] == "Official Final"

    # Bridge figure omits provisional shading beyond 2026-09
    fig = build_pit_flow_bridge_figure(
        ds["bpm6"], ds["customs_flash"], ds["krx_kospi"], ds["krx_kosdaq"], ds["seibro"], ds["usdkrw_m"],
        as_of="2026-09-30", usdkrw_spot=1400.0,
    )
    assert len(fig.layout.shapes) == 0


# ---------------------------------------------------------------------------
# 6. Strict PIT leakage invariance (+999_999.0 injected strictly after as_of)
# ---------------------------------------------------------------------------


def test_strict_pit_leakage_invariance() -> None:
    as_of = "2026-09-30"
    clean = _make_sample_datasets(include_post_sep=True)
    poisoned = {k: v.copy(deep=True) for k, v in clean.items()}

    # Inject +999_999.0 on dates strictly AFTER 2026-09-30 into EVERY dataset
    poisoned["bpm6"].loc[pd.Timestamp("2026-10-31")] = 999_999.0
    poisoned["customs_hist"] = pd.concat(
        [
            poisoned["customs_hist"],
            pd.DataFrame(
                [{"report_date": pd.Timestamp("2026-10-31"), "total_export_usd_mn": 999_999.0, "total_import_usd_mn": 999_999.0, "trade_balance_usd_mn": 999_999.0}]
            ),
        ],
        ignore_index=True,
    )
    for key, col in (
        ("customs_flash", "trade_balance_usd_mn"),
        ("customs_flash", "semiconductor_usd_mn"),
        ("customs_flash", "total_export_usd_mn"),
        ("reserves", "total_usd_mn"),
        ("fx_deposits", "fx_deposits_krw_bn"),
        ("tot", "net_barter_tot"),
        ("usdkrw_m", "usdkrw"),
    ):
        df = poisoned[key]
        df.loc[pd.to_datetime(df["report_date"]) > pd.Timestamp(as_of), col] = 999_999.0

    poisoned["iip"] = pd.concat(
        [
            poisoned["iip"],
            pd.DataFrame([{"report_date": pd.Timestamp("2026-12-31"), "quarter": "2026Q4", "net_iip_usd_mn": 999_999.0}]),
        ],
        ignore_index=True,
    )
    poisoned["krx_kospi"].loc[poisoned["krx_kospi"]["trade_date"] > as_of, "flow_krw_bn"] = 999_999.0
    poisoned["krx_kosdaq"].loc[poisoned["krx_kosdaq"]["date"] > as_of, "foreign_cash_krw"] = 999_999.0
    poisoned["seibro"].loc[poisoned["seibro"]["trade_date"] > as_of, "outbound_net_flow"] = 999_999.0

    assert compute_dynamic_freshness_badges(clean, as_of=as_of) == compute_dynamic_freshness_badges(poisoned, as_of=as_of)

    mat_clean = build_pit_availability_matrix(clean, as_of=as_of, usdkrw_spot=1350.0)
    mat_poison = build_pit_availability_matrix(poisoned, as_of=as_of, usdkrw_spot=1350.0)
    pd.testing.assert_frame_equal(mat_clean, mat_poison, check_exact=True)

    fig_b_clean = build_pit_flow_bridge_figure(
        clean["bpm6"], clean["customs_flash"], clean["krx_kospi"], clean["krx_kosdaq"], clean["seibro"], clean["usdkrw_m"],
        as_of=as_of, usdkrw_spot=1350.0,
    )
    fig_b_poison = build_pit_flow_bridge_figure(
        poisoned["bpm6"], poisoned["customs_flash"], poisoned["krx_kospi"], poisoned["krx_kosdaq"], poisoned["seibro"], poisoned["usdkrw_m"],
        as_of=as_of, usdkrw_spot=1350.0,
    )
    assert _trace_snapshot(fig_b_clean) == _trace_snapshot(fig_b_poison)
    assert len(fig_b_clean.layout.shapes) == len(fig_b_poison.layout.shapes) == 0

    fig_t_clean = build_industrial_trade_trend_figure(
        clean["customs_hist"], clean["customs_flash"], clean["tot"], as_of=as_of,
    )
    fig_t_poison = build_industrial_trade_trend_figure(
        poisoned["customs_hist"], poisoned["customs_flash"], poisoned["tot"], as_of=as_of,
    )
    assert _trace_snapshot(fig_t_clean) == _trace_snapshot(fig_t_poison)


# ---------------------------------------------------------------------------
# 7. Figures: post-BoP provisional zone & industrial trade trend
# ---------------------------------------------------------------------------


def test_bridge_figure_renders_official_and_post_bop_hatched_bars() -> None:
    ds = _make_sample_datasets(include_post_sep=True)
    fig = build_pit_flow_bridge_figure(
        ds["bpm6"], ds["customs_flash"], ds["krx_kospi"], ds["krx_kosdaq"], ds["seibro"], ds["usdkrw_m"],
        as_of="2026-12-04", usdkrw_spot=1400.0, horizon="2Y",
    )
    assert fig.layout.paper_bgcolor == "#111520"
    assert fig.layout.plot_bgcolor == "#111520"
    assert fig.layout.yaxis2.autorange == "reversed"

    # Official BoP cutoff line + provisional shading rectangle
    shape_types = {s.type for s in fig.layout.shapes}
    assert {"line", "rect"}.issubset(shape_types)

    trace_by_name = {tr.name: tr for tr in fig.data}
    assert "Current Account" in trace_by_name
    assert "Broad Basic Balance" in trace_by_name
    assert "3M Rolling CA Trend" in trace_by_name
    assert max(pd.to_datetime(list(trace_by_name["Current Account"].x))) <= pd.Timestamp("2026-09-30")

    # Hatched post-BoP proxy traces cover 2026-10, 2026-11, and (for daily feeds) 2026-12
    hatched_bars = [
        tr for tr in fig.data
        if tr.type == "bar" and getattr(getattr(tr.marker, "pattern", None), "shape", None)
    ]
    assert len(hatched_bars) == 3
    post_months = {pd.Timestamp(x).strftime("%Y-%m") for tr in hatched_bars for x in tr.x}
    assert {"2026-10", "2026-11", "2026-12"}.issubset(post_months)
    assert "2026-09" not in post_months


def test_industrial_trade_trend_figure_stacked_semi_and_fallback() -> None:
    ds = _make_sample_datasets(include_post_sep=True)
    fig = build_industrial_trade_trend_figure(
        ds["customs_hist"], ds["customs_flash"], ds["tot"], as_of="2026-12-04", horizon="2Y",
    )
    assert fig.layout.paper_bgcolor == "#111520"
    names = {tr.name for tr in fig.data}
    assert "Semiconductor Exports" in names
    assert "Ex-Semi Exports" in names
    assert any("Flash" in n for n in names)
    assert any("Terms of Trade" in n or "TOT" in n for n in names)

    # Without flash semi breakdown, falls back to Total Exports / Imports lines
    fig_no_semi = build_industrial_trade_trend_figure(
        ds["customs_hist"], pd.DataFrame(), ds["tot"], as_of="2026-09-30", horizon="2Y",
    )
    fb_names = {tr.name for tr in fig_no_semi.data}
    assert "Total Exports" in fb_names
    assert "Total Imports" in fb_names


# ---------------------------------------------------------------------------
# 8. Panel layout & empty-data graceful degradation
# ---------------------------------------------------------------------------


def test_build_pit_trend_panel_structure_and_empty_graceful() -> None:
    from src.dash_app.tabs.korea_flows_views import _styled_table

    ds = _make_sample_datasets(include_post_sep=True)
    for builder in (_styled_table, None):
        panel = build_pit_trend_panel(ds, as_of="2026-09-30", usdkrw_spot=1350.0, horizon="2Y", table_builder=builder)
        assert isinstance(panel, html.Div)

        nodes = _walk_dash_tree(panel)
        ag_grids = [n for n in nodes if dag is not None and isinstance(n, dag.AgGrid)]
        legacy_dts = [n for n in nodes if isinstance(n, dash_table.DataTable)]
        graphs = [n for n in nodes if isinstance(n, dcc.Graph)]
        rows = [n for n in nodes if isinstance(n, dbc.Row)]
        if dag is not None:
            assert len(ag_grids) == 1
            assert len(legacy_dts) == 0
            col_defs = ag_grids[0].columnDefs or []
            fields = [str(c.get("field", "")) for c in col_defs]
            assert fields and all("." not in f for f in fields)
            sig_col = next(c for c in col_defs if c.get("field") == "Trend Signal")
            assert sig_col.get("cellRenderer") == "StitchStatusPill"
        else:
            assert len(legacy_dts) == 1
        assert len(graphs) == 2
        assert len(rows) >= 1

    # Empty data & explicit None values -> zero crashes, valid html.Div with AG Grid & annotated empty graphs
    for empty_ds in ({}, {"bpm6": None, "customs_flash": None, "tot": None}):
        empty_panel = build_pit_trend_panel(empty_ds, as_of=None)
        assert isinstance(empty_panel, html.Div)
        e_nodes = _walk_dash_tree(empty_panel)
        if dag is not None:
            assert len([n for n in e_nodes if isinstance(n, dash_table.DataTable)]) == 0
        else:
            assert len([n for n in e_nodes if isinstance(n, dash_table.DataTable)]) >= 1
        empty_graphs = [n for n in e_nodes if isinstance(n, dcc.Graph)]
        assert len(empty_graphs) == 2
        assert all(len(g.figure.layout.annotations) >= 1 for g in empty_graphs)


# ---------------------------------------------------------------------------
# 8b. Wiring integration tests (causal KRX, zero-mock nowcast, layout & callbacks)
# ---------------------------------------------------------------------------


def test_segment_krx_foreign_flows_default_causal_invariance() -> None:
    from src.dash_app.tabs.korea_flows_tab import segment_krx_foreign_flows

    idx = pd.bdate_range("2026-07-01", periods=40)
    base = pd.Series(np.linspace(-100.0, 200.0, 40), index=idx)
    mutated = base.copy()
    mutated.iloc[25:] = 999_999.0  # Future shock strictly after t=20 (t+5 onward)

    seg_base = segment_krx_foreign_flows(base)
    seg_mut = segment_krx_foreign_flows(mutated)
    assert seg_base["Passive Index Trackers (ETFs)"].iloc[20] == pytest.approx(
        seg_mut["Passive Index Trackers (ETFs)"].iloc[20]
    )
    assert seg_base["Fast Money (Active Hedge Funds)"].iloc[20] == pytest.approx(
        seg_mut["Fast Money (Active Hedge Funds)"].iloc[20]
    )

    # Explicit opt-in causal=False preserves centered behavior
    seg_centered_base = segment_krx_foreign_flows(base, causal=False)
    seg_centered_mut = segment_krx_foreign_flows(mutated, causal=False)
    assert seg_centered_base["Passive Index Trackers (ETFs)"].iloc[20] != pytest.approx(
        seg_centered_mut["Passive Index Trackers (ETFs)"].iloc[20]
    )


def test_live_nowcast_tab_zero_hardcoded_flash_fallbacks() -> None:
    from src.dash_app.tabs.korea_flows_tab import segment_krx_foreign_flows
    from src.dash_app.tabs.korea_flows_views import build_live_nowcast_tab

    ds = _make_sample_datasets(include_post_sep=False)
    empty_flash = pd.DataFrame(
        columns=["report_date", "period", "period_type", "total_export_usd_mn", "semiconductor_usd_mn", "total_import_usd_mn", "trade_balance_usd_mn"]
    )
    hh_df = pd.DataFrame(
        {"report_date": pd.to_datetime(["2026-08-31", "2026-09-30"]), "total_usd_mn": [3000.0, 2500.0]}
    )
    view = build_live_nowcast_tab(
        customs_flash_df=empty_flash,
        krx_kospi_df=ds["krx_kospi"],
        krx_kosdaq_df=ds["krx_kosdaq"],
        seibro_df=ds["seibro"],
        hh_bop_df=hh_df,
        fx_dep_df=ds["fx_deposits"],
        usdkrw_m=ds["usdkrw_m"],
        usdkrw_spot=1350.0,
        segment_fn=segment_krx_foreign_flows,
        horizon="2Y",
        bop_cutoff_date="2026-09-30",
    )
    rendered = str(view)
    for forbidden in ("42.65", "48.61", "42645.2", "48610.0", "62980.0", "62.98"):
        assert forbidden not in rendered
    assert "N/A" in rendered
    assert "Not yet released as of cutoff" in rendered
    assert len([n for n in _walk_dash_tree(view) if isinstance(n, dash_table.DataTable)]) == 0


def _patch_korea_flows_loaders(monkeypatch: pytest.MonkeyPatch, ds: dict[str, pd.DataFrame]) -> None:
    """Stub korea_flows_tab loaders with in-memory DataFrames so tests never touch DuckDB."""
    from src.dash_app.tabs import korea_flows_tab as kft

    ca_df = pd.DataFrame(
        {
            "report_date": ds["bpm6"].index,
            "period": [f"{d.month}/{d.day}/{d.year}" for d in ds["bpm6"].index],
            "fiscal_year": [d.year for d in ds["bpm6"].index],
            "ca_balance_usd_mn": ds["bpm6"]["ca"].values,
            "semiconductor_usd_mn": np.full(len(ds["bpm6"]), 40_000.0),
        }
    )
    sector_df = pd.DataFrame(
        {
            "report_date": ds["bpm6"].index,
            "period": [f"{d.month}/{d.day}/{d.year}" for d in ds["bpm6"].index],
            "fiscal_year": [d.year for d in ds["bpm6"].index],
            "equity_usd_mn": np.full(len(ds["bpm6"]), 2_500.0),
            "debt_usd_mn": np.full(len(ds["bpm6"]), 500.0),
            "total_usd_mn": np.full(len(ds["bpm6"]), 3_000.0),
        }
    )
    holdings_df = pd.DataFrame(
        {
            "report_date": pd.to_datetime(["2026-09-30", "2026-11-30"]),
            "period": ["9/30/2026", "11/30/2026"],
            "market_cap_tn_krw": [5600.0, 4300.0],
            "foreign_net_buy_tn_krw": [-21.5, -11.7],
            "foreign_holdings_tn_krw": [2200.0, 1650.0],
            "holding_ratio_pct": [39.0, 38.4],
        }
    )
    monkeypatch.setattr(kft, "load_bop_bpm6_pivot", lambda force=False: ds["bpm6"].copy())
    monkeypatch.setattr(kft, "load_bop_current_account", lambda force=False: ca_df.copy())
    monkeypatch.setattr(kft, "load_customs_trade_flash", lambda force=False: ds["customs_flash"].copy())
    monkeypatch.setattr(kft, "load_customs_monthly_hist", lambda: ds["customs_hist"].copy())
    monkeypatch.setattr(kft, "load_fx_reserves", lambda: ds["reserves"].copy())
    monkeypatch.setattr(kft, "load_fx_deposits", lambda: ds["fx_deposits"].copy())
    monkeypatch.setattr(kft, "load_iip_quarterly", lambda: ds["iip"].copy())
    monkeypatch.setattr(kft, "load_terms_of_trade", lambda: ds["tot"].copy())
    monkeypatch.setattr(kft, "load_usdkrw_monthly", lambda: ds["usdkrw_m"].copy())
    monkeypatch.setattr(kft, "load_kosdaq_flows", lambda s=None, e=None: ds["krx_kosdaq"].copy())
    monkeypatch.setattr(kft, "load_nps_overseas_investment", lambda force=False: sector_df.copy())
    monkeypatch.setattr(kft, "load_household_overseas_investment", lambda force=False: sector_df.copy())
    monkeypatch.setattr(kft, "load_kospi_foreign_holdings", lambda force=False: holdings_df.copy())
    monkeypatch.setattr(kft, "_load_krx_flow_frame", lambda s, e: ds["krx_kospi"].copy())
    monkeypatch.setattr(kft, "_load_seibro_flow_frame", lambda s, e: ds["seibro"].copy())
    monkeypatch.setattr(kft, "_fetch_live_market_tape", lambda usdkrw_m=None: ([], 1345.0, 4900.0))
    monkeypatch.setattr(
        kft,
        "calculate_net_bop_flow_pressure",
        lambda conversion_ratio=0.5: {
            "latest_ca_monthly_bn": 60.0,
            "latest_ca_period": "9/30/2026",
            "conversion_ratio": conversion_ratio,
            "exporter_usd_supply_monthly_bn": round(60.0 * conversion_ratio, 1),
            "nps_demand_monthly_bn": 3.0,
            "nps_equity_bn": 2.5,
            "nps_debt_bn": 0.5,
            "household_demand_monthly_bn": 3.0,
            "household_equity_bn": 2.5,
            "household_debt_bn": 0.5,
            "net_bop_marginal_flow_bn": round(60.0 * conversion_ratio - 6.0, 1),
            "krw_pressure_bias": "KRW Appreciation (USD Supply Dominant)",
        },
    )


def test_korea_flows_tab_layout_and_pit_callbacks(monkeypatch: pytest.MonkeyPatch) -> None:
    from src.dash_app.tabs import korea_flows_tab as kft

    ds = _make_sample_datasets(include_post_sep=True)
    # Add columns required by full BPM6 waterfall & closed statement
    for col in ("services", "primary_inc", "secondary_inc", "ka", "fa", "eo", "deriv_net", "oi_net", "reserves_bop", "pi_net"):
        if col not in ds["bpm6"].columns:
            ds["bpm6"][col] = 0.0
    ds["bpm6"]["pi_net"] = ds["bpm6"]["pi_asset"] - ds["bpm6"]["pi_liab"]
    _patch_korea_flows_loaders(monkeypatch, ds)

    lay = kft.layout()
    nodes = _walk_dash_tree(lay)
    ids = {getattr(n, "id", None) for n in nodes}
    assert "kr-as-of" in ids
    assert "kr-freshness-badges" in ids
    dd = next(n for n in nodes if getattr(n, "id", None) == "kr-as-of")
    assert dd.value == "LATEST"
    assert dd.options[0]["value"] == "LATEST"

    # Backward-compatible update_bop_kpi_banner (without and with as_of_val)
    kpi_live = kft.update_bop_kpi_banner(None)
    kpi_pit = kft.update_bop_kpi_banner(None, as_of_val="2026-09-30")
    assert isinstance(kpi_live, html.Div)
    assert isinstance(kpi_pit, html.Div)

    # render_active_bop_tab on Tab 1 for both PIT cutoff and LATEST, zero legacy DataTable
    for cutoff in ("2026-09-30", "LATEST"):
        tab_node = kft.render_active_bop_tab("tab-overview", "2Y", "M", "fx", 50, 35, 70, 85, None, as_of_val=cutoff)
        assert isinstance(tab_node, html.Div)
        t_nodes = _walk_dash_tree(tab_node)
        if dag is not None:
            assert len([n for n in t_nodes if isinstance(n, dag.AgGrid)]) >= 1
            assert len([n for n in t_nodes if isinstance(n, dash_table.DataTable)]) == 0
        else:
            assert len([n for n in t_nodes if isinstance(n, dash_table.DataTable)]) >= 1

    # Also verify Tab 4 (Live Nowcast) at historical cutoff omits post-Sep hardcoded flash values
    nowcast_pit = kft.render_active_bop_tab("tab-live-nowcast", "2Y", "M", "fx", 50, 35, 70, 85, None, as_of_val="2026-09-30")
    assert "Not yet released as of cutoff" in str(nowcast_pit)
    assert "48.61" not in str(nowcast_pit)
    if dag is not None:
        assert len([n for n in _walk_dash_tree(nowcast_pit) if isinstance(n, dash_table.DataTable)]) == 0

    # Header freshness callback updates dynamically for historical cutoff
    badges_pit, opts = kft.update_pit_freshness_header("2026-09-30", None)
    assert "AS-OF 2026-09-30" in str(badges_pit)
    assert "2026-11 Flash" not in str(badges_pit)
    assert opts[0]["value"] == "LATEST"


# ---------------------------------------------------------------------------
# 9. Read-only live DuckDB snapshot smoke test (no DB writes!)
# ---------------------------------------------------------------------------


def test_live_duckdb_readonly_smoke(tmp_path: Path) -> None:
    import gc
    import time
    from src.data.korea_flows import cache as kf_cache
    from src.data.korea_flows.cache import KOREA_FLOWS_DB

    if not KOREA_FLOWS_DB.exists():
        pytest.skip("korea_flows.duckdb not present in environment")

    # Release any lingering in-process DuckDB handle opened by prior tests in the same pytest session
    with kf_cache._duckdb_lock:
        if kf_cache._shared_conn is not None:
            try:
                kf_cache._shared_conn.close()
            except Exception:
                pass
            kf_cache._shared_conn = None
    gc.collect()

    snap_db = tmp_path / "korea_flows_ro_smoke.duckdb"
    copied = False
    for attempt in range(5):
        try:
            shutil.copy2(KOREA_FLOWS_DB, snap_db)
            copied = True
            break
        except PermissionError:
            if attempt < 4:
                time.sleep(0.15)

    close_conn = True
    if copied:
        con = duckdb.connect(str(snap_db), read_only=True)
    else:
        # Windows file lock held by another reader; open strictly read-only without mutating canonical DB
        try:
            con = duckdb.connect(str(KOREA_FLOWS_DB), read_only=True)
        except Exception:
            con = kf_cache.get_duckdb_connection(read_only=True)
            close_conn = False
    try:
        tables = {r[0] for r in con.execute("SHOW TABLES").fetchall()}

        def _q(sql: str, tbl: str) -> pd.DataFrame:
            return con.execute(sql).fetchdf() if tbl in tables else pd.DataFrame()

        raw_bpm6 = _q("SELECT report_date, item_key, value_usd_mn FROM bok_bop_bpm6_monthly", "bok_bop_bpm6_monthly")
        if not raw_bpm6.empty:
            raw_bpm6["report_date"] = pd.to_datetime(raw_bpm6["report_date"])
            bpm6 = raw_bpm6.pivot_table(index="report_date", columns="item_key", values="value_usd_mn", aggfunc="last").sort_index()
        else:
            bpm6 = pd.DataFrame()

        datasets = {
            "bpm6": bpm6,
            "customs_hist": _q("SELECT * FROM bok_customs_monthly_hist", "bok_customs_monthly_hist"),
            "customs_flash": _q("SELECT * FROM kcs_customs_trade_flash", "kcs_customs_trade_flash"),
            "reserves": _q("SELECT * FROM bok_fx_reserves_monthly", "bok_fx_reserves_monthly"),
            "fx_deposits": _q("SELECT * FROM bok_fx_deposits_monthly", "bok_fx_deposits_monthly"),
            "iip": _q("SELECT * FROM bok_iip_quarterly", "bok_iip_quarterly"),
            "tot": _q("SELECT * FROM bok_terms_of_trade_monthly", "bok_terms_of_trade_monthly"),
            "usdkrw_m": _q("SELECT * FROM bok_usdkrw_monthly", "bok_usdkrw_monthly"),
            "krx_kospi": _q("SELECT * FROM krx_investor_flows", "krx_investor_flows"),
            "krx_kosdaq": _q("SELECT * FROM krx_kosdaq_flows", "krx_kosdaq_flows"),
            "seibro": _q("SELECT * FROM seibro_outbound_flows", "seibro_outbound_flows"),
        }
    finally:
        if close_conn:
            con.close()

    opts = build_as_of_options(datasets["bpm6"], max_live_date="2026-12-04")
    assert opts[0]["value"] == "LATEST"
    badges = compute_dynamic_freshness_badges(datasets, as_of="2026-09-30")
    assert badges[0] == ("AS-OF 2026-09-30", "model")
    mat = build_pit_availability_matrix(datasets, as_of="2026-09-30", usdkrw_spot=1400.0)
    assert len(mat) == 11
    panel = build_pit_trend_panel(datasets, as_of=None, usdkrw_spot=1400.0)
    assert isinstance(panel, html.Div)
