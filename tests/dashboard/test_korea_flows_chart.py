import pandas as pd
from types import SimpleNamespace

from src.data.access import DataResult, DataStatus
from src.data.korea_flows.chart import prepare_krx_flow_frame, prepare_seibro_flow_frame
from src.data.korea_flows.kofia_fetcher import _parse_freesis_grid_cells
from src.data.korea_flows import seibro_fetcher
from src.data.korea_flows.seibro_fetcher import _parse_public_seibro_rows, _parse_scraped_settlement_rows, _portal_date
from src.data.korea_flows.seibro_fetcher import normalize_overseas_settlements
from src.dash_app.tabs import korea_flows_tab


def test_prepare_krx_flow_frame_keeps_expected_krw_billions_for_raw_values():
    frame = pd.DataFrame(
        {
            "trade_date": ["2026-08-06", "2026-08-07"],
            "foreign_net_flow": [-2_000_000_000_000, -865_000_000_000],
        }
    )

    prepared = prepare_krx_flow_frame(frame)

    assert prepared["flow_krw_bn"].tolist() == [-2000.0, -865.0]
    assert prepared["flow_krw"].tolist() == [-2_000_000_000_000, -865_000_000_000]


def test_prepare_krx_flow_frame_accepts_cached_krw_billion_values():
    frame = pd.DataFrame(
        {
            "date": ["2026-08-06", "2026-08-07"],
            "foreign_cash_krw": [-2000.0, -865.0],
        }
    )

    prepared = prepare_krx_flow_frame(frame)

    assert prepared[["trade_date", "flow_krw_bn"]].to_dict("records") == [
        {"trade_date": pd.Timestamp("2026-08-06"), "flow_krw_bn": -2000.0},
        {"trade_date": pd.Timestamp("2026-08-07"), "flow_krw_bn": -865.0},
    ]


def test_chart_2_plots_krw_billions_and_preserves_raw_hover_value(monkeypatch):
    monkeypatch.setattr(
        korea_flows_tab,
        "_load_krx_flow_frame",
        lambda start, end: pd.DataFrame(
            {
                "trade_date": ["2026-08-06", "2026-08-07"],
                "foreign_net_flow": [-2_000_000_000_000, -865_000_000_000],
            }
        ),
    )

    graph = korea_flows_tab.update_krx_flows(1)
    trace = graph.figure.data[0]

    assert list(trace.y) == [-2000.0, -865.0]
    assert trace.customdata.tolist() == [[-2_000_000_000_000], [-865_000_000_000]]
    assert graph.figure.layout.yaxis.title.text == "Foreign net flow (KRW bn)"


def test_krx_loader_does_not_accept_unavailable_dao_payload(monkeypatch):
    fake_dao = SimpleNamespace(
        datasets=SimpleNamespace(
            load=lambda *_args, **_kwargs: DataResult(
                data=pd.DataFrame({"foreign_net_flow": [999]}),
                status=DataStatus.UNAVAILABLE,
            )
        )
    )
    monkeypatch.setattr(
        korea_flows_tab,
        "dao",
        fake_dao,
    )
    monkeypatch.setattr(
        "src.data.korea_flows.cache.read_data",
        lambda *_args, **_kwargs: pd.DataFrame(
            {"date": ["2026-08-07"], "foreign_cash_krw": [-865.0]}
        ),
    )

    loaded = korea_flows_tab._load_krx_flow_frame("2026-08-06", "2026-08-07")

    assert loaded["foreign_cash_krw"].tolist() == [-865.0]


def test_seibro_normalization_preserves_negative_repatriation_days():
    frame = pd.DataFrame(
        {
            "frcrScrtDpsgStlDt": ["20260806", "20260806", "20260807"],
            "frcrScrtBuyAmt": ["1,000", "500", "100"],
            "frcrScrtSellAmt": ["250", "2,000", "900"],
        }
    )

    prepared = normalize_overseas_settlements(frame)

    assert prepared["outbound_net_flow"].tolist() == [-750.0, -800.0]


def test_seibro_portal_date_accepts_compact_fetcher_dates():
    assert _portal_date("20260806") == "2026/08/06"
    assert _portal_date("2026-08-07") == "2026/08/07"


def test_seibro_live_result_is_written_to_cache(monkeypatch):
    frame = pd.DataFrame(
        {
            "date": pd.to_datetime(["2026-08-07"]),
            "buy_amount": [100.0],
            "sell_amount": [900.0],
            "outbound_net_flow": [-800.0],
        }
    )
    writes = []
    monkeypatch.setattr(
        "src.data.korea_flows.cache.read_data",
        lambda *_args, **_kwargs: pd.DataFrame(),
    )
    monkeypatch.setattr(
        "src.data.korea_flows.cache.upsert_data",
        lambda source, category, value: writes.append((source, category, value.copy())),
    )
    monkeypatch.setattr(
        "src.data.korea_flows.seibro_fetcher.fetch_outbound_flows",
        lambda *_args, **_kwargs: frame,
    )
    class _FakeDAO:
        class datasets:
            @staticmethod
            def load(*args, **kwargs):
                return type("Res", (), {"data": pd.DataFrame()})()

    monkeypatch.setattr(korea_flows_tab, "dao", _FakeDAO())
    monkeypatch.setattr(korea_flows_tab, "unified_dao", _FakeDAO())

    loaded = korea_flows_tab._load_seibro_flow_frame("2026-08-06", "2026-08-07")

    assert loaded["outbound_net_flow"].tolist() == [-800.0]
    assert len(writes) == 1
    assert writes[0][0:2] == ("seibro", "outbound_flows")


