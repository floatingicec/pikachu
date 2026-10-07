import pytest
import pandas as pd
from src.data.korea_flows.fwd_hedge_model import (
    calculate_fwd_hedge_demand_matrix,
    calculate_net_bop_flow_pressure,
)


def test_fwd_hedge_demand_matrix_calculation():
    # Benchmark from research:
    # Baseline KOSPI 6627.2, Foreign holdings 2172 tn KRW
    # At +10% (KOSPI 7289.92):
    # 5% hedge -> ~10.9 tn KRW
    # 7.5% hedge -> ~16.3 tn KRW
    # 10% hedge -> ~21.7 tn KRW
    df = calculate_fwd_hedge_demand_matrix(base_kospi=6627.2, base_foreign_holding_tn_krw=2172.0)
    assert not df.empty
    assert len(df) == 4  # 10%, 20%, 30%, 40%
    
    row_10 = df[df["kospi_rally_pct"] == 10.0].iloc[0]
    assert abs(row_10["fwd_demand_5pct_tn_krw"] - 10.9) < 0.2
    assert abs(row_10["fwd_demand_7_5pct_tn_krw"] - 16.3) < 0.2
    assert abs(row_10["fwd_demand_10pct_tn_krw"] - 21.7) < 0.2


def test_net_bop_flow_pressure_calculation():
    pressure = calculate_net_bop_flow_pressure()
    assert "exporter_usd_supply_monthly_bn" in pressure
    assert "nps_demand_monthly_bn" in pressure
    assert "household_demand_monthly_bn" in pressure
    assert "net_bop_marginal_flow_bn" in pressure
    assert "krw_pressure_bias" in pressure
    # Exporter supply (~$20B/mo) exceeds NPS (~$3B) + Household (~$4.9B), resulting in positive net flow
    assert pressure["net_bop_marginal_flow_bn"] > 0
    assert pressure["krw_pressure_bias"] == "KRW Appreciation (USD Supply Dominant)"
