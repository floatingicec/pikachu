# -*- coding: utf-8 -*-
"""Institutional Forward Hedge Demand Model, IMF BPM6 Reconciliation & Spot FX-Clearing Model.

Calculates:
1. Dynamic Forward Hedge USD Demand Matrix across KOSPI rally scenarios (+10%..+40%).
2. Legacy 3-Pillar Net BoP Marginal Flow Pressure (backward-compatible contract).
3. Full IMF BPM6 Aggregates (Basic Balance, Broad Basic Balance, closed identity residual)
   and Interactive Spot USDKRW Clearing Flow Model with desk pass-through sliders.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from src.data.korea_flows.bop import (
    load_bop_bpm6_pivot,
    load_bop_current_account,
    load_household_overseas_investment,
    load_kospi_foreign_holdings,
    load_nps_overseas_investment,
)

logger = logging.getLogger(__name__)


def calculate_fwd_hedge_demand_matrix(
    base_kospi: Optional[float] = None,
    base_foreign_holding_tn_krw: Optional[float] = None,
    usdkrw_spot: Optional[float] = None,
) -> pd.DataFrame:
    """Calculate the Forward Hedge Demand Scenario Matrix across KOSPI levels."""
    if base_kospi is None or base_foreign_holding_tn_krw is None:
        try:
            holdings_df = load_kospi_foreign_holdings()
            if not holdings_df.empty:
                latest = holdings_df.iloc[-1]
                if base_foreign_holding_tn_krw is None:
                    base_foreign_holding_tn_krw = float(latest["foreign_holdings_tn_krw"])
        except Exception as e:
            logger.warning("Failed to load baseline holdings: %s", e)

    if base_kospi is None:
        base_kospi = 5241.55
    if base_foreign_holding_tn_krw is None:
        base_foreign_holding_tn_krw = 1652.4
    fx_rate = float(usdkrw_spot) if usdkrw_spot and usdkrw_spot > 500 else 1322.35

    scenarios = [10.0, 20.0, 30.0, 40.0]
    rows = []

    for rally in scenarios:
        kospi_target = base_kospi * (1.0 + rally / 100.0)
        delta_holdings = base_foreign_holding_tn_krw * (rally / 100.0)

        demand_5 = delta_holdings * 0.05
        demand_7_5 = delta_holdings * 0.075
        demand_10 = delta_holdings * 0.10

        rows.append({
            "kospi_rally_pct": rally,
            "scenario_label": f"+{int(rally)}%",
            "target_kospi_index": round(kospi_target, 2),
            "portfolio_gain_tn_krw": round(delta_holdings, 1),
            "fwd_demand_5pct_tn_krw": round(demand_5, 1),
            "fwd_demand_7_5pct_tn_krw": round(demand_7_5, 1),
            "fwd_demand_10pct_tn_krw": round(demand_10, 1),
            "fwd_demand_7_5pct_usd_bn": round((demand_7_5 * 1000.0) / fx_rate, 1),
            "fwd_demand_10pct_usd_bn": round((demand_10 * 1000.0) / fx_rate, 1),
        })

    return pd.DataFrame(rows)


def calculate_net_bop_flow_pressure(conversion_ratio: float = 0.50) -> Dict[str, Any]:
    """Calculate institutional 3-pillar Net BoP Flow Pressure (preserves legacy test contract)."""
    try:
        ca_df = load_bop_current_account()
        nps_df = load_nps_overseas_investment()
        hh_df = load_household_overseas_investment()

        latest_ca_usd_bn = (ca_df["ca_balance_usd_mn"].iloc[-1] / 1000.0) if not ca_df.empty else 61.46
        raw_semi = ca_df["semiconductor_usd_mn"].iloc[-1] if not ca_df.empty else None
        latest_semi_usd_bn = (float(raw_semi) / 1000.0) if (raw_semi is not None and pd.notna(raw_semi)) else 0.0
        latest_ca_period = str(ca_df["period"].iloc[-1]) if not ca_df.empty else "9/30/2026"

        exporter_usd_supply = round(max(latest_ca_usd_bn * conversion_ratio, 0.0), 1)

        latest_nps_tot = (nps_df["total_usd_mn"].iloc[-1] / 1000.0) if not nps_df.empty else 2.83
        latest_nps_eq = (nps_df["equity_usd_mn"].iloc[-1] / 1000.0) if not nps_df.empty else 2.90
        latest_nps_debt = (nps_df["debt_usd_mn"].iloc[-1] / 1000.0) if not nps_df.empty else -0.07

        latest_hh_tot = (hh_df["total_usd_mn"].iloc[-1] / 1000.0) if not hh_df.empty else 2.50
        latest_hh_eq = (hh_df["equity_usd_mn"].iloc[-1] / 1000.0) if not hh_df.empty else 1.10
        latest_hh_debt = (hh_df["debt_usd_mn"].iloc[-1] / 1000.0) if not hh_df.empty else 1.40

        total_counter_outflows = round(latest_nps_tot + latest_hh_tot, 1)
        net_bop_marginal_flow = round(exporter_usd_supply - total_counter_outflows, 1)
        bias = (
            "KRW Appreciation (USD Supply Dominant)"
            if net_bop_marginal_flow > 0
            else "KRW Depreciation (Outflow Dominant)"
        )

        return {
            "latest_ca_monthly_bn": round(latest_ca_usd_bn, 2),
            "latest_ca_period": latest_ca_period,
            "conversion_ratio": conversion_ratio,
            "exporter_usd_supply_monthly_bn": exporter_usd_supply,
            "semiconductor_trade_surplus_bn": round(latest_semi_usd_bn, 1),
            "nps_demand_monthly_bn": round(latest_nps_tot, 1),
            "nps_equity_bn": round(latest_nps_eq, 1),
            "nps_debt_bn": round(latest_nps_debt, 1),
            "household_demand_monthly_bn": round(latest_hh_tot, 1),
            "household_equity_bn": round(latest_hh_eq, 1),
            "household_debt_bn": round(latest_hh_debt, 1),
            "total_counter_outflows_bn": total_counter_outflows,
            "net_bop_marginal_flow_bn": net_bop_marginal_flow,
            "krw_pressure_bias": bias,
        }
    except Exception as exc:
        logger.error("Failed to calculate net BoP flow pressure: %s", exc)
        return {
            "latest_ca_monthly_bn": 61.46,
            "latest_ca_period": "9/30/2026",
            "conversion_ratio": conversion_ratio,
            "exporter_usd_supply_monthly_bn": round(61.46 * conversion_ratio, 1),
            "semiconductor_trade_surplus_bn": 60.3,
            "nps_demand_monthly_bn": 2.8,
            "nps_equity_bn": 2.9,
            "nps_debt_bn": -0.1,
            "household_demand_monthly_bn": 2.5,
            "household_equity_bn": 1.1,
            "household_debt_bn": 1.4,
            "total_counter_outflows_bn": 5.3,
            "net_bop_marginal_flow_bn": round(61.46 * conversion_ratio - 5.3, 1),
            "krw_pressure_bias": "KRW Appreciation (USD Supply Dominant)",
        }


def enrich_bpm6_aggregates(piv: pd.DataFrame) -> pd.DataFrame:
    """Add institutional FX-desk derived balances (all in FX-clearing sign: + = USD supply / KRW bullish)."""
    if piv is None or piv.empty:
        return pd.DataFrame()
    df = piv.copy()

    def _col(k: str) -> pd.Series:
        return df[k].fillna(0.0) if k in df.columns else pd.Series(0.0, index=df.index)

    # FX-clearing signed aggregates (+ = USD supply / KRW bullish)
    df["fdi_fx"] = -_col("fdi_net")
    df["pi_fx"] = -_col("pi_net")
    df["pi_asset_fx"] = -_col("pi_asset")
    df["pi_liab_fx"] = _col("pi_liab")
    df["deriv_fx"] = -_col("deriv_net")
    df["oi_fx"] = -_col("oi_net")

    df["basic_balance"] = _col("ca") + df["fdi_fx"]
    df["broad_basic_balance"] = df["basic_balance"] + df["pi_fx"]
    df["overall_ex_reserves"] = (
        _col("ca") + _col("ka") + df["fdi_fx"] + df["pi_fx"] + df["deriv_fx"] + df["oi_fx"] + _col("eo")
    )
    # Exact IMF BPM6 identity residual: CA + KA - FA + E&O == 0.00
    df["bpm6_residual"] = (_col("ca") + _col("ka") - _col("fa") + _col("eo")).round(2)

    # Sector totals for Resident Portfolio Outflows (raw BPM6 positive = resident buying abroad)
    df["res_pi_gov"] = _col("pi_a_eq_gov") + _col("pi_a_lt_gov") + _col("pi_a_st_gov")
    df["res_pi_ofc"] = _col("pi_a_eq_ofc") + _col("pi_a_lt_ofc") + _col("pi_a_st_ofc")
    df["res_pi_bank"] = _col("pi_a_eq_bank") + _col("pi_a_lt_bank") + _col("pi_a_st_bank")
    df["res_pi_hh"] = _col("pi_a_eq_hh") + _col("pi_a_lt_hh") + _col("pi_a_st_hh")
    df["res_pi_cb"] = _col("pi_a_lt_cb")
    df["res_pi_other_inst"] = _col("pi_asset") - df["res_pi_gov"] - df["res_pi_hh"]

    # Empirical exporter retention proxy from BoP Other Investment Assets
    df["exporter_parked_usd"] = _col("oi_a_trade") + _col("oi_a_dep_corp")
    return df


def aggregate_bpm6_frame(df: pd.DataFrame, agg_mode: str = "M") -> pd.DataFrame:
    """Apply Monthly ('M'), 3M Rolling Sum ('3M'), 12M Rolling Sum ('12M'), or 3Y Z-Score ('Z3Y')."""
    if df is None or df.empty:
        return pd.DataFrame()
    if agg_mode == "3M":
        return df.rolling(3, min_periods=3).sum().dropna(how="all")
    if agg_mode == "12M":
        return df.rolling(12, min_periods=12).sum().dropna(how="all")
    if agg_mode == "Z3Y":
        roll_mean = df.rolling(36, min_periods=12).mean()
        roll_std = df.rolling(36, min_periods=12).std(ddof=0).replace(0.0, np.nan)
        return ((df - roll_mean) / roll_std).dropna(how="all")
    return df.copy()


def calculate_fx_clearing_model(
    piv: Optional[pd.DataFrame] = None,
    exporter_conv_pct: float = 50.0,
    nps_swap_share_pct: float = 35.0,
    res_debt_hedge_pct: float = 70.0,
    fgn_bond_hedge_pct: float = 85.0,
    agg_mode: str = "M",
) -> Dict[str, Any]:
    """Compute closed BPM6 snapshot + slider-adjusted Spot USDKRW Clearing Flow model (Unit: Mil. USD)."""
    if piv is None:
        piv = load_bop_bpm6_pivot()
    if piv.empty:
        return {"available": False}

    enr = enrich_bpm6_aggregates(piv)
    window_n = 12 if agg_mode == "12M" else (3 if agg_mode == "3M" else 1)
    if window_n > 1 and len(enr) >= window_n:
        row = enr.iloc[-window_n:].sum()
        period_label = f"{enr.index[-window_n].strftime('%Y-%m')} → {enr.index[-1].strftime('%Y-%m')} ({window_n}M sum)"
    else:
        row = enr.iloc[-1]
        period_label = enr.index[-1].strftime("%Y-%m-%d")

    def _v(k: str) -> float:
        val = row.get(k, 0.0)
        return float(val) if pd.notna(val) else 0.0

    conv = max(0.0, min(100.0, float(exporter_conv_pct))) / 100.0
    nps_swap = max(0.0, min(100.0, float(nps_swap_share_pct))) / 100.0
    res_dh = max(0.0, min(100.0, float(res_debt_hedge_pct))) / 100.0
    fgn_bh = max(0.0, min(100.0, float(fgn_bond_hedge_pct))) / 100.0

    # Raw FX-pressure flows (+ = USD supply / KRW bullish)
    ca_raw = _v("ca")
    fdi_raw = -_v("fdi_net")
    nps_raw = -_v("res_pi_gov")
    hh_raw = -_v("res_pi_hh")
    ofc_bank_eq_raw = -(_v("pi_a_eq_ofc") + _v("pi_a_eq_bank"))
    ofc_bank_debt_raw = -(_v("pi_a_lt_ofc") + _v("pi_a_st_ofc") + _v("pi_a_lt_bank") + _v("pi_a_st_bank") + _v("pi_a_lt_cb"))
    # Capture any tiny unallocated central bank equity residual
    pi_a_residual = -_v("pi_asset") - (nps_raw + hh_raw + ofc_bank_eq_raw + ofc_bank_debt_raw)
    fgn_eq_raw = _v("pi_l_eq")
    fgn_debt_raw = _v("pi_l_debt")
    deriv_raw = -_v("deriv_net")

    # Spot-clearing adjusted flows (stripping FX-swap funded / hedged / retained legs)
    components: List[Dict[str, Any]] = [
        {
            "pillar": "Current Account (Exporter Supply)",
            "raw_fx_mn": ca_raw,
            "pass_through_pct": round(conv * 100.0, 0),
            "spot_fx_mn": ca_raw * conv,
            "channel": f"{int(round(conv*100))}% converted to KRW; {int(round((1-conv)*100))}% retained in USD deposits/trade credit",
        },
        {
            "pillar": "Direct Investment (Net FDI)",
            "raw_fx_mn": fdi_raw,
            "pass_through_pct": 100.0,
            "spot_fx_mn": fdi_raw,
            "channel": "Outbound corporate capex (US fabs/EV) minus inbound FDI",
        },
        {
            "pillar": "NPS / Gen. Gov Portfolio Outflows",
            "raw_fx_mn": nps_raw,
            "pass_through_pct": round((1.0 - nps_swap) * 100.0, 0),
            "spot_fx_mn": nps_raw * (1.0 - nps_swap),
            "channel": f"{int(round(nps_swap*100))}% funded via BOK–NPS FX swap line (non-spot)",
        },
        {
            "pillar": "Households / Nonfin Portfolio Outflows",
            "raw_fx_mn": hh_raw,
            "pass_through_pct": 100.0,
            "spot_fx_mn": hh_raw,
            "channel": "SEIBRO retail equities & bonds (predominantly unhedged spot)",
        },
        {
            "pillar": "Other Fin / Banks Equity Outflows",
            "raw_fx_mn": ofc_bank_eq_raw + pi_a_residual,
            "pass_through_pct": 100.0,
            "spot_fx_mn": ofc_bank_eq_raw + pi_a_residual,
            "channel": "Asset managers, ETFs, insurers & banks offshore equity",
        },
        {
            "pillar": "Other Fin / Banks / CB Debt Outflows",
            "raw_fx_mn": ofc_bank_debt_raw,
            "pass_through_pct": round((1.0 - res_dh) * 100.0, 0),
            "spot_fx_mn": ofc_bank_debt_raw * (1.0 - res_dh),
            "channel": f"{int(round(res_dh*100))}% FX-swap hedged by life insurers & banks",
        },
        {
            "pillar": "Foreign Equity Inflows (KOSPI/KOSDAQ)",
            "raw_fx_mn": fgn_eq_raw,
            "pass_through_pct": 100.0,
            "spot_fx_mn": fgn_eq_raw,
            "channel": "Unhedged cash equity rebalancing (watch forward tail hedge)",
        },
        {
            "pillar": "Foreign Debt / KTB Inflows",
            "raw_fx_mn": fgn_debt_raw,
            "pass_through_pct": round((1.0 - fgn_bh) * 100.0, 0),
            "spot_fx_mn": fgn_debt_raw * (1.0 - fgn_bh),
            "channel": f"{int(round(fgn_bh*100))}% hedged via CRS / FX swap basis arbitrage",
        },
        {
            "pillar": "Financial Derivatives (Net Settlement)",
            "raw_fx_mn": deriv_raw,
            "pass_through_pct": 100.0,
            "spot_fx_mn": deriv_raw,
            "channel": "Realized forward, NDF & option FX settlements",
        },
    ]

    net_spot_mn = sum(c["spot_fx_mn"] for c in components)
    goods_val = _v("goods")
    parked_val = max(0.0, _v("oi_a_trade") + _v("oi_a_dep_corp"))
    implied_retention_pct = round(min(100.0, (parked_val / goods_val) * 100.0), 1) if goods_val > 0 else 0.0

    # Latest 12M rolling sums for tape subtitles
    tail12 = enr.iloc[-12:].sum() if len(enr) >= 12 else enr.sum()

    return {
        "available": True,
        "latest_date": enr.index[-1].strftime("%Y-%m-%d"),
        "period_label": period_label,
        "window_months": window_n,
        "ca_mn": ca_raw,
        "ka_mn": _v("ka"),
        "fdi_fx_mn": fdi_raw,
        "pi_fx_mn": -_v("pi_net"),
        "pi_asset_raw_mn": _v("pi_asset"),
        "pi_liab_raw_mn": _v("pi_liab"),
        "pi_l_eq_mn": fgn_eq_raw,
        "pi_l_debt_mn": fgn_debt_raw,
        "nps_raw_mn": _v("res_pi_gov"),
        "hh_raw_mn": _v("res_pi_hh"),
        "other_inst_raw_mn": _v("res_pi_other_inst"),
        "deriv_fx_mn": deriv_raw,
        "oi_fx_mn": -_v("oi_net"),
        "reserves_bop_mn": _v("reserves_bop"),
        "eo_mn": _v("eo"),
        "basic_balance_mn": _v("basic_balance"),
        "broad_basic_balance_mn": _v("broad_basic_balance"),
        "bpm6_residual_mn": round(_v("ca") + _v("ka") - _v("fa") + _v("eo"), 2),
        "net_spot_fx_mn": net_spot_mn,
        "components": components,
        "implied_retention_pct": implied_retention_pct,
        "parked_usd_mn": parked_val,
        "ca_12m_bn": round(float(tail12.get("ca", 0.0)) / 1000.0, 1),
        "basic_12m_bn": round(float(tail12.get("basic_balance", 0.0)) / 1000.0, 1),
        "broad_12m_bn": round(float(tail12.get("broad_basic_balance", 0.0)) / 1000.0, 1),
        "bias": (
            "KRW Bullish (Spot USD Supply)"
            if net_spot_mn > 500
            else ("KRW Bearish (Spot USD Demand)" if net_spot_mn < -500 else "Balanced / Two-Way Flow")
        ),
    }
