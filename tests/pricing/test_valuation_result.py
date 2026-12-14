from __future__ import annotations

import datetime as dt
import pytest
from loguru import logger as loguru_logger

from src.analytics.engines.base_ql_engine import BaseQuantLibEngine
from src.pricing.valuation_result import (
    ValuationResult,
    ValuationStatus,
    audit_valuation_result,
    compute_inputs_hash,
    make_error_result,
    make_stale_result,
    make_unavailable_result,
    validate_freshness,
)


def test_valuation_result_base_currency_conversion_and_validity():
    res = ValuationResult[dict](
        status=ValuationStatus.OK,
        value={"npv": 1_000_000.0},
        present_value=1_000_000.0,
        currency="JPY",
        base_currency="USD",
        fx_rate_to_base=1.0 / 150.0,
        clean_value=995_000.0,
        accrued_value=5_000.0,
        greeks={"dv01": 450.0},
        pricing_model="QuantLib.DiscountingSwapEngine",
        valuation_date=dt.date(2026, 6, 15),
    )
    assert res.is_valid() is True
    assert res.present_value_base == pytest.approx(1_000_000.0 / 150.0, rel=1e-12)
    assert len(res.trace_id) == 12

    same_ccy = ValuationResult[float](
        status=ValuationStatus.OK,
        value=250.0,
        present_value=250.0,
        currency="USD",
        base_currency="USD",
    )
    assert same_ccy.fx_rate_to_base == 1.0
    assert same_ccy.present_value_base == pytest.approx(250.0, rel=1e-12)


def test_valuation_result_is_invalid_for_non_ok_or_missing_pv():
    missing_pv = ValuationResult[dict](status=ValuationStatus.OK, value={"x": 1})
    assert missing_pv.is_valid() is False

    degraded = ValuationResult[float](
        status=ValuationStatus.DEGRADED, present_value=10.0, value=10.0
    )
    assert degraded.is_valid() is False

    unavail = make_unavailable_result("Missing curve", pricing_model="SwapEngine")
    assert unavail.status == ValuationStatus.UNAVAILABLE
    assert unavail.is_valid() is False


def test_compute_inputs_hash_deterministic_across_key_order():
    h1 = compute_inputs_hash(
        {"a": 1.5, "b": dt.date(2026, 6, 15), "c": [1, 2]}
    )
    h2 = compute_inputs_hash(
        {"c": [1, 2], "b": dt.date(2026, 6, 15), "a": 1.5}
    )
    h3 = compute_inputs_hash(
        {"a": 1.6, "b": dt.date(2026, 6, 15), "c": [1, 2]}
    )
    assert h1 == h2
    assert h1 != h3
    assert len(h1) == 16


def test_validate_freshness_24h_boundary():
    ref = dt.datetime(2026, 6, 15, 12, 0, 0, tzinfo=dt.timezone.utc)
    fresh_ts = ref - dt.timedelta(hours=23, minutes=59)
    stale_ts = ref - dt.timedelta(hours=24, minutes=1)

    st_ok, _ = validate_freshness(fresh_ts, reference_time=ref)
    st_stale, msg_stale = validate_freshness(stale_ts, reference_time=ref)
    st_none, msg_none = validate_freshness(None, reference_time=ref)

    assert st_ok == ValuationStatus.OK
    assert st_stale == ValuationStatus.STALE
    assert "stale" in msg_stale.lower()
    assert st_none == ValuationStatus.UNAVAILABLE
    assert "missing" in msg_none.lower()


def test_audit_valuation_result_logs_failures_via_loguru():
    captured: list[str] = []
    sink_id = loguru_logger.add(lambda msg: captured.append(str(msg)), level="WARNING")
    try:
        err = make_error_result("Singular matrix", pricing_model="TestEngine")
        stale = make_stale_result("Curve > 24h old", pricing_model="TestEngine")
        ok = audit_valuation_result(
            ValuationResult[float](status=ValuationStatus.OK, value=1.0, present_value=1.0)
        )
        assert ok.is_valid()
    finally:
        loguru_logger.remove(sink_id)

    assert any("ERROR" in line and err.trace_id in line for line in captured)
    assert any("STALE" in line and stale.trace_id in line for line in captured)
    assert len(captured) == 2


class _DummyQLEngine(BaseQuantLibEngine):
    @property
    def required_fields(self) -> list[str]:
        return ["notional", "rate"]

    def price(self) -> dict:
        self._validate_ready()
        if self.get_data("rate") < -1.0:
            raise ValueError("Invalid negative rate")
        return {
            "npv": float(self.get_data("notional")) * float(self.get_data("rate")),
            "currency": self.get_data("currency", "USD"),
            "dv01": 120.0,
            "engine": "DummyQL",
        }


def test_base_ql_engine_price_result_handles_ok_unavailable_and_error():
    eng = _DummyQLEngine()
    unavail = eng.price_result()
    assert unavail.status == ValuationStatus.UNAVAILABLE
    assert "notional" in unavail.message

    eng.add_data_dict({"notional": 1_000_000.0, "rate": 0.02, "currency": "EUR"})
    ok = eng.price_result(base_currency="USD", fx_rate_to_base=1.10)
    assert ok.is_valid()
    assert ok.present_value == pytest.approx(20_000.0)
    assert ok.present_value_base == pytest.approx(22_000.0)
    assert ok.greeks["dv01"] == pytest.approx(120.0)
    assert ok.pricing_model == "DummyQL"
    assert len(ok.inputs_hash) == 16

    eng.add_data("rate", -2.0)
    err = eng.price_result()
    assert err.status == ValuationStatus.ERROR
    assert "Invalid negative rate" in err.message


class _ExplicitNonePayloadEngine(BaseQuantLibEngine):
    @property
    def required_fields(self) -> list[str]:
        return ["amount"]

    def price(self) -> dict:
        self._validate_ready()
        return {
            "npv": None,
            "premium": float(self.get_data("amount")),
            "currency": None,
            "engine": None,
        }


def test_base_ql_engine_explicit_none_fields_fall_back_cleanly():
    eng = _ExplicitNonePayloadEngine()
    eng.add_data_dict({"amount": 2500.0, "currency": None})
    vr = eng.price_result()
    assert vr.is_valid()
    assert vr.present_value == pytest.approx(2500.0)
    assert vr.currency == "USD"
    assert vr.pricing_model == "_ExplicitNonePayloadEngine"
