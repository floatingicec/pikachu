# -*- coding: utf-8 -*-
"""Layer 2 FX & Exotics Pricer Adapter (implements ``PricerProtocol``).

Delegates valuation strictly to Pikachu's calibrated 5-pillar Residual-Spline-SABR,
65/35 Multi-Tenor TS-SLV, and Gaussian-Copula Dual-Digital engines using the
immutable Layer 1 ``MarketEnvironment`` + QuantLib ``JointCalendar`` value dates.
"""
from __future__ import annotations

import math
from typing import Dict, FrozenSet, Optional, Tuple

from src.data.access.types import DataStatus
from src.pricing.common.calendars import fx_value_dates, split_fx_pair
from src.pricing.common.contracts import (
    BaseInstrument,
    FxBarrierInstrument,
    FxDigitalInstrument,
    FxDualDigitalInstrument,
    FxTouchInstrument,
    FxVanillaInstrument,
    ValuationResult,
)
from src.pricing.common.market_env import MarketEnvironment
from src.pricing.fx_dual_digital_pricer import bivariate_gaussian_joint_prob
from src.pricing.fx_sabr_slv_pricer import (
    FXSABRSmile,
    calibrate_fx_sabr_smile,
    sabr_digital_price,
    sabr_erko_price,
    sabr_vanilla_price,
    slv_one_touch_price,
    slv_rko_price,
)


