from __future__ import annotations

import pandas as pd
import pytest

from src.data.access.datasets import DatasetService, SQLDatasetRepository
from src.data.access.requests import (
    BfixPriceRecord,
    BfixSnapshotPublishRequest,
    DatasetRequest,
)
from src.data.access.types import DataStatus, DataUnavailableError


class _DatasetRepository:
    def __init__(self, frame: pd.DataFrame | None = None, error: Exception | None = None):
        self.frame = frame
        self.error = error
        self.requests: list[DatasetRequest] = []
        self.publish_requests: list[BfixSnapshotPublishRequest] = []

    def load(self, request: DatasetRequest) -> pd.DataFrame:
        self.requests.append(request)
        if self.error is not None:
            raise self.error
        assert self.frame is not None
        return self.frame

    def publish_bfix_snapshot(self, request):
        self.publish_requests.append(request)
        return "published"


def test_latest_carry_is_loaded_through_dataset_service():
    expected = pd.DataFrame(
        [
            {
                "pair": "EURUSD",
                "analysis_date": "2026-07-27",
                "carry_bps": 12.5,
                "carry_zscore": 0.8,
            }
        ]
    )
    repository = _DatasetRepository(expected)
    service = DatasetService(repository)

    result = service.load(DatasetRequest("analytics.fx_carry.latest"))

    assert result.status is DataStatus.VALID
    assert result.require_usable().equals(expected)
    assert repository.requests[0].dataset_id == "analytics.fx_carry.latest"


@pytest.mark.parametrize(
    ("frame", "error", "reason"),
    [
        (pd.DataFrame(), None, "empty_result"),
        (None, RuntimeError("database offline"), "RuntimeError"),
    ],
)
def test_missing_dataset_is_explicitly_unavailable(frame, error, reason):
    result = DatasetService(_DatasetRepository(frame, error)).load(
        "analytics.fx_carry.latest"
    )

    assert result.status is DataStatus.UNAVAILABLE
    assert result.data is None
    assert result.missing == ("analytics.fx_carry.latest",)
    assert result.warnings[0].severity == "critical"
    assert result.warnings[0].details["reason"] == reason
    with pytest.raises(DataUnavailableError):
        result.require_usable()


def test_curve_snapshot_query_is_parameterized(monkeypatch):
    captured = {}

    def read_sql(statement, engine, params):
        captured["sql"] = str(statement)
        captured["engine"] = engine
        captured["params"] = params
        return pd.DataFrame([{"curve_key": "USD_OIS", "tenor_rates": "{}"}])

    monkeypatch.setattr(pd, "read_sql", read_sql)
    engine = object()
    repository = SQLDatasetRepository(engine)

    frame = repository.load(
        DatasetRequest(
            "curves.snapshot",
            filters={"curve_key": "USD_OIS", "as_of_date": "2026-07-27"},
        )
    )

    assert not frame.empty
    assert captured["engine"] is engine
    assert captured["params"] == {
        "curve_key": "USD_OIS",
        "as_of_date": "2026-07-27",
    }
    assert "USD_OIS" not in captured["sql"]


def test_fx_forward_snapshot_query_is_parameterized(monkeypatch):
    captured = {}

    def read_sql(statement, engine, params):
        captured["sql"] = str(statement)
        captured["params"] = params
        return pd.DataFrame(
            [{"pair": "USDCNH", "tenor": "1M", "forward_rate": 7.18}]
        )

    monkeypatch.setattr(pd, "read_sql", read_sql)
    repository = SQLDatasetRepository(object())

    frame = repository.load(
        DatasetRequest(
            "fx_forwards.snapshot",
            filters={"pair": "USDCNH", "as_of_date": "2026-07-27"},
        )
    )

    assert not frame.empty
    assert captured["params"] == {
        "pair": "USDCNH",
        "as_of_date": "2026-07-27",
    }
    assert "USDCNH" not in captured["sql"]


@pytest.mark.parametrize(
    ("dataset_id", "table_name"),
    [
        ("bonds.issuance.calendar", "bond_issuance_calendar"),
        ("bonds.issuance.volume", "bond_issuance_volume"),
        ("equity.china.connect_flows", "equity_china_connect_flows"),
        ("equity.china.credit_impulse", "equity_china_credit_impulse"),
        ("equity.china.industry", "equity_china_industry"),
        ("equity.china.ah_premium", "equity_china_ah_premium"),
        (
            "equity.china.market_temperature",
            "equity_china_market_temperature",
        ),
        ("equity.china.dragon_tiger", "equity_china_dragon_tiger"),
    ],
)
def test_dashboard_dataset_queries_are_allowlisted_and_bounded(
    monkeypatch,
    dataset_id,
    table_name,
):
    captured = {}

    def read_sql(statement, engine, params):
        captured["sql"] = str(statement)
        captured["params"] = params
        return pd.DataFrame([{"value": 1.0}])

    monkeypatch.setattr(pd, "read_sql", read_sql)
    repository = SQLDatasetRepository(object())

    frame = repository.load(
        DatasetRequest(dataset_id, filters={"limit": 365})
    )

    assert not frame.empty
    assert captured["params"] == {"limit": 365}
    assert table_name in captured["sql"]


