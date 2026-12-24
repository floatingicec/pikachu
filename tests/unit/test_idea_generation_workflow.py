# -*- coding: utf-8 -*-
"""Unit & live verification tests for Phase 1 Idea Generation Workflow:
Scanner -> 1-Click Jump -> Backtester (Strategy & FX Vol) / Live MTM Trade Tracker.
"""
from __future__ import annotations

from contextlib import contextmanager
import json
from types import SimpleNamespace

import dash
import pandas as pd
from plotly.utils import PlotlyJSONEncoder
import pytest
from sqlalchemy import create_engine

from src.core.trade_ticket import (
    TradeTicket,
    extract_active_ticket,
    merge_ticket_into_global_state,
)
from src.dash_app.components.idea_handoff_bar import (
    build_idea_handoff_bar,
    execute_handoff_action,
)
from src.dash_app.components.trade_tracker_view import (
    build_trade_tracker_layout,
    render_trade_tracker_body,
)
from src.data.access.trade_tracker_repo import (
    delete_tracked_idea,
    list_tracked_ideas,
    summarize_tracker_performance,
    update_tracked_idea,
    upsert_tracked_idea,
)


class _StubDAO:
    """Hermetic in-memory SQLite + mock market history DAO for unit testing Trade Tracker."""

    def __init__(self, marks: dict[str, float] | None = None) -> None:
        self._engine = create_engine("sqlite:///:memory:")
        self._marks = marks or {"EURUSD Curncy": 1.1000, "USGG10YR Index": 4.20}
        self.market = self
        self.trading = self

    @contextmanager
    def canonical_connection(self):
        with self._engine.connect() as conn:
            yield conn

    @contextmanager
    def canonical_transaction(self):
        with self._engine.begin() as conn:
            yield conn

    def ensure_history(self, symbols, start, end, fields=("close_price",), allow_ingest=False):
        idx = pd.to_datetime(["2026-12-22"])
        data = {s: [self._marks[s]] for s in symbols if s in self._marks}
        return SimpleNamespace(data=pd.DataFrame(data, index=idx))

    def upsert_tracked_idea(self, ticket, *, status=None, review_note=None):
        return upsert_tracked_idea(self, ticket, status=status, review_note=review_note)

    def tracked_ideas(self, *, status=None, source_tab=None, limit=200, enrich_mtm=True):
        return list_tracked_ideas(self, status=status, source_tab=source_tab, limit=limit, enrich_mtm=enrich_mtm)

    def update_tracked_idea(self, ticket_id, **kwargs):
        return update_tracked_idea(self, ticket_id, **kwargs)


def test_trade_ticket_v2_roundtrip_and_routing():
    # Linear spot FX ticket -> routes to /backtest
    t_spot = TradeTicket(
        symbol="EURUSD",
        direction="LONG",
        entry_level=1.0800,
        strategy="FX Carry Momentum",
        source_tab="trade_scanner_tab",
        signal_snapshot={"z_score": 1.85},
    )
    assert t_spot.backtest_target == "strategy"
    assert t_spot.backtest_route() == "/backtest"
    assert t_spot.canonical_ticker() == "EURUSD Curncy"
    pf_s = t_spot.to_strategy_backtest_prefill()
    assert pf_s["symbol"] == "EURUSD Curncy"
    assert pf_s["strategy"] == "fx_carry_momentum"

    # ERKO FX option ticket -> routes to /fxvol?tab=tab-vol-backtest
    t_opt = TradeTicket(
        symbol="EURUSD Curncy",
        instrument_type="erko",
        direction="LONG",
        entry_level=1.0800,
        source_tab="fxvol_options_scanner",
        option_spec={"side": "CALL", "tenor": "3M", "strike_otm_pct": 0.5, "barrier_otm_pct": 2.0},
    )
    assert t_opt.backtest_target == "fx_vol"
    assert t_opt.backtest_route() == "/fxvol?tab=tab-vol-backtest"
    pf_o = t_opt.to_fx_vol_backtest_prefill()
    assert pf_o["pair"] == "EURUSD"
    assert pf_o["structure"] == "RKO Call"
    assert pf_o["tenor"] == "3M"
    assert pf_o["strike_otm_pct"] == 0.5
    assert pf_o["barrier_otm_pct"] == 2.0

    # Round-trip through global-state
    gs = merge_ticket_into_global_state(None, t_opt)
    restored = extract_active_ticket(gs)
    assert restored is not None
    assert restored.instrument_type == "erko"
    assert restored.option_spec["barrier_otm_pct"] == 2.0


