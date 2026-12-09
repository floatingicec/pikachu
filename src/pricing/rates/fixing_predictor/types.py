"""
Core domain types, enums, and data models for APAC Rates Fixing Predictor.
Covers Hong Kong HIBOR (Overnight, 1M), Singapore SORA (Overnight), and Thailand THOR (Overnight Repo).
"""

from __future__ import annotations

import datetime
from enum import Enum
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

from src.data.access.types import DataStatus


class BenchmarkId(str, Enum):
    """Supported APAC short-term interest rate fixing benchmarks."""
    HIBOR_ON = "HIBOR_ON"
    HIBOR_1M = "HIBOR_1M"
    SORA_ON = "SORA_ON"
    THOR_ON = "THOR_ON"


class FixingMechanism(str, Enum):
    """Publishing and fixing computation mechanism."""
    PANEL_TRIMMED_MEAN = "PANEL_TRIMMED_MEAN"  # HKAB trimmed mean (20 panel banks, top/bottom 3 dropped)
    TRANSACTION_VWAP_T_PLUS_1 = "TRANSACTION_VWAP_T_PLUS_1"  # MAS SORA unsecured trades VWAP (pub T+1 9:00 SGT)
    TRANSACTION_VWAP_SAME_DAY = "TRANSACTION_VWAP_SAME_DAY"  # BOT THOR private repo trades VWAP (pub T 16:30 ICT)


class DataSourceType(str, Enum):
    """Market data provider / source."""
    BLOOMBERG_XBBG = "BLOOMBERG_XBBG"
    DAO_DATABASE = "DAO_DATABASE"
    HKMA_API = "HKMA_API"
    MAS_API = "MAS_API"
    BOT_API = "BOT_API"
    FRED_CSV = "FRED_CSV"
    PARQUET_CACHE = "PARQUET_CACHE"
    SYNTHETIC_OFFLINE = "SYNTHETIC_OFFLINE"


class MarketObservation(BaseModel):
    """Snapshot of macro and market variables at an intraday time stamp."""
    benchmark_id: BenchmarkId
    timestamp: datetime.datetime
    policy_rate: float = Field(..., description="Central bank policy rate (Base rate, BOT Repo rate, etc.) in %")
    us_sofr: float = Field(..., description="US SOFR overnight fixing in %")
    prior_fixing: float = Field(..., description="Previous business day published fixing in %")
    spot_fx: float = Field(..., description="Underlying USD/Local spot exchange rate")
    forward_points: float = Field(..., description="Intraday FX forward points in pips or outright")
    forward_tenor_days: int = Field(default=30, description="Tenor days for FX swap forward contract")
    delta_forward_points_intraday: float = Field(default=0.0, description="Change in forward points from market open")
    liquidity_metric: float = Field(default=0.0, description="Aggregate balance, excess reserves, or repo volume in bn local ccy")
    day_of_week: int = Field(default=0, description="0=Mon, 4=Fri")
    is_month_end: bool = Field(default=False)
    is_quarter_end: bool = Field(default=False)
    days_to_month_end: int = Field(default=15)
    realized_vol_5d: float = Field(default=0.05, description="5-day realized volatility of fixing spread in %")
    realized_vol_20d: float = Field(default=0.05, description="20-day realized volatility of fixing spread in %")
    # MAS & Monetary Authority Liquidity Operations Microstructure
    net_liquidity_drain: float = Field(
        default=0.0,
        description="Daily net liquidity drain (+) or injection (-) from central bank OMO / standing facility in bn local ccy",
    )
    mas_bill_issuance_pressure: float = Field(
        default=0.0,
        description="Net weekly MAS bill settlement drain or primary issuance pressure in bn local ccy",
    )
    reserve_maintenance_cycle_day: int = Field(
        default=5,
        description="Day in the fortnightly reserve maintenance cycle (1 to 10)",
    )


class TradePrint(BaseModel):
    """Individual trade execution in transaction-based markets (SORA, THOR)."""
    trade_id: str
    timestamp: datetime.datetime
    benchmark_id: BenchmarkId
    rate: float = Field(..., description="Execution rate in %")
    volume: float = Field(..., description="Notional amount in local ccy")
    is_interbank: bool = True
    counterparty_type: str = "BANK"


class BenchmarkSpec(BaseModel):
    """Contract specification and trading day schedule for a benchmark."""
    benchmark_id: BenchmarkId
    currency: str
    tenor: str
    fixing_mechanism: FixingMechanism
    publication_time_local: str
    publication_tz: str
    cutoff_time_local: str
    day_count_convention: str
    fx_pair: str
    base_day_count: int = 360
    quote_day_count: int = 365
    default_purge_gap: int = 2
    term_horizon_days: int = 1
    publication_lag_days: int = 0
    default_spread_cost_bps: float = 0.75
    panel_size: Optional[int] = None
    trim_count_each_side: Optional[int] = None
    min_trade_size: Optional[float] = None


