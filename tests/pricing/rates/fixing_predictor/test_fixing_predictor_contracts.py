import datetime

from src.data.access.types import DataStatus
from src.pricing.rates.fixing_predictor import (
    BENCHMARK_SPECS,
    BenchmarkId,
    DataSourceType,
    GateStatus,
    PredictionResult,
    PromotionDecision,
)
from src.pricing.rates.fixing_predictor.types import (
    GateStatus as TypesGateStatus,
    PromotionDecision as TypesPromotionDecision,
)


def test_benchmark_specs_carry_exact_conventions():
    assert BENCHMARK_SPECS[BenchmarkId.HIBOR_ON].default_purge_gap == 2
    assert BENCHMARK_SPECS[BenchmarkId.HIBOR_1M].default_purge_gap == 2
    assert BENCHMARK_SPECS[BenchmarkId.HIBOR_1M].term_horizon_days == 22
    assert BENCHMARK_SPECS[BenchmarkId.SORA_ON].publication_lag_days == 1
    assert BENCHMARK_SPECS[BenchmarkId.THOR_ON].fx_pair == "USDTHB"
    assert BENCHMARK_SPECS[BenchmarkId.HIBOR_ON].fx_pair == "USDHKD"
    assert BENCHMARK_SPECS[BenchmarkId.HIBOR_1M].fx_pair == "USDHKD"
    assert BENCHMARK_SPECS[BenchmarkId.SORA_ON].fx_pair == "USDSGD"
    assert BENCHMARK_SPECS[BenchmarkId.HIBOR_ON].publication_lag_days == 0
    assert BENCHMARK_SPECS[BenchmarkId.HIBOR_1M].publication_lag_days == 0
    assert BENCHMARK_SPECS[BenchmarkId.THOR_ON].publication_lag_days == 0
    assert BENCHMARK_SPECS[BenchmarkId.SORA_ON].default_purge_gap == 2
    assert BENCHMARK_SPECS[BenchmarkId.THOR_ON].default_purge_gap == 2
    assert BENCHMARK_SPECS[BenchmarkId.HIBOR_ON].default_spread_cost_bps == 0.75
    assert BENCHMARK_SPECS[BenchmarkId.HIBOR_1M].default_spread_cost_bps == 0.50
    assert BENCHMARK_SPECS[BenchmarkId.SORA_ON].default_spread_cost_bps == 0.50
    assert BENCHMARK_SPECS[BenchmarkId.THOR_ON].default_spread_cost_bps == 1.00
    for spec in BENCHMARK_SPECS.values():
        assert spec.base_day_count == 360
        assert spec.quote_day_count == 365


def test_promotion_decision_schema():
    assert GateStatus is TypesGateStatus
    assert PromotionDecision is TypesPromotionDecision
    dec = PromotionDecision(
        benchmark_id=BenchmarkId.SORA_ON,
        approved=False,
        overall_status=GateStatus.FAIL,
        gates={"pbo": {"value": 0.62, "status": "FAIL"}},
        reasons=["CSCV PBO >= 0.25"],
    )
    assert not dec.approved
    assert dec.overall_status == GateStatus.FAIL
    assert {s.value for s in GateStatus} == {"PASS", "CAUTION", "FAIL", "UNAVAILABLE"}
    assert DataStatus.UNAVAILABLE.value == "UNAVAILABLE"


def test_prediction_result_datastatus_and_sources():
    assert DataSourceType.FRED_CSV.value == "FRED_CSV"
    assert DataSourceType.PARQUET_CACHE.value == "PARQUET_CACHE"

    res = PredictionResult(
        benchmark_id=BenchmarkId.HIBOR_ON,
        as_of=datetime.datetime(2026, 12, 7, 10, 0),
        predicted_fixing=4.25,
        anchor_rate=4.20,
        ml_spread_adjustment=0.05,
        ci_90_lower=4.15,
        ci_90_upper=4.35,
        ci_99_lower=4.05,
        ci_99_upper=4.45,
        uncertainty_std=0.06,
    )
    assert res.data_status == DataStatus.VALID
    assert res.data_source == DataSourceType.DAO_DATABASE
    assert res.warnings == []
    assert res.ci_80_lower is None
    assert res.ci_80_upper is None
    assert res.model_version == "uncalibrated"


def test_make_rates_panel_deterministic(rates_panel_factory):
    df1 = rates_panel_factory(BenchmarkId.THOR_ON, n_days=100, seed=7)
    df2 = rates_panel_factory(BenchmarkId.THOR_ON, n_days=100, seed=7)
    assert len(df1) == 100
    assert df1.equals(df2)
