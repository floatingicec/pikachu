# -*- coding: utf-8 -*-
"""Zero-mock live-DAO integration tests for P2-D2 routes:
/data-ingestion, /logs, /tagents, /kronos, /variable-workshop, /recreate.

All data-access and analytical assertions execute against live UnifiedDAO / MariaDB
(pikachu_v2) with realistic institutional market inputs.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import math

from dash import dcc

from src.data.access.types import DataResult, DataStatus


def _walk_components(node) -> list:
    found = [node]
    children = getattr(node, "children", None)
    if isinstance(children, (list, tuple)):
        for c in children:
            found.extend(_walk_components(c))
    elif children is not None and not isinstance(children, (str, int, float, bool)):
        found.extend(_walk_components(children))
    return found


def _flatten_text(node) -> str:
    if node is None:
        return ""
    if isinstance(node, (str, int, float, bool)):
        return str(node)
    parts = []
    if hasattr(node, "data") and isinstance(getattr(node, "data"), list):
        parts.append(str(getattr(node, "data")))
    children = getattr(node, "children", None)
    if isinstance(children, (list, tuple)):
        for c in children:
            parts.append(_flatten_text(c))
    elif children is not None:
        parts.append(_flatten_text(children))
    return " ".join(p for p in parts if p)


def test_uat099_data_ingestion_live_provenance_and_watchdog():
    from src.dash_app.components.freshness_badge import render_freshness_badge
    from src.dash_app.tabs import data_ingestion_tab

    # 1. Realistic HK (UTC+8) ingestion timestamp conversion to UTC
    hk_tz = timezone(timedelta(hours=8))
    ingested_hk = datetime(2026, 12, 1, 17, 5, tzinfo=hk_tz)
    res = DataResult(
        data=3_379_097,
        status=DataStatus.DEGRADED,
        as_of=date(2026, 12, 1),
        source="pikachu_v2.daily_prices",
        sla_status="ON_TIME",
        ingested_at=ingested_hk,
    )
    badge_txt = _flatten_text(render_freshness_badge("market.daily_prices", res, "test-btn"))
    assert "2026-12-01" in badge_txt
    assert "09:05 UTC" in badge_txt
    assert "17:05 UTC" not in badge_txt
    assert "LIVE / FRESH" not in badge_txt

    # 2. Live DB readiness matrix + Watchdog panel probe
    readiness = data_ingestion_tab.refresh_readiness_badges(0, 0)
    labels = readiness[:8]
    colors = readiness[8:16]
    assert len(labels) == 8
    assert any(("PARTIAL" in lbl or "WATCHDOG WARN" in lbl or "SPARSE" in lbl) for lbl in labels)
    assert any(c == "warning" for c in colors)

    banner_txt = _flatten_text(readiness[-1])
    assert "As-Of: 2026-" in banner_txt
    assert "UTC" in banner_txt
    assert "LIVE / FRESH" not in banner_txt

    wd_body, _ = data_ingestion_tab._execute_and_render_watchdog(None)
    wd_txt = _flatten_text(wd_body)
    assert "Open Gap Alerts:" in wd_txt
    assert "Tier 1" in wd_txt


def test_uat100_logs_live_and_realistic_traceback_grouping(tmp_path):
    from src.dash_app.components.page_doc_banner import get_page_doc
    from src.dash_app.tabs import system_logs_tab

    # 1. Real workstation logs check (zero mocking)
    records, summary = system_logs_tab.fetch_structured_logs()
    assert len(records) > 0
    assert summary["total"] == len(records)
    live_ts = [str(r["timestamp"]).replace(",", ".") for r in records[:25]]
    assert live_ts == sorted(live_ts, reverse=True)

    # 2. Realistic multi-line traceback grouping over two log files
    audit_log = tmp_path / "system_audit.log"
    audit_log.write_text(
        "\n".join(
            [
                "2026-12-01 08:12:00.150 | INFO     | src.dash_app.router:display_page:102 - Route /rates mounted",
                "2026-12-01 08:15:30.420 | ERROR    | src.data.access.query:_refresh:450 - Bloomberg feed timeout",
                "Traceback (most recent call last):",
                '  File "src/data/access/query.py", line 450, in _refresh',
                "    batch = provider.fetch_history(canonical_request)",
                "TimeoutError: Primary provider timed out after 30s",
            ]
        ),
        encoding="utf-8",
    )
    err_log = tmp_path / "dash_err.log"
    err_log.write_text(
        "2026-12-01 08:20:10.900 | WARNING  | src.data.access.watchdog:sweep:215 - Tier 1 gap alert active\n",
        encoding="utf-8",
    )
    orig_sources = system_logs_tab.LOG_SOURCES
    try:
        system_logs_tab.LOG_SOURCES = [audit_log, err_log]
        grp_records, grp_summary = system_logs_tab.fetch_structured_logs()
    finally:
        system_logs_tab.LOG_SOURCES = orig_sources

    assert grp_summary["total"] == 3
    grp_ts = [r["timestamp"] for r in grp_records]
    assert grp_ts == sorted(grp_ts, reverse=True)
    err_rec = [r for r in grp_records if r["level"] == "ERROR"][0]
    assert err_rec["timestamp"] == "2026-12-01 08:15:30.420"
    assert "TimeoutError: Primary provider timed out after 30s" in err_rec["message"]

    # 3. Breadcrumb under SYSTEM & UTILITIES
    doc = get_page_doc("/logs")
    assert doc["group_label"] == "SYSTEM & UTILITIES"


def test_uat101_uat102_tagents_live_dao_distinct_assets_and_guardrail():
    from src.dash_app.tabs import tagents_tab

    res_map = {}
    for tk in ("NVDA", "AAPL", "USDJPY Curncy"):
        ui, payload = tagents_tab.run_tagents(
            n_clicks=1,
            ticker=tk,
            as_of_date="2026-12-01",
            provider="active",
            mode="quant",
            rounds=2,
        )
        assert payload["data_status"] in (DataStatus.VALID.value, DataStatus.DEGRADED.value)
        assert payload["research_only"] is True
        assert payload["can_execute_trade"] is False
        metrics = payload["evidence_packet"]["price_metrics"]
        assert math.isfinite(metrics["last_price"])
        assert math.isfinite(metrics["rsi_14"])
        assert math.isfinite(metrics["realized_vol_20d_ann"])
        assert len(payload["debate_history"]) == 2
        assert len(payload["scorecard"]) == 5

        txt = _flatten_text(ui)
        assert "Research & Staging Only" in txt
        assert "research-only" in txt.lower()
        for forbidden in ("68.5", "72x", "+120% YoY", "EXECUTE LONG"):
            assert forbidden not in txt
        res_map[tk] = (payload["canonical_ticker"], metrics["last_price"], metrics["rsi_14"], metrics["realized_vol_20d_ann"])

    assert res_map["NVDA"][0] == "NVDA US Equity"
    assert res_map["AAPL"][0] == "AAPL US Equity"
    assert res_map["USDJPY Curncy"][0] == "USDJPY Curncy"
    assert res_map["NVDA"][1] != res_map["AAPL"][1] != res_map["USDJPY Curncy"][1]
    assert res_map["NVDA"][2] != res_map["AAPL"][2]


def test_uat103_kronos_live_dao_forecasts_across_asset_classes():
    from src.dash_app.tabs import kronos_tab

    assert len(kronos_tab.KRONOS_TICKER_OPTIONS) >= 12
    values = {opt["value"] for opt in kronos_tab.KRONOS_TICKER_OPTIONS}
    assert {"EURUSD Curncy", "USGG10YR Index", "SPX Index", "AAPL US Equity", "SPY US Equity"}.issubset(values)

    cases = [
        ("EURUSD Curncy", "", 200, 15),
        ("USGG10YR Index", "", 180, 20),
        ("SPX Index", "", 200, 15),
        ("EURUSD Curncy", "SPY", 180, 10),
        ("EURUSD Curncy", "AAPL", 180, 10),
    ]
    for tk, custom, lb, pred in cases:
        out = kronos_tab.run_ai_forecast(
            n_clicks=None,
            ticker=tk,
            engine_type="nixtla",
            model_name="AutoARIMA",
            lookback=lb,
            predict_days=pred,
            temperature=1.0,
            samples=3,
            custom_ticker=custom,
        )
        txt = _flatten_text(out)
        assert "DataStatus.UNAVAILABLE" not in txt
        assert "LAST SPOT PRICE" in txt
        assert "TARGET PRICE" in txt
        graphs = [c for c in _walk_components(out) if isinstance(c, dcc.Graph)]
        assert len(graphs) == 1
        fig = graphs[0].figure
        assert len(fig.data) >= 4
        fc_y = list(fig.data[-1].y)
        assert len(fc_y) == pred
        assert all(math.isfinite(float(v)) for v in fc_y)


def test_uat107_variable_workshop_live_dao_snapshots_and_transforms():
    from src.dash_app.tabs import variable_workshop_tab as vw

    for uni, expected_sym in (("US Rates & Spreads", "USGG10YR Index"), ("Asia Equities", "HSI Index")):
        snap = vw.load_snapshot(uni)
        txt = _flatten_text(snap)
        assert expected_sym in txt
        assert "Universe Reference" not in txt
        assert "DataStatus." in txt

    chart = vw.render_explorer_chart(1, ["USGG10YR Index", "USGG2YR Index"], 90, False, False)
    graphs = [c for c in _walk_components(chart) if isinstance(c, dcc.Graph)]
    assert len(graphs) == 1
    assert len(graphs[0].figure.data) == 2

    preview_fig, ser_dict, style, save_name = vw.preview_transformation(
        1, "USGG10YR Index", "Z-Score", 30, 10, 30, 5, 0.01, 0.99
    )
    assert save_name == "USGG10YR_Z-Score"
    assert isinstance(ser_dict, dict) and len(ser_dict) > 50
    assert style == {"display": "block"}
    p_graphs = [c for c in _walk_components(preview_fig) if isinstance(c, dcc.Graph)]
    assert len(p_graphs) == 1 and len(p_graphs[0].figure.data) == 2


def test_uat108_recreate_live_spec_and_system_header():
    from src.dash_app.components.page_doc_banner import get_page_doc
    from src.dash_app.tabs import recreate_tab

    comp = recreate_tab.layout()
    txt = _flatten_text(comp)
    assert "```mermaid" not in txt
    assert "SYSTEM ARCHITECTURE TOPOLOGY (RENDERED)" in txt
    assert "EXECUTION WORKFLOW DIAGRAM (RENDERED)" in txt

    md_comp = [c for c in _walk_components(comp) if getattr(c, "id", None) == "recreate-markdown-body"]
    assert len(md_comp) == 1
    assert "recreate-md-viewer" in (md_comp[0].className or "")

    doc = get_page_doc("/recreate")
    assert doc["group_label"] == "SYSTEM & UTILITIES"
    assert ("DOC", "STATIC SPEC") in doc["pills"]
    assert ("STATUS", "LIVE") not in doc["pills"]