def test_trade_tracker_repo_crud_live_mtm_and_attribution():
    da = _StubDAO(marks={"EURUSD Curncy": 1.1016, "USGG10YR Index": 4.10})
    t_fx = TradeTicket(
        symbol="EURUSD",
        direction="LONG",
        entry_level=1.0800,
        strategy="carry",
        source_tab="trade_scanner_tab",
        backtest_summary={"sharpe": 1.45, "hit_rate_pct": 62.0, "max_dd_pct": -4.2},
    )
    t_rates = TradeTicket(
        symbol="USGG10YR Index",
        asset_class="rates",
        direction="LONG",  # Receive -> gains when yield drops 4.30 -> 4.10 (+20 bps)
        entry_level=4.30,
        strategy="pca_3f_rv",
        source_tab="rates_rv_scanner_tab",
    )
    upsert_tracked_idea(da, t_fx, status="Watching")
    upsert_tracked_idea(da, t_rates, status="Live")

    df = list_tracked_ideas(da, enrich_mtm=True)
    assert len(df) == 2

    fx_row = df[df["ticket_id"] == t_fx.ticket_id].iloc[0]
    assert fx_row["mtm_pnl_pct"] == pytest.approx(2.0, abs=0.01)
    assert "SR 1.45" in fx_row["backtest_badge"]
    assert "Hit 62%" in fx_row["backtest_badge"]

    rt_row = df[df["ticket_id"] == t_rates.ticket_id].iloc[0]
    assert rt_row["mtm_pnl_bps"] == pytest.approx(20.0, abs=0.05)

    assert update_tracked_idea(da, t_fx.ticket_id, status="Closed", exit_level=1.0908, review_note="Took profit")
    df2 = list_tracked_ideas(da, enrich_mtm=True)
    fx_closed = df2[df2["ticket_id"] == t_fx.ticket_id].iloc[0]
    assert fx_closed["status"] == "Closed"
    assert fx_closed["mtm_pnl_pct"] == pytest.approx(1.0, abs=0.01)

    perf = summarize_tracker_performance(df2)
    assert perf["counts"]["Closed"] == 1
    assert perf["counts"]["Live"] == 1
    assert perf["win_rate_pct"] == pytest.approx(100.0)
    assert len(perf["by_source"]) == 2

    # Strict JSON rendering of Trade Tracker layout
    ui = build_trade_tracker_layout(data_access=da)
    js = json.dumps(ui, cls=PlotlyJSONEncoder, allow_nan=False)
    assert "tt-ideas-ag-grid" in js
    assert t_fx.ticket_id in js

    assert delete_tracked_idea(da, t_fx.ticket_id) is True
    assert len(list_tracked_ideas(da, enrich_mtm=False)) == 1


def test_handoff_bar_actions_route_linear_and_option_tickets():
    da = _StubDAO()
    t_opt = TradeTicket(
        symbol="USDJPY Curncy",
        instrument_type="digital",
        direction="LONG",
        entry_level=150.0,
        source_tab="fxvol_options_scanner",
        option_spec={"side": "CALL", "tenor": "3M", "strike_otm_pct": 1.0},
    )
    bar = build_idea_handoff_bar("fxopt", initial_ticket=t_opt.to_dict())
    bar_js = json.dumps(bar, cls=PlotlyJSONEncoder, allow_nan=False)
    assert "fxopt-handoff-bt-btn" in bar_js
    assert "fxopt-handoff-track-btn" in bar_js

    # 1. Backtest jump routes FX option ticket directly to /fxvol?tab=tab-vol-backtest
    gs, path, search, _ = execute_handoff_action("backtest", t_opt.to_dict(), None, data_access=da)
    assert path == "/fxvol"
    assert search == "?tab=tab-vol-backtest"
    assert extract_active_ticket(gs).ticket_id == t_opt.ticket_id

    # 2. Track Idea saves to DAO without navigating away
    _, path_t, search_t, _ = execute_handoff_action("track", t_opt.to_dict(), gs, data_access=da)
    assert path_t is dash.no_update
    assert search_t is dash.no_update
    assert len(da.tracked_ideas(enrich_mtm=False)) == 1

    # 3. Track & Open jumps to /funnel?tab=tab-tracker
    _, path_to, search_to, _ = execute_handoff_action("track_open", t_opt.to_dict(), gs, data_access=da)
    assert path_to == "/funnel"
    assert search_to == "?tab=tab-tracker"


