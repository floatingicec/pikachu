"""TDD suite for consolidated Major Commodities overview, flagging, PIT, and UI."""

from __future__ import annotations

import ast
from datetime import date, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest

from src.data.access.types import DataResult, DataStatus


def _make_business_dates(n: int = 270, end: str = "2026-12-16") -> pd.DatetimeIndex:
    return pd.bdate_range(end=end, periods=n)


def _build_synthetic_frames(
    dates: pd.DatetimeIndex,
    *,
    append_future_shock: bool = False,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Create deterministic multi-field market history and commodity_market_metrics."""
    base_n = len(dates)
    idx = dates
    if append_future_shock:
        extra = pd.bdate_range(start=dates[-1] + pd.Timedelta(days=1), periods=2)
        idx = dates.union(extra)
    n = len(idx)
    rng = np.random.default_rng(42)

    def _smooth_px(base: float, daily_vol: float = 0.008) -> np.ndarray:
        rets = rng.normal(0.0, daily_vol, size=base_n)
        arr = base * np.exp(np.cumsum(rets))
        if n > base_n:
            arr = np.concatenate([arr, np.full(n - base_n, arr[-1])])
        return arr

    cl_px = _smooth_px(75.0, 0.008)
    gc_px = np.full(n, 3200.0) + np.where(np.arange(n) % 2 == 0, 14.0, -14.0)
    hg_px = np.full(n, 480.0) + np.where(np.arange(n) % 2 == 0, 2.5, -2.5)
    ng_px = _smooth_px(3.2, 0.012)

    # Last in-window index (before any appended future shock)
    t_last = base_n - 1
    # Commodity A (CL1): +3.6% 1D jump (>3.5 sigma), 2.5x agg RVOL, +4.8pt IV jump, +5.5pt IV inversion
    cl_px[t_last] = cl_px[t_last - 1] * 1.036
    # Commodity B (GC1): tiny quiet move (~0.05%, well within ~0.9% daily vol)
    gc_px[t_last] = gc_px[t_last - 1] * 1.0005
    # Commodity C (NG1): moderate move, IV crush (-3.8 pts) + OI build (+14% 5D)
    ng_px[t_last] = ng_px[t_last - 1] * 1.004
    # Commodity D (HG1): normal price, roll-collapsed front PX_VOLUME (50 vs 50000), steady agg vol
    hg_px[t_last] = hg_px[t_last - 1] * 1.001

    cl_front_vol = np.full(n, 150_000.0)
    gc_front_vol = np.full(n, 120_000.0)
    ng_front_vol = np.full(n, 100_000.0)
    hg_front_vol = np.full(n, 50_000.0)
    hg_front_vol[t_last] = 50.0  # Delivery-week front contract roll collapse!

    data: dict[tuple[str, str], np.ndarray] = {}
    for sym, px, fv in (
        ("CL1 Comdty", cl_px, cl_front_vol),
        ("GC1 Comdty", gc_px, gc_front_vol),
        ("NG1 Comdty", ng_px, ng_front_vol),
        ("HG1 Comdty", hg_px, hg_front_vol),
    ):
        data[(sym, "close_price")] = px.copy()
        data[(sym, "high_price")] = px * 1.01
        data[(sym, "low_price")] = px * 0.99
        data[(sym, "volume")] = fv.copy()
    # Add OVX Index fallback series
    ovx = np.concatenate([np.linspace(30.0, 34.0, base_n), np.full(n - base_n, 34.0)])
    data[("OVX Index", "close_price")] = ovx
    data[("OVX Index", "high_price")] = ovx
    data[("OVX Index", "low_price")] = ovx
    data[("OVX Index", "volume")] = np.zeros(n)

    mkt_df = pd.DataFrame(data, index=idx)
    mkt_df.index.name = "datetime"
    mkt_df.columns = pd.MultiIndex.from_tuples(mkt_df.columns, names=["symbol", "field"])

    # Metrics table rows
    rows: list[dict[str, Any]] = []
    for i, ts in enumerate(idx):
        td = ts.date()
        # CL1: steady vol ~600k with small jitter, surge 2.5x on t_last; IV 30 -> 39 (+4.8 on t_last)
        cl_av = 600_000 + (i % 7) * 5_000
        cl_iv = 30.0 + (min(i, t_last) / max(1, t_last)) * 4.0
        cl_iv1 = cl_iv + 0.5
        cl_iv2 = cl_iv
        if i == t_last:
            cl_av = 1_550_000
            cl_iv = 39.2
            cl_iv1 = 41.5
            cl_iv2 = 36.0
        rows.append({
            "symbol": "CL1 Comdty", "trade_date": td,
            "iv_30d_atm": cl_iv, "iv_1m_mny": cl_iv1, "iv_2m_mny": cl_iv2,
            "agg_volume": cl_av, "agg_open_interest": 1_800_000,
        })
        # GC1: calm (centered 50th percentile on t_last)
        gc_iv = 20.0 if i == t_last else (20.0 + ((i % 5) - 2) * 0.4)
        rows.append({
            "symbol": "GC1 Comdty", "trade_date": td,
            "iv_30d_atm": gc_iv, "iv_1m_mny": gc_iv, "iv_2m_mny": gc_iv + 0.2,
            "agg_volume": 200_000 if i == t_last else (200_000 + ((i % 5) - 2) * 4_000),
            "agg_open_interest": 400_000,
        })
        # NG1: IV crush on t_last (-3.8 pts) + OI build (+14% over last 5 days)
        ng_iv = 62.0 - (3.8 if i == t_last else 0.0)
        ng_oi = 1_500_000 if i < t_last - 4 else 1_710_000
        rows.append({
            "symbol": "NG1 Comdty", "trade_date": td,
            "iv_30d_atm": ng_iv, "iv_1m_mny": ng_iv, "iv_2m_mny": ng_iv + 1.0,
            "agg_volume": 350_000 + (i % 5) * 6_000, "agg_open_interest": ng_oi,
        })
        # HG1: steady agg volume ~130k even while front PX_VOLUME collapses to 50!
        hg_iv = 25.0 if i == t_last else (25.0 + ((i % 5) - 2) * 0.3)
        rows.append({
            "symbol": "HG1 Comdty", "trade_date": td,
            "iv_30d_atm": hg_iv, "iv_1m_mny": hg_iv, "iv_2m_mny": hg_iv + 0.1,
            "agg_volume": 130_000 if i == t_last else (130_000 + ((i % 5) - 2) * 2_000),
            "agg_open_interest": 280_000,
        })
    metrics_df = pd.DataFrame(rows)

    if append_future_shock:
        fut_mask = mkt_df.index > dates[-1]
        for col in mkt_df.columns:
            mkt_df.loc[fut_mask, col] = 999_999.0
        fut_m = pd.to_datetime(metrics_df["trade_date"]) > dates[-1]
        metrics_df.loc[fut_m, ["iv_30d_atm", "iv_1m_mny", "agg_volume", "agg_open_interest"]] = 999_999.0

    return mkt_df, metrics_df


class _FakeDAO:
    def __init__(self, mkt_df: pd.DataFrame | None, metrics_df: pd.DataFrame | None) -> None:
        self._mkt_df = mkt_df
        self._metrics_df = metrics_df
        self.market = self
        self.datasets = self

    def history(self, **kwargs: Any) -> DataResult[pd.DataFrame]:
        if self._mkt_df is None or self._mkt_df.empty:
            return DataResult(data=pd.DataFrame(), status=DataStatus.UNAVAILABLE)
        end = kwargs.get("end")
        df = self._mkt_df.copy()
        if end is not None:
            df = df.loc[df.index <= pd.Timestamp(end)]
        return DataResult(data=df, status=DataStatus.VALID)

    def load(self, dataset_id: Any, **kwargs: Any) -> DataResult[pd.DataFrame]:
        if self._metrics_df is None or self._metrics_df.empty:
            return DataResult(data=pd.DataFrame(), status=DataStatus.UNAVAILABLE)
        df = self._metrics_df.copy()
        filters = getattr(dataset_id, "filters", None) or kwargs.get("filters") or {}
        end_d = filters.get("end_date")
        if end_d is not None:
            df = df[pd.to_datetime(df["trade_date"]) <= pd.Timestamp(end_d)]
        return DataResult(data=df, status=DataStatus.VALID)


def test_flagging_accuracy_and_roll_free_volume():
    from src.analytics.commodities.overview_engine import CommodityOverviewEngine

    dates = _make_business_dates(270)
    mkt_df, metrics_df = _build_synthetic_frames(dates)
    eng = CommodityOverviewEngine(dao=_FakeDAO(mkt_df, metrics_df), cache_ttl_sec=0.0)
    res = eng.get_overview(as_of=dates[-1].date(), include_cot=False)

    assert res["rows"], "Expected populated overview rows"
    by_code = {r["code"]: r for r in res["rows"]}

    # CL1 should be #1 ranked CRITICAL with all 4 stress flags
    assert res["rows"][0]["code"] == "WTI"
    wti = by_code["WTI"]
    assert wti["alert_tier"] == "CRITICAL"
    assert {"PRICE SHOCK", "VOL SURGE", "IV SPIKE", "IV INVERTED"}.issubset(set(wti["flags"]))
    assert wti["vol_source"] == "Agg Vol"
    assert wti["iv_source"] == "BBG 30D IV"

    # GC1 quiet -> NORMAL
    gold = by_code["GOLD"]
    assert gold["alert_tier"] == "NORMAL"
    assert gold["flags"] == []

    # NG1 IV crush + OI build
    ng = by_code["NATGAS"]
    assert "IV CRUSH" in ng["flags"]
    assert "OI BUILD" in ng["flags"]

    # HG1 roll-collapsed front volume must be ignored in favor of steady Agg Vol
    cu = by_code["COPPER"]
    assert cu["vol_source"] == "Agg Vol"
    assert "VOL SURGE" not in cu["flags"]
    assert cu["rvol_20d"] == pytest.approx(1.0, abs=0.15)


def test_zero_mock_fail_closed_and_iv_fallback():
    from src.analytics.commodities.overview_engine import CommodityOverviewEngine

    dates = _make_business_dates(270)
    mkt_df, _ = _build_synthetic_frames(dates)
    # No commodity_market_metrics table data at all
    eng = CommodityOverviewEngine(dao=_FakeDAO(mkt_df, pd.DataFrame()), cache_ttl_sec=0.0)
    res = eng.get_overview(as_of=dates[-1].date(), include_cot=False)
    by_code = {r["code"]: r for r in res["rows"]}

    # WTI falls back to authentic OVX Index present in daily_prices
    assert by_code["WTI"]["iv_source"] == "OVX Index"
    assert by_code["WTI"]["iv_30d"] is not None

    # Copper has NO metrics row and NO fallback IV index -> MUST be None / N/A (Zero-Mock!)
    assert by_code["COPPER"]["iv_30d"] is None
    assert by_code["COPPER"]["iv_source"] == "N/A"
    assert res["status"] == DataStatus.DEGRADED

    # Empty DAO fails closed cleanly
    empty_eng = CommodityOverviewEngine(dao=_FakeDAO(pd.DataFrame(), pd.DataFrame()), cache_ttl_sec=0.0)
    empty_res = empty_eng.get_overview(as_of=dates[-1].date(), include_cot=False)
    assert empty_res["status"] == DataStatus.UNAVAILABLE
    assert empty_res["rows"] == []
    assert empty_res["warnings"]


def test_strict_pit_invariance_and_causal_sigma():
    from src.analytics.commodities.overview_engine import CommodityOverviewEngine
    from src.analytics.commodities.signals import compute_price_metrics

    dates = _make_business_dates(270)
    mkt_base, met_base = _build_synthetic_frames(dates, append_future_shock=False)
    mkt_fut, met_fut = _build_synthetic_frames(dates, append_future_shock=True)

    ref_date = dates[-1].date()
    r1 = CommodityOverviewEngine(dao=_FakeDAO(mkt_base, met_base), cache_ttl_sec=0.0).get_overview(
        as_of=ref_date, include_cot=False
    )
    r2 = CommodityOverviewEngine(dao=_FakeDAO(mkt_fut, met_fut), cache_ttl_sec=0.0).get_overview(
        as_of=ref_date, include_cot=False
    )
    assert r1["rows"] == r2["rows"], "Future +999,999 shock leaked into historical as_of snapshot!"

    # Verify causal 1D sigma uses trailing std ending at t-1 (not contaminated by day-t jump)
    s = pd.Series([100.0 * (1.0 + (0.005 if i % 2 == 0 else -0.005)) for i in range(60)], index=dates[:60])
    s_calm = s.copy()
    s_shock = s.copy()
    s_shock.iloc[-1] = s_shock.iloc[-2] * 1.10  # +10% shock on final day
    m_calm = compute_price_metrics(s_calm)
    m_shock = compute_price_metrics(s_shock)
    # If RV were contaminated by day-t +10% jump, sigma_1d would be capped around ~4.4;
    # causal trailing std ~0.005..0.01 yields sigma_1d > 8.0!
    assert m_shock["sigma_1d"] > 8.0
    assert abs(m_calm["sigma_1d"]) < 2.0


def test_ui_uses_aggrid_no_legacy_datatable_and_top_margin():
    import dash_ag_grid as dag
    from src.analytics.commodities.overview_engine import CommodityOverviewEngine
    from src.dash_app.components.commodity_overview_view import (
        build_commodity_overview_layout,
        build_drilldown_figure,
        build_radar_figure,
        build_overview_grid,
    )

    layout_tree = build_commodity_overview_layout()
    layout_str = str(layout_tree)
    assert "DataTable" not in layout_str
    assert "comm-ov-grid" in layout_str

    dates = _make_business_dates(270)
    mkt_df, metrics_df = _build_synthetic_frames(dates)
    payload = CommodityOverviewEngine(dao=_FakeDAO(mkt_df, metrics_df), cache_ttl_sec=0.0).get_overview(
        as_of=dates[-1].date(), include_cot=False
    )
    grid = build_overview_grid(payload["rows"])
    assert isinstance(grid, dag.AgGrid)

    radar_fig = build_radar_figure(payload["rows"], x_metric="sigma_1d", y_metric="rvol_20d")
    assert radar_fig.layout.margin.t >= 64

    drill_fig = build_drilldown_figure("WTI", payload)
    assert drill_fig.layout.margin.t >= 64
    assert len(drill_fig.data) >= 3

    # Unavailable payload renders gracefully without raising
    empty_fig = build_radar_figure([], x_metric="sigma_1d", y_metric="rvol_20d")
    assert empty_fig.layout.margin.t >= 64


def test_overview_defaults_to_db_only_allow_ingest_false():
    from src.analytics.commodities.overview_engine import CommodityOverviewEngine

    dates = _make_business_dates(270)
    mkt_df, metrics_df = _build_synthetic_frames(dates)
    calls: list[dict[str, Any]] = []

    class _EnsureDAO(_FakeDAO):
        def ensure_history(self, **kwargs: Any) -> DataResult[pd.DataFrame]:
            calls.append(dict(kwargs))
            return self.history(**kwargs)

    eng = CommodityOverviewEngine(dao=_EnsureDAO(mkt_df, metrics_df), cache_ttl_sec=0.0)
    eng.get_overview(include_cot=False)
    assert calls and calls[-1]["allow_ingest"] is False

    eng.get_overview(include_cot=False, allow_ingest=True)
    assert calls[-1]["allow_ingest"] is True


def test_ast_all_new_functions_max_50_lines():
    root = Path(__file__).resolve().parents[2]
    targets = [
        root / "src/analytics/commodities/universe.py",
        root / "src/analytics/commodities/signals.py",
        root / "src/analytics/commodities/overview_engine.py",
        root / "src/data/ingestion/commodity_metrics_ingest.py",
        root / "src/dash_app/components/commodity_overview_view.py",
    ]
    violations: list[str] = []
    for path in targets:
        assert path.is_file(), f"Missing target file: {path}"
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                length = (node.end_lineno or node.lineno) - node.lineno + 1
                if length > 50:
                    violations.append(f"{path.name}:{node.name}={length}L")
    assert not violations, f"Functions exceeding 50 lines: {violations}"