class FxPricerAdapter:
    """Thin Layer 2 adapter wrapping Pikachu's institutional FX & Exotics pricers."""

    asset_class: str = "fx"
    supported_kinds: FrozenSet[str] = frozenset({
        "fx_vanilla",
        "fx_digital",
        "fx_barrier",
        "fx_touch",
        "fx_dual_digital",
    })

    @staticmethod
    def _build_smile(
        pair: str,
        tenor_months: int,
        env: MarketEnvironment,
    ) -> Tuple[Optional[FXSABRSmile], Optional[Dict[str, object]], Optional[str]]:
        base, quote = split_fx_pair(pair)
        p6 = f"{base}{quote}"
        spot = env.get_fx_spot(p6)
        if spot is None or spot <= 0.0:
            return None, None, f"Missing FX spot for {p6} in MarketEnvironment"

        sm_data = env.get_fx_smile(p6, tenor_months)
        if sm_data is None or "atm" not in sm_data:
            return None, None, f"Missing FX vol smile for {p6} {tenor_months}M in MarketEnvironment"

        dates = fx_value_dates(p6, tenor_months, env.as_of_date)
        tau = float(dates["tau_exp"])
        rd = env.get_rate(quote, tau)
        rf = env.get_rate(base, tau)
        if rd is None or rf is None:
            return None, dates, f"Missing canonical rate curves for {base}/{quote} in MarketEnvironment"

        smile = calibrate_fx_sabr_smile(
            pair=p6,
            spot=spot,
            tau=tau,
            rd=rd,
            rf=rf,
            atm=float(sm_data["atm"]),
            rr25=float(sm_data.get("rr25", 0.0)),
            bf25=float(sm_data.get("bf25", 0.0)),
            rr10=sm_data.get("rr10"),
            bf10=sm_data.get("bf10"),
        )
        return smile, dates, None

    def _raw_pv_usd(
        self,
        instrument: BaseInstrument,
        env: MarketEnvironment,
    ) -> Tuple[Optional[float], str, Optional[float], str, Dict[str, object]]:
        """Compute ``(pv_ccy, ccy, pv_usd, model_name, diagnostics)`` without Greeks."""
        if isinstance(instrument, FxVanillaInstrument):
            base, quote = split_fx_pair(instrument.pair)
            smile, dates, err = self._build_smile(instrument.pair, instrument.tenor_months, env)
            if err or smile is None:
                return None, base, None, "SABR-5P", {"reason": err}
            res = sabr_vanilla_price(smile, instrument.strike, instrument.is_call)
            # price_pct_base is % of Base notional
            pv_base = (res["price_pct_base"] / 100.0) * float(instrument.notional)
            fx_to_usd = env.get_fx_rate_to_usd(base)
            if fx_to_usd is None:
                return None, base, None, "SABR-5P", {"reason": f"Missing USD conversion for {base}"}
            pv_usd = pv_base * fx_to_usd
            return pv_base, base, pv_usd, "SABR-5P Vanilla", {
                "spot": smile.spot,
                "vol_k_pct": round(res["vol"] * 100.0, 3),
                "calendar": dates.get("calendar_name") if dates else None,
                "expiry_date": dates.get("expiry_date") if dates else None,
            }

        if isinstance(instrument, FxDigitalInstrument):
            base, quote = split_fx_pair(instrument.pair)
            smile, dates, err = self._build_smile(instrument.pair, instrument.tenor_months, env)
            if err or smile is None:
                return None, quote, None, "SABR-BL Digital", {"reason": err}
            role = "BASE" if str(instrument.payout_ccy).lower() == "base" else "QUOTE"
            pay_ccy = base if role == "BASE" else quote
            res = sabr_digital_price(smile, instrument.strike, instrument.is_call, payout_role=role)
            pv_pay = float(res["prem_dec"]) * float(instrument.notional)
            fx_to_usd = env.get_fx_rate_to_usd(pay_ccy)
            if fx_to_usd is None:
                return None, pay_ccy, None, "SABR-BL Digital", {"reason": f"Missing USD conversion for {pay_ccy}"}
            return pv_pay, pay_ccy, pv_pay * fx_to_usd, "SABR-BL Digital", {
                "spot": smile.spot,
                "rn_prob": round(res["rn_prob"], 4),
                "vol_k_pct": round(res["vol_k"] * 100.0, 3),
                "calendar": dates.get("calendar_name") if dates else None,
            }

        if isinstance(instrument, FxBarrierInstrument):
            base, quote = split_fx_pair(instrument.pair)
            smile, dates, err = self._build_smile(instrument.pair, instrument.tenor_months, env)
            if err or smile is None:
                return None, base, None, "FX-SLV Barrier", {"reason": err}
            mon = str(instrument.monitoring).strip().lower()
            if mon == "continuous":
                pct_base = slv_rko_price(
                    smile,
                    instrument.strike,
                    instrument.barrier,
                    instrument.is_call,
                    val_date=dates.get("val_date") if dates else env.as_of_date,
                    expiry_date=dates.get("expiry_date") if dates else None,
                )
                model_name = "TS-SLV (65/35 LV/VV) Continuous RKO"
                diag: Dict[str, object] = {"price_pct_base": round(float(pct_base), 4)}
            else:
                res = sabr_erko_price(smile, instrument.strike, instrument.barrier, instrument.is_call)
                pct_base = float(res["erko_pct"])
                model_name = "SABR-BL Static ERKO"
                diag = {
                    "price_pct_base": round(pct_base, 4),
                    "prob_ko": round(float(res.get("prob_ko", 0.0)), 4),
                }
            pv_base = (float(pct_base) / 100.0) * float(instrument.notional)
            fx_to_usd = env.get_fx_rate_to_usd(base)
            if fx_to_usd is None:
                return None, base, None, model_name, {"reason": f"Missing USD conversion for {base}"}
            diag["spot"] = smile.spot
            diag["calendar"] = dates.get("calendar_name") if dates else None
            return pv_base, base, pv_base * fx_to_usd, model_name, diag

        if isinstance(instrument, FxTouchInstrument):
            base, quote = split_fx_pair(instrument.pair)
            smile, dates, err = self._build_smile(instrument.pair, instrument.tenor_months, env)
            if err or smile is None:
                return None, base, None, "SLV Touch", {"reason": err}
            role = "BASE" if str(instrument.payout_ccy).lower() == "base" else "QUOTE"
            pay_ccy = base if role == "BASE" else quote
            ttype = str(instrument.touch_type).strip().lower()
            is_upper = float(instrument.barrier) >= smile.spot
            ot = slv_one_touch_price(
                smile,
                instrument.barrier,
                is_upper=is_upper,
                payout_role=role,
                val_date=dates.get("val_date") if dates else env.as_of_date,
                expiry_date=dates.get("expiry_date") if dates else None,
            )
            df_pay = math.exp(-(smile.rf if role == "BASE" else smile.rd) * smile.tau)
            if ttype == "no_touch":
                pct = max(0.0, df_pay * 100.0 - float(ot["slv_pct"]))
                model_name = "SLV Continuous No-Touch"
            elif ttype == "dnt" and instrument.barrier_hi is not None:
                ot_hi = slv_one_touch_price(
                    smile,
                    float(instrument.barrier_hi),
                    is_upper=True,
                    payout_role=role,
                    val_date=dates.get("val_date") if dates else env.as_of_date,
                    expiry_date=dates.get("expiry_date") if dates else None,
                )
                ot_lo = slv_one_touch_price(
                    smile,
                    float(instrument.barrier),
                    is_upper=False,
                    payout_role=role,
                    val_date=dates.get("val_date") if dates else env.as_of_date,
                    expiry_date=dates.get("expiry_date") if dates else None,
                )
                pct = max(0.0, df_pay * 100.0 - float(ot_hi["slv_pct"]) - float(ot_lo["slv_pct"]))
                model_name = "SLV Double No-Touch"
            else:
                pct = float(ot["slv_pct"])
                model_name = "SLV Continuous One-Touch"

            pv_pay = (pct / 100.0) * float(instrument.notional)
            fx_to_usd = env.get_fx_rate_to_usd(pay_ccy)
            if fx_to_usd is None:
                return None, pay_ccy, None, model_name, {"reason": f"Missing USD conversion for {pay_ccy}"}
            return pv_pay, pay_ccy, pv_pay * fx_to_usd, model_name, {
                "spot": smile.spot,
                "price_pct": round(pct, 4),
                "calendar": dates.get("calendar_name") if dates else None,
            }

        if isinstance(instrument, FxDualDigitalInstrument):
            b1, q1 = split_fx_pair(instrument.pair1)
            b2, q2 = split_fx_pair(instrument.pair2)
            sm1, d1, e1 = self._build_smile(instrument.pair1, instrument.tenor_months, env)
            sm2, d2, e2 = self._build_smile(instrument.pair2, instrument.tenor_months, env)
            if e1 or sm1 is None:
                return None, "USD", None, "Gaussian-Copula Dual Digital", {"reason": e1}
            if e2 or sm2 is None:
                return None, "USD", None, "Gaussian-Copula Dual Digital", {"reason": e2}
            role1 = "QUOTE" if q1 == "USD" else "BASE"
            role2 = "QUOTE" if q2 == "USD" else "BASE"
            p1 = sabr_digital_price(sm1, instrument.strike1, instrument.is_call1, payout_role=role1)["rn_prob"]
            p2 = sabr_digital_price(sm2, instrument.strike2, instrument.is_call2, payout_role=role2)["rn_prob"]
            rho = (
                float(instrument.rho_override)
                if instrument.rho_override is not None
                else env.get_fx_correlation(instrument.pair1, instrument.pair2)
            )
            if rho is None:
                return None, "USD", None, "Gaussian-Copula Dual Digital", {
                    "reason": f"Missing correlation between {instrument.pair1} and {instrument.pair2}"
                }
            p_joint = bivariate_gaussian_joint_prob(p1, p2, rho, instrument.is_call1, instrument.is_call2)
            r_usd = env.get_rate("USD", sm1.tau)
            df_usd = math.exp(-float(r_usd or 0.0) * sm1.tau)
            pv_usd = df_usd * p_joint * float(instrument.notional)
            return pv_usd, "USD", pv_usd, "SABR + Gaussian-Copula Dual Digital", {
                "p1": round(p1, 4),
                "p2": round(p2, 4),
                "rho": round(rho, 4),
                "p_joint": round(p_joint, 4),
            }

        return None, "USD", None, "FxPricerAdapter", {"reason": f"Unsupported FX instrument kind: {instrument.instrument_kind}"}

    def price(self, instrument: BaseInstrument, env: MarketEnvironment) -> ValuationResult:
        """Price FX instrument and compute bump-and-revalue 1st & 2nd order USD Greeks."""
        pv_ccy, ccy, pv_usd, model_name, diag = self._raw_pv_usd(instrument, env)
        if pv_ccy is None or pv_usd is None or not math.isfinite(pv_usd):
            return ValuationResult.unavailable(
                instrument,
                reason=str(diag.get("reason", "FX valuation unavailable")),
                ccy=ccy,
                as_of_date=env.as_of_date,
                model_name=model_name,
            )

        greeks: Dict[str, float] = {}
        # Compute Greeks cleanly via in-memory MarketEnvironment bumps
        if isinstance(instrument, FxDualDigitalInstrument):
            # Correlation sensitivity (Cega = dPV_USD / d(rho))
            h_rho = 0.05
            _, _, pv_rp, _, _ = self._raw_pv_usd(instrument, env.bump(corr_shift=+h_rho))
            _, _, pv_rm, _, _ = self._raw_pv_usd(instrument, env.bump(corr_shift=-h_rho))
            if pv_rp is not None and pv_rm is not None:
                greeks["cega"] = (pv_rp - pv_rm) / (2.0 * h_rho)
        else:
            pair = getattr(instrument, "pair", None)
            if pair:
                p6 = "".join(split_fx_pair(pair))
                spot = env.get_fx_spot(p6)
                if spot and spot > 0:
                    eps_s = 0.005  # 0.5% relative spot bump
                    ds = spot * eps_s
                    eps_v_pts = 0.5  # 0.5 vol pt = 0.005 decimal
                    dv = eps_v_pts / 100.0

                    _, _, pv_sp, _, _ = self._raw_pv_usd(instrument, env.bump(fx_pct={p6: +eps_s}))
                    _, _, pv_sm, _, _ = self._raw_pv_usd(instrument, env.bump(fx_pct={p6: -eps_s}))
                    _, _, pv_vp, _, _ = self._raw_pv_usd(instrument, env.bump(vol_pts={p6: +eps_v_pts}))
                    _, _, pv_vm, _, _ = self._raw_pv_usd(instrument, env.bump(vol_pts={p6: -eps_v_pts}))
                    _, _, pv_sp_vp, _, _ = self._raw_pv_usd(instrument, env.bump(fx_pct={p6: +eps_s}, vol_pts={p6: +eps_v_pts}))
                    _, _, pv_sm_vm, _, _ = self._raw_pv_usd(instrument, env.bump(fx_pct={p6: -eps_s}, vol_pts={p6: -eps_v_pts}))
                    _, _, pv_sp_vm, _, _ = self._raw_pv_usd(instrument, env.bump(fx_pct={p6: +eps_s}, vol_pts={p6: -eps_v_pts}))
                    _, _, pv_sm_vp, _, _ = self._raw_pv_usd(instrument, env.bump(fx_pct={p6: -eps_s}, vol_pts={p6: +eps_v_pts}))

                    if pv_sp is not None and pv_sm is not None:
                        greeks["delta"] = (pv_sp - pv_sm) / (2.0 * ds)
                        greeks["gamma"] = (pv_sp - 2.0 * pv_usd + pv_sm) / (ds * ds)
                    if pv_vp is not None and pv_vm is not None:
                        greeks["vega"] = (pv_vp - pv_vm) / (2.0 * dv)
                        greeks["volga"] = (pv_vp - 2.0 * pv_usd + pv_vm) / (dv * dv)
                    if None not in (pv_sp_vp, pv_sm_vm, pv_sp_vm, pv_sm_vp):
                        greeks["vanna"] = (pv_sp_vp - pv_sp_vm - pv_sm_vp + pv_sm_vm) / (4.0 * ds * dv)

                    # Theta via 1-day roll forward (annualized)
                    _, _, pv_t1, _, _ = self._raw_pv_usd(instrument, env.bump(dt_days=1))
                    if pv_t1 is not None:
                        greeks["theta"] = (pv_t1 - pv_usd) * 365.0

        return ValuationResult(
            instrument_id=instrument.instrument_id,
            asset_class=self.asset_class,
            instrument_kind=instrument.instrument_kind,
            pv=float(pv_ccy),
            ccy=ccy,
            pv_usd=float(pv_usd),
            greeks=greeks,
            status=DataStatus.VALID,
            as_of_date=env.as_of_date,
            model_name=model_name,
            diagnostics=diag,
        )