def test_backtest_and_fxvol_hydration_callbacks():
    from src.dash_app.tabs import backtest_tab, fxvol_tab

    # Single-asset backtester hydration
    t_lin = TradeTicket(
        symbol="EURUSD",
        direction="LONG",
        strategy="FX Carry",
        source_tab="trade_scanner_tab",
    )
    gs_lin = merge_ticket_into_global_state(None, t_lin)
    opts, sym, strat, start_d, end_d, banner = backtest_tab.hydrate_single_backtester_from_global_ticket(
        gs_lin,
        [{"label": "SPX Index", "value": "SPX Index"}],
        [{"label": "FX Carry Momentum", "value": "fx_carry_momentum"}],
    )
    assert sym == "EURUSD Curncy"
    assert any(o["value"] == "EURUSD Curncy" for o in opts)
    assert strat == "fx_carry_momentum"
    assert start_d < end_d
    assert "trade_scanner_tab" in str(banner)

    # FX Vol Backtester URL + ticket hydration
    t_opt = TradeTicket(
        symbol="EURUSD Curncy",
        instrument_type="erko",
        direction="LONG",
        source_tab="fxvol_options_scanner",
        option_spec={"side": "CALL", "tenor": "3M", "strike_otm_pct": 0.5, "barrier_otm_pct": 2.0},
    )
    gs_opt = merge_ticket_into_global_state(None, t_opt)
    active_tab, prefill = fxvol_tab.sync_fxv_tab_from_url_handoff("?tab=tab-vol-backtest", gs_opt)
    assert active_tab == "tab-vol-backtest"
    assert prefill["pair"] == "EURUSD"
    assert prefill["structure"] == "RKO Call"
    assert prefill["tenor"] == "3M"


def test_live_mariadb_tracked_ideas_roundtrip_and_cleanup():
    """Verify live MariaDB tracked_trade_ideas table creation, live MTM enrichment, and clean delete."""
    from src.data import unified_dao

    tk = TradeTicket(
        symbol="EURUSD",
        direction="LONG",
        entry_level=1.0600,
        strategy="smoke_test_carry",
        source_tab="trade_scanner_tab",
        ticket_id="smoke_wf_001",
    )
    try:
        unified_dao.trading.upsert_tracked_idea(tk, status="Watching")
        df = unified_dao.trading.tracked_ideas(enrich_mtm=True)
        hit = df[df["ticket_id"] == "smoke_wf_001"]
        assert len(hit) == 1
        row = hit.iloc[0]
        assert row["live_mark"] is not None and float(row["live_mark"]) > 0.5
        assert row["mtm_pnl_pct"] is not None
    finally:
        unified_dao.trading.delete_tracked_idea("smoke_wf_001")


def test_phase2_rates_rv_and_seasonality_handoffs_and_idle_ready_badges():
    from src.dash_app.tabs import backtest_tab, monte_carlo_tab, portfolio_tab, rates_rv_scanner_tab, seasonality_tab

    # 1. Idle Ready badges (zero false-alarm DataStatus.UNAVAILABLE on cold initial layout)
    for name, node in [
        ("backtest", backtest_tab._build_default_backtest_view()),
        ("monte_carlo", monte_carlo_tab._default_mc_dist_fig()),
        ("portfolio", portfolio_tab._render_blotter_table(pd.DataFrame())),
    ]:
        js = json.dumps(node, cls=PlotlyJSONEncoder, allow_nan=False)
        assert "DataStatus.UNAVAILABLE" not in js, f"{name} still emits false-alarm DataStatus.UNAVAILABLE"
        assert "Ready" in js, f"{name} missing Ready label"

    # 2. Rates RV Phase 2 handoff bar + bar-click sync
    t_map = {
        "TENOR||10Y": TradeTicket(symbol="USOSFR10 Curncy", asset_class="rates", direction="LONG", source_tab="rates_rv_scanner_tab").to_dict(),
        "FLY||2s5s10s": TradeTicket(symbol="USD 2s5s10s (USD-IRS)", asset_class="rates", instrument_type="fly", direction="SHORT", source_tab="rates_rv_scanner_tab").to_dict(),
    }
    res_dd = rates_rv_scanner_tab.sync_rates_rv_handoff_ticket("FLY||2s5s10s", None, t_map)
    assert res_dd["instrument_type"] == "fly"
    assert res_dd["direction"] == "SHORT"

    # 3. Seasonality Phase 2 handoff selector sync
    s_map = {
        "0||EURUSD Curncy||Dec 24 -> Jan 23": TradeTicket(
            symbol="EURUSD Curncy", asset_class="fx", direction="LONG", source_tab="seasonality_tab", strategy="seasonality_30d"
        ).to_dict(),
    }
    res_seas = seasonality_tab.sync_seasonality_handoff_ticket("0||EURUSD Curncy||Dec 24 -> Jan 23", s_map)
    assert res_seas["symbol"] == "EURUSD Curncy"
    assert res_seas["source_tab"] == "seasonality_tab"

    # 4. Live briefing scan emits strict JSON with Seasonality 1-click handoff bar + /trade-idea-funnel alias
    from src.dash_app import router
    assert router.TAB_MAP.get("/trade-idea-funnel") == "trade_idea_funnel_tab"
    br_out = seasonality_tab.run_briefing_scan(1, "FX", "__ALL__", "Sharpe", "active_first")
    br_js = json.dumps(br_out, cls=PlotlyJSONEncoder, allow_nan=False)
    assert "seas-handoff-bt-btn" in br_js
    assert "seas-br-handoff-select" in br_js
