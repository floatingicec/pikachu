# -*- coding: utf-8 -*-
"""TDD tests for LeadLagEngine registry, PIT adapters, Dash AG Grid UI, and AST length cap."""
from __future__ import annotations

import ast
from pathlib import Path
from typing import Any

try:
    import dash_ag_grid as dag
except ImportError:  # pragma: no cover - optional package in base env
    dag = None
import pandas as pd
import pytest
from dash import dash_table
from sqlalchemy import create_engine, text

from src.analytics.lead_lag.adapters import load_pair_panel, load_series
from src.analytics.lead_lag.registry import (
    PRESET_UNIVERSES,
    SERIES_CATALOG,
    SeriesSpec,
    bfix_cut_utc_hour,
    classify_pair_alignment,
)
from src.dash_app.components.lead_lag_view import (
    build_ccf_figure,
    build_irf_figure,
    build_rolling_figure,
    build_screener_grid,
    build_validation_cards,
    render_lead_lag_tab,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
PRODUCTION_FILES = [
    REPO_ROOT / "src/analytics/lead_lag/__init__.py",
    REPO_ROOT / "src/analytics/lead_lag/registry.py",
    REPO_ROOT / "src/analytics/lead_lag/adapters.py",
    REPO_ROOT / "src/analytics/lead_lag/statistics.py",
    REPO_ROOT / "src/analytics/lead_lag/validation.py",
    REPO_ROOT / "src/analytics/lead_lag/engine.py",
    REPO_ROOT / "src/dash_app/components/lead_lag_view.py",
]


def _walk_components(node: Any) -> list[Any]:
    out = [node]
    children = getattr(node, "children", None)
    if isinstance(children, (list, tuple)):
        for ch in children:
            if ch is not None:
                out.extend(_walk_components(ch))
    elif children is not None and hasattr(children, "to_plotly_json"):
        out.extend(_walk_components(children))
    return out


def test_bfix_cut_utc_hour_and_excludes_ny_cuts() -> None:
    assert bfix_cut_utc_hour("T090") == pytest.approx(0.0)
    assert bfix_cut_utc_hour("T110") == pytest.approx(2.0)
    assert bfix_cut_utc_hour("T133") == pytest.approx(4.5)
    assert bfix_cut_utc_hour("T140") == pytest.approx(5.0)
    assert bfix_cut_utc_hour("L080") == pytest.approx(8.0)
    assert bfix_cut_utc_hour("L160") == pytest.approx(16.0)
    assert bfix_cut_utc_hour("N100") is None
    assert bfix_cut_utc_hour("N160") is None
    assert bfix_cut_utc_hour("EOD") is None
    assert bfix_cut_utc_hour(None) is None


def test_classify_pair_alignment_all_four_statuses() -> None:
    spx = SERIES_CATALOG["SPX"]
    nky = SERIES_CATALOG["NKY"]
    cnh = SERIES_CATALOG["USDCNH"]
    jpy = SERIES_CATALOG["USDJPY"]
    hyg = SERIES_CATALOG["HYG"]
    oas = SERIES_CATALOG["LF98OAS"]
    cot = SERIES_CATALOG["COT_EUR"]
    eur = SERIES_CATALOG["EURUSD"]

    tz = classify_pair_alignment(spx, nky)
    assert tz.status == "NON_SYNCHRONOUS_TZ"
    assert tz.lag1_is_tz_gap is True
    assert tz.tradable_min_lag == 2
    assert "NKY" in tz.warning

    sync_bfix = classify_pair_alignment(cnh, jpy, bfix_cut="T110")
    assert sync_bfix.status == "SYNCHRONOUS"
    assert sync_bfix.lag1_is_tz_gap is False
    assert sync_bfix.tradable_min_lag == 1

    stale = classify_pair_alignment(hyg, oas)
    assert stale.status == "STALE_MATRIX_INDEX"
    assert stale.tradable_min_lag == 2

    pit = classify_pair_alignment(cot, eur)
    assert pit.status == "PIT_LAGGED"
    assert pit.tradable_min_lag == 1


def test_catalog_never_uses_mislabeled_cn_cpi_ex_food() -> None:
    for sid, spec in SERIES_CATALOG.items():
        assert "CN_CPI_EX_FOOD_YOY" not in sid
        assert "CN_CPI_EX_FOOD_YOY" not in spec.db_key
    for pname, pinfo in PRESET_UNIVERSES.items():
        assert pinfo["pairs"], f"Preset {pname} has no pairs"
        for x_id, y_id in pinfo["pairs"]:
            assert x_id in SERIES_CATALOG, f"{pname}: missing {x_id}"
            assert y_id in SERIES_CATALOG, f"{pname}: missing {y_id}"


def test_fx_forwards_is_hard_rejected() -> None:
    bad_src = SeriesSpec("BAD1", "Bad", "fx_forwards", "USDCNH", "D", "diff", 22.0)
    bad_key = SeriesSpec("BAD2", "Bad", "daily_prices", "fx_forwards.USDCNH", "D", "diff", 22.0)
    with pytest.raises(ValueError, match="fx_forwards"):
        load_series(bad_src)
    with pytest.raises(ValueError, match="fx_forwards"):
        load_series(bad_key)


def test_daily_prices_field_priority_dedup_on_sqlite() -> None:
    eng = create_engine("sqlite:///:memory:")
    with eng.begin() as conn:
        conn.execute(
            text("CREATE TABLE daily_prices (symbol TEXT, field TEXT, trade_date TEXT, close_price REAL)")
        )
        conn.execute(
            text(
                "INSERT INTO daily_prices VALUES "
                "('SPX Index', 'value', '2026-01-05', 111.0),"
                "('SPX Index', 'OHLC', '2026-01-05', 222.0),"
                "('SPX Index', 'close_price', '2026-01-05', 333.0),"
                "('SPX Index', 'value', '2026-01-06', 444.0),"
                "('SPX Index', 'OHLC', '2026-01-06', 555.0),"
                "('SPX Index', 'value', '2026-01-07', 666.0)"
            )
        )
    ser = load_series(SERIES_CATALOG["SPX"], engine=eng)
    assert ser.loc[pd.Timestamp("2026-01-05")] == pytest.approx(333.0)
    assert ser.loc[pd.Timestamp("2026-01-06")] == pytest.approx(555.0)
    assert ser.loc[pd.Timestamp("2026-01-07")] == pytest.approx(666.0)
    assert len(ser) == 3


def test_cot_friday_shift_and_future_shock_pit_invariance() -> None:
    eng_base = create_engine("sqlite:///:memory:")
    eng_shock = create_engine("sqlite:///:memory:")
    for e, shock in ((eng_base, 15.0), (eng_shock, 999_999.0)):
        with e.begin() as conn:
            conn.execute(text("CREATE TABLE cot_data (ccy TEXT, report_date TEXT, net_pct_oi REAL)"))
            conn.execute(
                text(
                    "INSERT INTO cot_data VALUES "
                    "('EUR', '2026-01-06', 10.0),"  # Tue -> Fri 2026-01-09
                    "('EUR', '2026-01-13', 12.0),"  # Tue -> Fri 2026-01-16
                    "('EUR', '2026-01-20', :shock)"  # Tue -> Fri 2026-01-23 (after as_of!)
                ),
                {"shock": shock},
            )
            conn.execute(
                text(
                    "CREATE TABLE macro_data ("
                    "country_code TEXT, indicator_code TEXT, report_date TEXT, "
                    "release_date TEXT, metric_value REAL)"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO macro_data VALUES "
                    "('CN', 'CN_CORE_CPI_YOY', '2025-11-30', '2025-12-10', 0.6),"
                    "('CN', 'CN_CORE_CPI_YOY', '2025-12-31', '2026-01-10', 0.8),"
                    "('CN', 'CN_CORE_CPI_YOY', '2026-01-31', '2026-02-10', :shock)"
                ),
                {"shock": shock},
            )

    cot_a = load_series(SERIES_CATALOG["COT_EUR"], as_of="2026-01-20", engine=eng_base)
    cot_b = load_series(SERIES_CATALOG["COT_EUR"], as_of="2026-01-20", engine=eng_shock)
    # 2026-01-20 Tuesday report is released Friday 2026-01-23 -> MUST be excluded when as_of=2026-01-20!
    assert list(cot_a.index) == [pd.Timestamp("2026-01-09"), pd.Timestamp("2026-01-16")]
    pd.testing.assert_series_equal(cot_a, cot_b)

    mac_a = load_series(SERIES_CATALOG["CN_CORE_CPI_YOY"], as_of="2026-01-31", engine=eng_base)
    mac_b = load_series(SERIES_CATALOG["CN_CORE_CPI_YOY"], as_of="2026-01-31", engine=eng_shock)
    assert list(mac_a.index) == [pd.Timestamp("2025-12-10"), pd.Timestamp("2026-01-10")]
    pd.testing.assert_series_equal(mac_a, mac_b)


def test_load_pair_panel_bfix_cut_and_no_bfill() -> None:
    eng = create_engine("sqlite:///:memory:")
    with eng.begin() as conn:
        conn.execute(
            text("CREATE TABLE daily_prices (symbol TEXT, field TEXT, trade_date TEXT, close_price REAL)")
        )
        conn.execute(
            text(
                "INSERT INTO daily_prices VALUES "
                "('USDCNH T110 Curncy', 'close_price', '2026-01-05', 7.20),"
                "('USDCNH T110 Curncy', 'close_price', '2026-01-06', 7.21),"
                "('USDJPY T110 Curncy', 'close_price', '2026-01-06', 155.0),"
                "('USDJPY T110 Curncy', 'close_price', '2026-01-07', 156.0)"
            )
        )
    panel = load_pair_panel(SERIES_CATALOG["USDCNH"], SERIES_CATALOG["USDJPY"], bfix_cut="T110", engine=eng)
    assert list(panel.index) == [pd.Timestamp("2026-01-06")]
    assert panel.loc[pd.Timestamp("2026-01-06"), "x"] == pytest.approx(7.21)


def test_ui_layout_uses_ag_grid_and_zero_datatable() -> None:
    layout = render_lead_lag_tab()
    nodes = _walk_components(layout)
    if dag is not None:
        assert any(isinstance(n, dag.AgGrid) for n in nodes)
        assert not any(isinstance(n, dash_table.DataTable) for n in nodes)
    else:
        assert any(getattr(n, "id", None) == "ll-screener-grid" for n in nodes)
    src_txt = (REPO_ROOT / "src/dash_app/components/lead_lag_view.py").read_text(encoding="utf-8")
    assert "PerspectiveDataTable" not in src_txt
    view_tree = ast.parse(src_txt)
    imported_names = {
        alias.name for node in ast.walk(view_tree)
        if isinstance(node, (ast.Import, ast.ImportFrom))
        for alias in node.names
    }
    assert "dash_table" not in imported_names and "DataTable" not in imported_names

    ids = {getattr(n, "id", None) for n in nodes}
    required_ids = {
        "ll-preset", "ll-freq", "ll-bfix-cut", "ll-max-lag", "ll-lookback",
        "ll-sync-only", "ll-x-series", "ll-y-series", "ll-run-btn", "ll-pair-btn",
        "ll-screener-grid", "ll-ccf-chart", "ll-irf-chart", "ll-rolling-chart",
    }
    assert required_ids.issubset(ids)

    grid = build_screener_grid([{"pair": "SPX -> HYG", "verdict": "CONFIRMED_LEAD", "best_tradable_lag": 2}])
    if dag is not None:
        assert isinstance(grid, dag.AgGrid)
    else:
        assert grid is not None
    assert build_ccf_figure(None).to_dict()["layout"]["template"] is not None
    assert build_irf_figure(None) is not None
    assert build_rolling_figure(None) is not None
    assert build_validation_cards(None) is not None

    tz_align = classify_pair_alignment(SERIES_CATALOG["SPX"], SERIES_CATALOG["NKY"])
    mock_pair = {
        "x_id": "SPX", "y_id": "NKY", "data_status": "VALID", "alignment": tz_align,
        "summary": {"verdict": "TZ_GAP_ONLY", "alignment_status": "NON_SYNCHRONOUS_TZ", "tradable_min_lag": 2, "best_tradable_lag": 2, "warning": tz_align.warning},
        "ccf_df": pd.DataFrame({"lag": [-1, 0, 1, 2], "corr": [0.01, 0.05, 0.70, 0.02], "bartlett_se": [0.04]*4, "hac_se": [0.04]*4}),
        "irf_df": pd.DataFrame({"horizon": [1, 2], "beta": [0.5, 0.52], "ci_low": [0.4, 0.4], "ci_high": [0.6, 0.64]}),
        "rolling_df": pd.DataFrame({"date": pd.bdate_range("2025-01-02", periods=3), "corr": [0.1, 0.12, 0.08], "hac_t": [1.1, 1.3, 0.9]}),
        "vecm": {"cointegrated": False, "eg_pvalue": 0.4, "half_life": float("inf")},
        "granger": {"aic_lag": 1}, "regime": {"high_vol_n": 10, "low_vol_n": 30},
    }
    ccf_fig = build_ccf_figure(mock_pair)
    assert len(ccf_fig.layout.shapes) >= 1  # Shaded lag-1 TZ-gap vrect
    assert len(build_irf_figure(mock_pair).data) == 3
    assert len(build_rolling_figure(mock_pair).data) == 2
    assert build_validation_cards(mock_pair) is not None


def test_daily_expanded_cot_keeps_tuesday_only_and_ir_curve_spread() -> None:
    eng = create_engine("sqlite:///:memory:")
    with eng.begin() as conn:
        conn.execute(text("CREATE TABLE cot_data (ccy TEXT, report_date TEXT, net_pct_oi REAL)"))
        conn.execute(
            text(
                "INSERT INTO cot_data VALUES "
                "('EUR', '2026-01-05', 10.0), ('EUR', '2026-01-06', 10.0), "
                "('EUR', '2026-01-07', 10.0), ('EUR', '2026-01-08', 10.0), "
                "('EUR', '2026-01-09', 10.0), ('EUR', '2026-01-12', 99.0), "
                "('EUR', '2026-01-13', 14.0)"
            )
        )
        conn.execute(text("CREATE TABLE ir_curves (ccy TEXT, curve_date TEXT, tenor TEXT, discount_factor REAL)"))
        conn.execute(
            text(
                "INSERT INTO ir_curves VALUES "
                "('USD', '2026-01-06', '2Y', 4.20), ('USD', '2026-01-06', '10Y', 4.65)"
            )
        )
    cot = load_series(SERIES_CATALOG["COT_EUR"], engine=eng)
    assert list(cot.index) == [pd.Timestamp("2026-01-09"), pd.Timestamp("2026-01-16")]
    assert list(cot.values) == pytest.approx([10.0, 14.0])

    slope = load_series(SERIES_CATALOG["US2S10S"], engine=eng)
    assert slope.loc[pd.Timestamp("2026-01-06")] == pytest.approx(0.45)


def test_korea_daily_t1_friday_shifts_to_monday_bday(tmp_path: Path) -> None:
    import duckdb

    dbp = tmp_path / "korea_test.duckdb"
    con = duckdb.connect(str(dbp))
    con.execute("CREATE TABLE krx_investor_flows (date DATE, foreign_net_flow DOUBLE)")
    con.execute("INSERT INTO krx_investor_flows VALUES ('2026-12-04', 500.0)")  # Friday
    con.close()
    ser = load_series(SERIES_CATALOG["KR_KRX_FOREIGN_D"], korea_db_path=dbp)
    assert list(ser.index) == [pd.Timestamp("2026-12-07")]  # Monday, not Saturday!


def test_all_lead_lag_functions_strictly_at_most_50_lines() -> None:
    violations: list[str] = []
    for path in PRODUCTION_FILES:
        assert path.exists(), f"Missing production file: {path}"
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                length = int(node.end_lineno) - int(node.lineno) + 1
                if length > 50:
                    violations.append(f"{path.name}:{node.name}={length}")
    assert violations == [], f"Functions exceeding 50 lines: {violations}"
