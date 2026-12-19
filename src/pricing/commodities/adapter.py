# -*- coding: utf-8 -*-
"""Layer 2 Commodities Pricer Adapter (implements ``PricerProtocol``).

Values Commodity Futures (mark-to-market on canonical strip) and Commodity
Options (exact analytical Black-76 with 1st & 2nd order Greeks: Delta, Gamma,
Vega, Theta, Vanna, Volga, DV01) strictly against immutable ``MarketEnvironment``.
"""
from __future__ import annotations

import math
from typing import Dict, FrozenSet

from scipy.special import ndtr

from src.data.access.types import DataStatus
from src.pricing.common.contracts import (
    BaseInstrument,
    CommodityFutureInstrument,
    CommodityOptionInstrument,
    ValuationResult,
)
from src.pricing.common.market_env import MarketEnvironment


def _norm_pdf(x: float) -> float:
    return math.exp(-0.5 * x * x) / math.sqrt(2.0 * math.pi)


class CommoditiesPricerAdapter:
    """Thin Layer 2 adapter for Commodity Futures and Black-76 Commodity Options."""

    asset_class: str = "commodities"
    supported_kinds: FrozenSet[str] = frozenset({"commodity_future", "commodity_option"})

    def price(self, instrument: BaseInstrument, env: MarketEnvironment) -> ValuationResult:
        if isinstance(instrument, CommodityFutureInstrument):
            return self._price_future(instrument, env)
        if isinstance(instrument, CommodityOptionInstrument):
            return self._price_option(instrument, env)
        return ValuationResult.unavailable(
            instrument,
            reason=f"Unsupported Commodities instrument kind: {instrument.instrument_kind}",
            as_of_date=env.as_of_date,
            model_name="CommoditiesPricerAdapter",
        )

    def _price_future(
        self,
        instrument: CommodityFutureInstrument,
        env: MarketEnvironment,
    ) -> ValuationResult:
        ccy = str(instrument.ccy or "USD").strip().upper()[:3]
        fwd_px = env.get_commodity_price(instrument.symbol, instrument.contract_index)
        if fwd_px is None or fwd_px <= 0.0:
            return ValuationResult.unavailable(
                instrument,
                reason=f"Missing futures strip price for {instrument.symbol} idx={instrument.contract_index}",
                ccy=ccy,
                as_of_date=env.as_of_date,
                model_name="Futures Strip MTM",
            )
        fx_to_usd = env.get_fx_rate_to_usd(ccy)
        if fx_to_usd is None:
            return ValuationResult.unavailable(
                instrument,
                reason=f"Missing USD FX conversion for {ccy}",
                ccy=ccy,
                as_of_date=env.as_of_date,
                model_name="Futures Strip MTM",
            )

        scale = float(instrument.quantity) * float(instrument.contract_multiplier)
        entry = float(instrument.entry_price) if instrument.entry_price is not None else fwd_px
        pv_ccy = (fwd_px - entry) * scale
        pv_usd = pv_ccy * fx_to_usd
        delta_usd = scale * fx_to_usd

        return ValuationResult(
            instrument_id=instrument.instrument_id,
            asset_class=self.asset_class,
            instrument_kind=instrument.instrument_kind,
            pv=pv_ccy,
            ccy=ccy,
            pv_usd=pv_usd,
            greeks={"delta": delta_usd, "gamma": 0.0, "vega": 0.0, "theta": 0.0},
            status=DataStatus.VALID,
            as_of_date=env.as_of_date,
            model_name="Commodity Futures Strip MTM",
            diagnostics={
                "symbol": instrument.symbol,
                "contract_index": instrument.contract_index,
                "futures_price": round(fwd_px, 4),
                "entry_price": round(entry, 4),
            },
        )

    def _price_option(
        self,
        instrument: CommodityOptionInstrument,
        env: MarketEnvironment,
    ) -> ValuationResult:
        ccy = str(instrument.ccy or "USD").strip().upper()[:3]
        F = env.get_commodity_price(instrument.symbol, instrument.contract_index)
        if F is None or F <= 0.0:
            return ValuationResult.unavailable(
                instrument,
                reason=f"Missing futures price for {instrument.symbol} idx={instrument.contract_index}",
                ccy=ccy,
                as_of_date=env.as_of_date,
                model_name="Black-76 Commodity Option",
            )
        vol = (
            float(instrument.vol_override)
            if instrument.vol_override is not None
            else env.get_commodity_vol(instrument.symbol)
        )
        if vol is None or vol <= 0.0:
            return ValuationResult.unavailable(
                instrument,
                reason=f"Missing volatility for {instrument.symbol}",
                ccy=ccy,
                as_of_date=env.as_of_date,
                model_name="Black-76 Commodity Option",
            )
        r = env.get_rate(ccy, float(instrument.tenor_years))
        if r is None:
            return ValuationResult.unavailable(
                instrument,
                reason=f"Missing discount curve for {ccy}",
                ccy=ccy,
                as_of_date=env.as_of_date,
                model_name="Black-76 Commodity Option",
            )
        fx_to_usd = env.get_fx_rate_to_usd(ccy)
        if fx_to_usd is None:
            return ValuationResult.unavailable(
                instrument,
                reason=f"Missing USD FX conversion for {ccy}",
                ccy=ccy,
                as_of_date=env.as_of_date,
                model_name="Black-76 Commodity Option",
            )

        K = float(instrument.strike)
        T = max(float(instrument.tenor_years), 1.0 / 365.0)
        sqrt_t = math.sqrt(T)
        sig_sqrt_t = vol * sqrt_t
        df = math.exp(-r * T)

        d1 = (math.log(F / K) + 0.5 * vol * vol * T) / sig_sqrt_t
        d2 = d1 - sig_sqrt_t
        pdf_d1 = _norm_pdf(d1)

        if instrument.is_call:
            nd1 = float(ndtr(d1))
            nd2 = float(ndtr(d2))
            unit_pv = df * (F * nd1 - K * nd2)
            unit_delta = df * nd1
        else:
            n_md1 = float(ndtr(-d1))
            n_md2 = float(ndtr(-d2))
            unit_pv = df * (K * n_md2 - F * n_md1)
            unit_delta = -df * n_md1

        # Exact Black-76 1st & 2nd order Greeks (per unit underlying)
        unit_gamma = df * pdf_d1 / (F * sig_sqrt_t)
        unit_vega = df * F * pdf_d1 * sqrt_t
        unit_vanna = -df * pdf_d1 * d2 / vol
        unit_volga = unit_vega * (d1 * d2) / vol
        # Theta (annualized dV/dt = -dV/dT)
        unit_theta = -df * (F * pdf_d1 * vol) / (2.0 * sqrt_t) + r * unit_pv
        # DV01 (per +1bp = +0.0001 shift in discount rate r)
        unit_dv01 = -T * unit_pv * 1e-4

        scale = float(instrument.quantity) * float(instrument.contract_multiplier)
        usd_scale = scale * fx_to_usd
        pv_ccy = unit_pv * scale
        pv_usd = unit_pv * usd_scale

        return ValuationResult(
            instrument_id=instrument.instrument_id,
            asset_class=self.asset_class,
            instrument_kind=instrument.instrument_kind,
            pv=pv_ccy,
            ccy=ccy,
            pv_usd=pv_usd,
            greeks={
                "delta": unit_delta * usd_scale,
                "gamma": unit_gamma * usd_scale,
                "vega": unit_vega * usd_scale,
                "theta": unit_theta * usd_scale,
                "vanna": unit_vanna * usd_scale,
                "volga": unit_volga * usd_scale,
                "dv01": unit_dv01 * usd_scale,
            },
            status=DataStatus.VALID,
            as_of_date=env.as_of_date,
            model_name="Black-76 Commodity Option",
            diagnostics={
                "symbol": instrument.symbol,
                "futures_price": round(F, 4),
                "strike": round(K, 4),
                "vol_pct": round(vol * 100.0, 2),
                "rate_pct": round(r * 100.0, 3),
            },
        )