def test_legacy_seibro_fallback_uses_range_query(monkeypatch):
    calls = []

    class Response:
        def raise_for_status(self):
            return None

        def json(self):
            return {"response": {"body": {"items": {"item": {"date": "20260807"}}}}}

    class Session:
        def get(self, url, *, params, timeout):
            calls.append((url, params, timeout))
            return Response()

    monkeypatch.setattr(seibro_fetcher.requests, "Session", Session)

    result = seibro_fetcher._fetch_overseas_settlements_legacy("20260806", "20260807", "key")

    assert len(result) == 1
    assert calls[0][1]["searchBgnDe"] == "20260806"
    assert calls[0][1]["searchEndDe"] == "20260807"
    assert "frcrScrtDpsgStlDt" not in calls[0][1]


def test_seibro_chart_frame_does_not_apply_absolute_value():
    frame = pd.DataFrame(
        {
            "date": ["2026-08-06", "2026-08-07"],
            "outbound_net_flow": [-2_000, 865],
        }
    )

    prepared = prepare_seibro_flow_frame(frame)

    assert prepared["outbound_net_flow"].tolist() == [-2_000, 865]


def test_seibro_callback_plots_signed_outbound_values(monkeypatch):
    monkeypatch.setattr(
        korea_flows_tab,
        "_load_seibro_flow_frame",
        lambda start, end: pd.DataFrame(
            {
                "date": ["2026-08-06", "2026-08-07"],
                "outbound_net_flow": [-2_000, 865],
            }
        ),
    )

    graph = korea_flows_tab.update_outbound_flows(1)

    assert list(graph.figure.data[0].y) == [-2_000, 865]
    assert graph.figure.layout.yaxis.title.text == "Net outbound flow (buy - sell; API units)"


def test_market_snapshot_reads_dao_history_and_has_no_static_fallback(monkeypatch):
    def history(*, symbols, **_kwargs):
        symbol = symbols[0]
        return SimpleNamespace(
            data=pd.DataFrame(
                {
                    (symbol, "close_price"): [100.0, 101.5],
                }
            )
        )

    monkeypatch.setattr(
        korea_flows_tab,
        "dao",
        SimpleNamespace(market=SimpleNamespace(history=history)),
    )

    children = korea_flows_tab._load_market_snapshot()
    rendered = str(children)

    assert "101.50" in rendered
    assert "Δ +1.50" in rendered
    assert "2,600.00" not in rendered
    assert "1,350.00" not in rendered


def test_retail_callback_reports_missing_live_source_without_mock_data(monkeypatch):
    monkeypatch.setattr(
        korea_flows_tab,
        "_load_retail_frame",
        lambda *_args: (pd.DataFrame(), "live source unavailable"),
    )

    alert = korea_flows_tab.update_retail_flows(1)

    assert alert.children == "Retail positioning unavailable: live source unavailable."
    assert "2,600.00" not in str(alert)


def test_freesis_scraper_parser_reads_daily_margin_values():
    parsed = _parse_freesis_grid_cells(
        ["2026/08/07", "29,230,368", "23,099,946", "6,130,422", "2026/08/06", "28,794,010"],
        "2026-08-06",
        "2026-08-07",
    )

    assert parsed[["date", "value"]].to_dict("records") == [
        {"date": pd.Timestamp("2026-08-06"), "value": 28794010.0},
        {"date": pd.Timestamp("2026-08-07"), "value": 29230368.0},
    ]


def test_seibro_scraper_parser_keeps_buy_and_sell_signed_inputs():
    parsed = _parse_scraped_settlement_rows(
        ["기준일", "매수결제금액", "매도결제금액"],
        [["2026/08/06", "1,000", "2,000"], ["2026/08/07", "500", "100"]],
    )

    assert parsed.to_dict("records") == [
        {"date": "2026/08/06", "buy_amount": "1,000", "sell_amount": "2,000"},
        {"date": "2026/08/07", "buy_amount": "500", "sell_amount": "100"},
    ]


def test_unicode_safe_seibro_parser_handles_public_portal_headers():
    parsed = _parse_public_seibro_rows(
        ["기준일", "매수결제금액", "매도결제금액"],
        [["2026/08/06", "1,000", "2,000"]],
    )

    assert parsed.to_dict("records") == [
        {"date": "2026/08/06", "buy_amount": "1,000", "sell_amount": "2,000"},
    ]