def test_positioning_gamma_history_binds_required_filters(monkeypatch):
    captured = {}

    def read_sql(statement, engine, params):
        captured["sql"] = str(statement)
        captured["params"] = params
        return pd.DataFrame([{"trade_date": "2026-07-27"}])

    monkeypatch.setattr(pd, "read_sql", read_sql)
    repository = SQLDatasetRepository(object())

    frame = repository.load(
        DatasetRequest(
            "positioning.gamma.history",
            filters={"currency": "EUR", "start_date": "2025-07-27"},
        )
    )

    assert not frame.empty
    assert captured["params"] == {
        "currency": "EUR",
        "start_date": "2025-07-27",
    }
    assert "positioning_gamma_history" in captured["sql"]


def test_event_release_history_binds_required_filters(monkeypatch):
    captured = {}

    def read_sql(statement, engine, params):
        captured["sql"] = str(statement)
        captured["params"] = params
        return pd.DataFrame([{"release_date": "2026-07-27"}])

    monkeypatch.setattr(pd, "read_sql", read_sql)
    repository = SQLDatasetRepository(object())

    frame = repository.load(
        DatasetRequest(
            "macro.event_releases.history",
            filters={
                "event_name": "US CPI MoM",
                "start_date": "2024-07-27",
            },
        )
    )

    assert not frame.empty
    assert captured["params"] == {
        "event_name": "US CPI MoM",
        "start_date": "2024-07-27",
    }
    assert "macro_event_releases" in captured["sql"]


def test_latest_macro_scores_use_one_ranked_query(monkeypatch):
    captured = {}

    def read_sql(statement, engine, params):
        captured["sql"] = str(statement)
        captured["params"] = params
        return pd.DataFrame([{"country_code": "US"}])

    monkeypatch.setattr(pd, "read_sql", read_sql)
    repository = SQLDatasetRepository(object())

    frame = repository.load(DatasetRequest("macro.scores.latest_all"))

    assert not frame.empty
    assert captured["params"] == {}
    assert "PARTITION BY country_code" in captured["sql"]


def test_bfix_snapshot_read_binds_date(monkeypatch):
    captured = {}

    def read_sql(statement, engine, params):
        captured["sql"] = str(statement)
        captured["params"] = params
        return pd.DataFrame([{"currency": "EUR"}])

    monkeypatch.setattr(pd, "read_sql", read_sql)
    repository = SQLDatasetRepository(object())

    frame = repository.load(
        DatasetRequest(
            "fx.bfix.snapshot",
            filters={"target_date": "2026-07-27"},
        )
    )

    assert not frame.empty
    assert captured["params"] == {"target_date": "2026-07-27"}
    assert "CFETS.bfix_prices" in captured["sql"]


def test_bfix_snapshot_publish_flows_through_dataset_service():
    repository = _DatasetRepository(pd.DataFrame([{"value": 1}]))
    service = DatasetService(repository)
    request = BfixSnapshotPublishRequest(
        target_date=pd.Timestamp("2026-07-27").date(),
        records=(
            BfixPriceRecord(
                currency="EUR",
                f043_base_price=1.1,
                f193_curr_price=1.2,
            ),
        ),
    )

    actual = service.publish_bfix_snapshot(request)

    assert actual == "published"
    assert repository.publish_requests == [request]


def test_sql_bfix_snapshot_publish_is_atomic():
    calls = []

    class Connection:
        def execute(self, statement, params):
            calls.append((str(statement), params))

    class Transaction:
        def __enter__(self):
            return Connection()

        def __exit__(self, exc_type, exc, traceback):
            return False

    class Engine:
        def begin(self):
            return Transaction()

    repository = SQLDatasetRepository(Engine())
    request = BfixSnapshotPublishRequest(
        target_date=pd.Timestamp("2026-07-27").date(),
        records=(
            BfixPriceRecord(
                currency="EUR",
                f043_base_price=1.1,
                f193_curr_price=1.2,
            ),
            BfixPriceRecord(
                currency="JPY",
                f043_base_price=150.0,
                f193_curr_price=151.0,
            ),
        ),
    )

    actual = repository.publish_bfix_snapshot(request)

    assert len(calls) == 2
    assert "DELETE FROM CFETS.bfix_prices" in calls[0][0]
    assert "INSERT INTO CFETS.bfix_prices" in calls[1][0]
    assert len(calls[1][1]) == 2
    assert actual.records_updated == 2


