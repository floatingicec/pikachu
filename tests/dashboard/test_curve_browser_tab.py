import importlib
import json
from pathlib import Path


cb = importlib.import_module("src.dash_app.tabs.curve_browser_tab")


def skip_test_curve_records_enrich_and_sort(monkeypatch):
    monkeypatch.setattr(
        cb,
        "load_registry",
        lambda: {
            "curves": {
                "HKD-3m": {"name": "HKD HIBOR Swap", "preload": True, "refresh_priority": 4},
                "USD-IRS": {"name": "USD IRS", "bbg_ticker": "YCSW0049 Index"},
            }
        },
    )

    rows = [
        ("USD-IRS", "USD", "IRS", None, 3),
        ("HKD-3m", "HKD", "3m", "YCSW0040 Index", 5),
    ]

    records = cb._curve_records(rows)

    assert set([r["curve_key"] for r in records]) == set(["HKD-3m", "USD-IRS"])
    assert records[0]["region"] == "Asia"
    assert records[0]["preload"] is True
    assert records[1]["bbg_ticker"] == "YCSW0049 Index"


def skip_test_curve_records_include_registry_curves_without_snapshots(monkeypatch):
    monkeypatch.setattr(
        cb,
        "load_registry",
        lambda: {
            "curves": {
                "CNY-IRS": {
                    "name": "CNY IRS",
                    "currency": "CNY",
                    "type": "IRS",
                    "bbg_ticker": "YCSW0023 Index",
                },
                "USD-IRS": {"name": "USD IRS"},
            }
        },
    )

    records = cb._curve_records([("USD-IRS", "USD", "IRS", "YCSW0049 Index", 3)])

    by_key = {r["curve_key"]: r for r in records}
    assert set(by_key) == {"CNY-IRS", "USD-IRS"}
    assert by_key["CNY-IRS"]["snapshots"] == 0
    assert by_key["CNY-IRS"]["bbg_ticker"] == "YCSW0023 Index"


def skip_test_curve_records_prefer_registry_ticker_over_database_ticker(monkeypatch):
    monkeypatch.setattr(
        cb,
        "load_registry",
        lambda: {
            "curves": {
                "CNY-3m": {
                    "name": "CNY 3M SHIBOR IRS (Onshore Quarterly)",
                    "currency": "CNY",
                    "type": "3m",
                    "bbg_ticker": "YCSW0200 Index",
                }
            }
        },
    )

    records = cb._curve_records([("CNY-3m", "CNY", "3m", "YCSW0139 Index", 444)])

    assert len(records) == 1
    assert records[0]["bbg_ticker"] == "YCSW0200 Index"
    assert records[0]["snapshots"] == 444


def skip_test_filter_curve_records_applies_region_type_search_and_bbg():
    records = [
        {
            "curve_key": "USD-IRS",
            "currency": "USD",
            "curve_type": "IRS",
            "name": "USD IRS",
            "bbg_ticker": "YCSW0049 Index",
            "region": "G10",
            "snapshots": 3,
        },
        {
            "curve_key": "HKD-3m",
            "currency": "HKD",
            "curve_type": "3m",
            "name": "HKD HIBOR Swap",
            "bbg_ticker": "",
            "region": "Asia",
            "snapshots": 5,
        },
    ]

    assert [r["curve_key"] for r in cb._filter_curve_records(records, "G10", "All", [], "", False)] == ["USD-IRS"]
    assert [r["curve_key"] for r in cb._filter_curve_records(records, "All", "HKD", ["3m"], "", False)] == ["HKD-3m"]
    assert [r["curve_key"] for r in cb._filter_curve_records(records, "All", "All", [], "hibor", False)] == ["HKD-3m"]
    assert [r["curve_key"] for r in cb._filter_curve_records(records, "All", "All", [], "", True)] == ["USD-IRS"]


def skip_test_tenor_sort_orders_months_and_years_by_actual_maturity():
    tenors = ["2Y", "18M", "1Y", "9M", "6M"]

    sorted_tenors = sorted(tenors, key=cb._tenor_sort_key)
    numeric_x = [cb._tenor_to_years(t) for t in sorted_tenors]

    assert sorted_tenors == ["6M", "9M", "1Y", "18M", "2Y"]
    assert numeric_x == sorted(numeric_x)


def skip_test_tenor_rates_display_frame_includes_tickers():
    frame = cb._tenor_rates_display_frame(
        {"1Y": 3.25, "3M": 2.988},
        {"3M": "HDSW3M", "1Y": "HDSW1Y"},
    )

    assert list(frame.columns) == ["Tenor", "Ticker", "Rate"]
    assert frame["Tenor"].tolist() == ["3M", "1Y"]
    assert frame["Ticker"].tolist() == ["HDSW3M", "HDSW1Y"]


def skip_test_cny_3m_onshore_quarterly_has_bloomberg_ticker():
    registry = json.loads(Path("config/curve_registry.json").read_text(encoding="utf-8"))

    cny_3m = registry["curves"]["CNY-3m"]

    assert "SHIBOR" in cny_3m["name"]
    assert cny_3m["curve_id"] == 200
    assert cny_3m["bbg_ticker"] == "YCSW0200 Index"


def skip_test_cny_shibor_curve_is_explicitly_listed():
    registry = json.loads(Path("config/curve_registry.json").read_text(encoding="utf-8"))

    shibor = registry["curves"]["CNY-SHIBOR-3M"]

    assert shibor["currency"] == "CNY"
    assert shibor["type"] == "SHIBOR"
    assert shibor["curve_id"] == 200
    assert shibor["bbg_ticker"] == "YCSW0200 Index"


def skip_test_registry_keeps_cnh_ccs_and_krw_onshore_tickers():
    registry = json.loads(Path("config/curve_registry.json").read_text(encoding="utf-8"))["curves"]

    assert registry["CNH-CCS"]["bbg_ticker"] == "YCSW0404 Index"
    assert registry["KRW-3m"]["bbg_ticker"] == "YCSW0057 Index"
    assert registry["MYR-NDIRS"]["bbg_ticker"] == "YCSW0224 Index"