BENCHMARK_SPECS: Dict[BenchmarkId, BenchmarkSpec] = {
    BenchmarkId.HIBOR_ON: BenchmarkSpec(
        benchmark_id=BenchmarkId.HIBOR_ON,
        currency="HKD",
        tenor="ON",
        fixing_mechanism=FixingMechanism.PANEL_TRIMMED_MEAN,
        publication_time_local="11:15",
        publication_tz="Asia/Hong_Kong",
        cutoff_time_local="11:00",
        day_count_convention="ACT/365",
        fx_pair="USDHKD",
        base_day_count=360,
        quote_day_count=365,
        default_purge_gap=2,
        publication_lag_days=0,
        default_spread_cost_bps=0.75,
        panel_size=20,
        trim_count_each_side=3,
    ),
    BenchmarkId.HIBOR_1M: BenchmarkSpec(
        benchmark_id=BenchmarkId.HIBOR_1M,
        currency="HKD",
        tenor="1M",
        fixing_mechanism=FixingMechanism.PANEL_TRIMMED_MEAN,
        publication_time_local="11:15",
        publication_tz="Asia/Hong_Kong",
        cutoff_time_local="11:00",
        day_count_convention="ACT/365",
        fx_pair="USDHKD",
        base_day_count=360,
        quote_day_count=365,
        default_purge_gap=2,
        term_horizon_days=22,
        publication_lag_days=0,
        default_spread_cost_bps=0.50,
        panel_size=20,
        trim_count_each_side=3,
    ),
    BenchmarkId.SORA_ON: BenchmarkSpec(
        benchmark_id=BenchmarkId.SORA_ON,
        currency="SGD",
        tenor="ON",
        fixing_mechanism=FixingMechanism.TRANSACTION_VWAP_T_PLUS_1,
        publication_time_local="09:00",  # T+1
        publication_tz="Asia/Singapore",
        cutoff_time_local="18:15",
        day_count_convention="ACT/365",
        fx_pair="USDSGD",
        base_day_count=360,
        quote_day_count=365,
        default_purge_gap=2,
        publication_lag_days=1,
        default_spread_cost_bps=0.50,
        min_trade_size=1_000_000.0,
    ),
    BenchmarkId.THOR_ON: BenchmarkSpec(
        benchmark_id=BenchmarkId.THOR_ON,
        currency="THB",
        tenor="ON",
        fixing_mechanism=FixingMechanism.TRANSACTION_VWAP_SAME_DAY,
        publication_time_local="16:30",
        publication_tz="Asia/Bangkok",
        cutoff_time_local="15:30",
        day_count_convention="ACT/365",
        fx_pair="USDTHB",
        base_day_count=360,
        quote_day_count=365,
        default_purge_gap=2,
        publication_lag_days=0,
        default_spread_cost_bps=1.00,
        min_trade_size=100_000_000.0,
    ),
}


class GateStatus(str, Enum):
    """Status for model validation and promotion gates."""
    PASS = "PASS"
    CAUTION = "CAUTION"
    FAIL = "FAIL"
    UNAVAILABLE = "UNAVAILABLE"


class PromotionDecision(BaseModel):
    """Validation and promotion gate decision for a benchmark model."""
    benchmark_id: BenchmarkId
    approved: bool
    overall_status: GateStatus
    gates: Dict[str, Dict[str, Any]] = Field(default_factory=dict)
    reasons: List[str] = Field(default_factory=list)


class PredictionResult(BaseModel):
    """Output container for fixing prediction."""
    benchmark_id: BenchmarkId
    as_of: datetime.datetime
    predicted_fixing: float = Field(..., description="Final point forecast for fixing rate in %")
    anchor_rate: float = Field(..., description="Stage 1 Econometric Anchor in %")
    ml_spread_adjustment: float = Field(..., description="Stage 2 GBDT Spread Adjustment in %")
    vwap_observed: Optional[float] = Field(default=None, description="Observed VWAP up to timestamp in %")
    vwap_weight: float = Field(default=0.0, description="Weight w(t) applied to observed VWAP")
    cumulative_volume: float = Field(default=0.0, description="Cumulative volume observed")
    expected_daily_volume: float = Field(default=0.0, description="Historical average daily volume")
    ci_80_lower: Optional[float] = Field(default=None, description="10th percentile (80% CI lower bound) in %")
    ci_80_upper: Optional[float] = Field(default=None, description="90th percentile (80% CI upper bound) in %")
    ci_90_lower: float = Field(..., description="5th percentile (90% CI lower bound) in %")
    ci_90_upper: float = Field(..., description="95th percentile (90% CI upper bound) in %")
    ci_99_lower: float = Field(..., description="0.5th percentile (99% CI lower bound) in %")
    ci_99_upper: float = Field(..., description="99.5th percentile (99% CI upper bound) in %")
    uncertainty_std: float = Field(..., description="Predictive standard deviation in %")
    data_status: DataStatus = Field(default=DataStatus.VALID, description="Governance status of input data")
    data_source: DataSourceType = Field(default=DataSourceType.DAO_DATABASE, description="Primary data source used")
    warnings: List[str] = Field(default_factory=list, description="Operational or data-quality warnings")
    model_version: str = Field(default="uncalibrated", description="Calibrated model version identifier")
    microstructure_notes: Dict[str, Any] = Field(default_factory=dict)


class LeadLagLeaderSummary(BaseModel):
    """Cross-fold stability summary for one screened cross-market leader."""

    column: str
    n_folds: int
    n_selected: int
    survival_rate: float
    median_granger_p: Optional[float] = None
    median_fdr_q: Optional[float] = None
    survives_threshold: bool = False


class IntradayUpdateResult(BaseModel):
    """Live intraday Bloomberg CIP/OIS delta update with outlier capping."""

    benchmark_id: BenchmarkId
    intraday_live: bool
    source: str
    as_of: datetime.datetime
    cip_delta_bps: float = 0.0
    ois_delta_bps: float = 0.0
    raw_update_bps: float = 0.0
    applied_update_bps: float = 0.0
    was_capped: bool = False
    note: str = ""