@pytest.mark.parametrize(
    ("dataset_id", "filters", "expected"),
    [
        (
            "macro.taylor.inputs.latest_all",
            {"region": "G7"},
            {"region": "G7"},
        ),
        (
            "macro.taylor.inputs.history",
            {"country_code": "US", "start_date": "2021-07-27"},
            {"country_code": "US", "start_date": "2021-07-27"},
        ),
    ],
)
def test_taylor_input_queries_bind_filters(
    monkeypatch,
    dataset_id,
    filters,
    expected,
):
    captured = {}

    def read_sql(statement, engine, params):
        captured["sql"] = str(statement)
        captured["params"] = params
        return pd.DataFrame([{"country_code": "US"}])

    monkeypatch.setattr(pd, "read_sql", read_sql)
    repository = SQLDatasetRepository(object())

    frame = repository.load(DatasetRequest(dataset_id, filters=filters))

    assert not frame.empty
    assert captured["params"] == expected
    assert "macro_taylor_inputs" in captured["sql"]


def test_central_bank_communications_query_binds_date_window(monkeypatch):
    captured = {}

    def read_sql(statement, engine, params):
        captured["sql"] = str(statement)
        captured["params"] = params
        return pd.DataFrame([{"Bank": "Fed"}])

    monkeypatch.setattr(pd, "read_sql", read_sql)
    repository = SQLDatasetRepository(object())

    frame = repository.load(
        DatasetRequest(
            "macro.central_bank_communications.history",
            filters={
                "start_date": "2025-07-28",
                "end_date": "2026-07-28",
            },
        )
    )

    assert not frame.empty
    assert captured["params"] == {
        "start_date": "2025-07-28",
        "end_date": "2026-07-28",
    }
    assert "central_bank_communications" in captured["sql"]


@pytest.mark.parametrize(
    ("dataset_id", "filters", "expected"),
    [
        (
            "fx_forwards.history_all",
            {"start_date": "2025-07-28"},
            {"start_date": "2025-07-28"},
        ),
        ("fx_forwards.latest_all", {}, {}),
    ],
)
def test_multi_pair_forward_queries_are_bounded(
    monkeypatch,
    dataset_id,
    filters,
    expected,
):
    captured = {}

    def read_sql(statement, engine, params):
        captured["sql"] = str(statement)
        captured["params"] = params
        return pd.DataFrame([{"pair": "EURUSD"}])

    monkeypatch.setattr(pd, "read_sql", read_sql)
    repository = SQLDatasetRepository(object())

    frame = repository.load(DatasetRequest(dataset_id, filters=filters))

    assert not frame.empty
    assert captured["params"] == expected
    assert "riskv.fx_forwards" in captured["sql"]


@pytest.mark.parametrize(
    ("dataset_id", "filters", "expected", "table_name"),
    [
        (
            "commodities.inventory.history",
            {
                "commodity": "WTI",
                "source": "DOE",
                "start_date": "2025-07-28",
            },
            {
                "commodity": "WTI",
                "source": "DOE",
                "start_date": "2025-07-28",
            },
            "commodity_inventory",
        ),
        (
            "commodities.supply_demand.year",
            {"commodity": "Copper", "year": 2026},
            {"commodity": "Copper", "year": 2026},
            "commodity_supply_demand",
        ),
    ],
)
def test_commodity_queries_bind_natural_keys(
    monkeypatch,
    dataset_id,
    filters,
    expected,
    table_name,
):
    captured = {}

    def read_sql(statement, engine, params):
        captured["sql"] = str(statement)
        captured["params"] = params
        return pd.DataFrame([{"commodity": "WTI"}])

    monkeypatch.setattr(pd, "read_sql", read_sql)
    repository = SQLDatasetRepository(object())

    frame = repository.load(DatasetRequest(dataset_id, filters=filters))

    assert not frame.empty
    assert captured["params"] == expected
    assert table_name in captured["sql"]


def test_fx_vol_surface_history_binds_tenor_and_start_date(monkeypatch):
    captured = {}

    def read_sql(statement, engine, params):
        captured["sql"] = str(statement)
        captured["params"] = params
        return pd.DataFrame([{"pair": "EURUSD"}])

    monkeypatch.setattr(pd, "read_sql", read_sql)
    repository = SQLDatasetRepository(object())

    frame = repository.load(
        DatasetRequest(
            "fx.vol_surfaces.history",
            filters={"tenor": "1Y", "start_date": "2025-07-28"},
        )
    )

    assert not frame.empty
    assert captured["params"] == {
        "tenor": "1Y",
        "start_date": "2025-07-28",
    }
    assert "riskv.vol_surfaces" in captured["sql"]
