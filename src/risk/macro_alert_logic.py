from __future__ import annotations

from datetime import date
from typing import Dict, List, Optional


def check_alert_thresholds(
    current_z: float,
    previous_z: float,
    prev_3m_z: Optional[float] = None,
    pillar_scores: Optional[Dict[str, float]] = None,
    as_of_date: Optional[str] = None,
) -> dict:
    """Evaluate macro alert thresholds and return structured rule diagnostics."""
    eval_dt = str(as_of_date or date.today())[:10]
    vel_1m = float(current_z - previous_z)
    vel_3m = float(current_z - prev_3m_z) if prev_3m_z is not None else vel_1m

    p_vals = [float(v) for v in pillar_scores.values()] if pillar_scores else [float(current_z)]
    max_abs_pillar = max((abs(v) for v in p_vals), default=abs(current_z))
    dispersion = float(max(p_vals) - min(p_vals)) if len(p_vals) >= 2 else 0.0

    rules: List[Dict[str, str]] = [
        {
            "Rule": "Composite Level Extremes",
            "Metric": "|Composite Z| >= 1.50σ",
            "Threshold": "±1.50σ",
            "Observed": f"{current_z:+.2f}σ",
            "Status": "BREACH" if abs(current_z) >= 1.5 else ("WATCH" if abs(current_z) >= 1.0 else "NORMAL"),
            "Evaluated At": eval_dt,
        },
        {
            "Rule": "1M Z-Score Velocity Shock",
            "Metric": "|Δ1M Z| >= 0.75σ",
            "Threshold": "±0.75σ",
            "Observed": f"{vel_1m:+.2f}σ",
            "Status": "BREACH" if abs(vel_1m) >= 0.75 else ("WATCH" if abs(vel_1m) >= 0.45 else "NORMAL"),
            "Evaluated At": eval_dt,
        },
        {
            "Rule": "3M Trend Inflection",
            "Metric": "|Δ3M Z| >= 1.00σ",
            "Threshold": "±1.00σ",
            "Observed": f"{vel_3m:+.2f}σ",
            "Status": "BREACH" if abs(vel_3m) >= 1.00 else ("WATCH" if abs(vel_3m) >= 0.60 else "NORMAL"),
            "Evaluated At": eval_dt,
        },
        {
            "Rule": "Single-Pillar Dislocation",
            "Metric": "max |Pillar Z| >= 1.75σ",
            "Threshold": "±1.75σ",
            "Observed": f"{max_abs_pillar:.2f}σ",
            "Status": "BREACH" if max_abs_pillar >= 1.75 else ("WATCH" if max_abs_pillar >= 1.25 else "NORMAL"),
            "Evaluated At": eval_dt,
        },
        {
            "Rule": "Cross-Pillar Dispersion",
            "Metric": "Max - Min Pillar Z >= 2.00σ",
            "Threshold": "2.00σ",
            "Observed": f"{dispersion:.2f}σ",
            "Status": "BREACH" if dispersion >= 2.00 else ("WATCH" if dispersion >= 1.25 else "NORMAL"),
            "Evaluated At": eval_dt,
        },
    ]

    messages = []
    if current_z > 1.5:
        messages.append(f"Extreme Expansionary composite ({current_z:+.2f}σ >= +1.50σ)")
    elif current_z < -1.5:
        messages.append(f"Extreme Contractionary composite ({current_z:+.2f}σ <= -1.50σ)")

    if abs(vel_1m) >= 0.50:
        direction = "upward" if vel_1m > 0 else "downward"
        messages.append(f"1M Z velocity shock ({direction} Δ1M={vel_1m:+.2f}σ on {eval_dt})")

    if max_abs_pillar >= 1.75 and pillar_scores:
        ext_pillar = max(pillar_scores.items(), key=lambda kv: abs(kv[1]))
        messages.append(f"Single-pillar extreme in {ext_pillar[0]} ({ext_pillar[1]:+.2f}σ)")

    is_alert = bool(messages) or any(r["Status"] == "BREACH" for r in rules)
    return {
        "is_alert": is_alert,
        "message": " | ".join(messages) if messages else "All composite & pillar guardrails within normal bounds.",
        "rules": rules,
        "evaluated_at": eval_dt,
    }


def get_regime_playbook(
    regime: str,
    dominant_pillar: str,
    pillar_scores: Optional[Dict[str, float]] = None,
) -> str:
    """Return structured institutional trade expression & risk playbook tailored to regime and dominant pillar."""
    dom = str(dominant_pillar or "Composite")
    dom_z = pillar_scores.get(dom, 0.0) if pillar_scores else 0.0

    if "Contractionary" in regime:
        if "Volatility" in dom or "Financial" in dom:
            return (
                "### Defensive Convexity & Liquidity Protection\n"
                f"- **Primary Catalyst**: {dom} (`{dom_z:+.2f}σ`) — volatility spike / credit tightening.\n"
                "- **Primary Expression**: Long USD vs High-Beta EM/AUD (`Short AUDUSD` / `Long USDKRW 3M NDF`), Long US 10Y Duration (`Receive 10Y SOFR`), Buy 3M `SPX` 25Δ Put Spread.\n"
                "- **Vol-Targeted Sizing**: 0.75% NAV per leg at 10% annualized vol budget; cap gross carry exposure <= 0.5x.\n"
                "- **Invalidation / Stop**: Exit if Composite Z recovers above `-0.25σ` AND `VIX Index` closes below `18.0` for 3 consecutive days."
            )
        return (
            "### Broad Macro Contraction & Flight-to-Quality\n"
            f"- **Primary Catalyst**: {dom} (`{dom_z:+.2f}σ`) leading downside surprise.\n"
            "- **Primary Expression**: Receive Belly Duration (`Long ZN` / `Receive USD 5Y SOFR`), `Long USDJPY Put / Short JPY` conditional hedge, `Long Gold (XAUUSD)` vs `Short Copper (HG1)`.\n"
            "- **Vol-Targeted Sizing**: 1.00% NAV duration risk + 0.50% NAV FX defensive overlay.\n"
            "- **Invalidation / Stop**: Composite Z crosses above `+0.10σ` or US 2s10s steepens > +35 bps on expansionary NFP."
        )

    if "Expansionary" in regime:
        if "Chinese" in dom or "Commodit" in dom:
            return (
                "### China / Cyclical Re-Acceleration Basket\n"
                f"- **Primary Catalyst**: {dom} (`{dom_z:+.2f}σ`) driving global industrial impulse.\n"
                "- **Primary Expression**: `Long Copper (HG1)` vs `Gold (XAUUSD)`, `Long AUDUSD` / `Short USDCNH`, `Pay EUR/USD Cross-Asset Cyclical Spreads`.\n"
                "- **Vol-Targeted Sizing**: 1.00% NAV cyclical basket scaled inversely by 21D realized vol.\n"
                "- **Invalidation / Stop**: Stop below `-1.0x ATR(14)` on `HG1 Comdty` or if `Chinese Macro` Z drops below `-0.50σ`."
            )
        return (
            "### Pro-Cyclical Expansion & Reflation Carry\n"
            f"- **Primary Catalyst**: {dom} (`{dom_z:+.2f}σ`) with positive macro breadth.\n"
            "- **Primary Expression**: `Long SPX / RTY Equal-Risk`, `2s10s UST Steepener` (`Receive 2Y / Pay 10Y SOFR`), selective `Long EM Carry (USDMXN Short / AUDUSD Long)` funded in CHF/JPY.\n"
            "- **Vol-Targeted Sizing**: 1.00% NAV per sleeve; rebalance weekly at 10% portfolio vol target.\n"
            "- **Invalidation / Stop**: Cut cyclical longs if Composite 1M Z drops `< -0.50σ` or `VIX > 25`."
        )

    # Neutral / Transitioning regime — tailor specifically to dominant pillar dislocation
    if "Breakeven" in dom:
        direction = "Disinflation / TIPS Cheapening" if dom_z < 0 else "Reflationary Breakeven Widening"
        expr = (
            "`Long 10Y UST Nominal vs Short 10Y TIPS` (or fade extreme breakeven compression above 2.15% floor via tactical `Long 5Y5Y Breakeven`)"
            if dom_z < 0
            else "`Pay 5Y5Y Inflation Swap`, `Long Energy / Short Long-End Nominal Duration`"
        )
        return (
            f"### {direction} (Transition Regime)\n"
            f"- **Dominant Dislocation**: {dom} (`{dom_z:+.2f}σ`) while Composite Z sits in neutral zone.\n"
            f"- **Primary Expression**: {expr}; pair with USD Range-Bound Iron Condor (`EURUSD 3M 25Δ Strangle` RV hedge).\n"
            "- **Vol-Targeted Sizing**: Reduced 0.50% NAV risk budget given mixed cross-pillar coherence; DV01-matched curve legs.\n"
            "- **Invalidation / Stop**: Close RV trade if Breakeven Z mean-reverts inside `±0.50σ` or extends beyond `±2.50σ` (momentum breakout)."
        )

    if "Yield Curve" in dom:
        return (
            "### Curve Relative Value & 2s5s10s Belly Neutrality\n"
            f"- **Dominant Dislocation**: {dom} (`{dom_z:+.2f}σ`) in Neutral Composite regime.\n"
            "- **Primary Expression**: `2s10s SOFR Steepener` (if curve flat/negative) or `2s5s10s Butterfly` weighted `(+1 : -2 : +1)` DV01-neutral to harvest roll-down carry.\n"
            "- **Vol-Targeted Sizing**: `$10k/bp` curve risk limit; 0.50% NAV stop on 12 bps adverse curve shift.\n"
            "- **Invalidation / Stop**: Exit ahead of FOMC/CPI print if 1M curve Z delta accelerates `> 0.75σ`."
        )

    return (
        "### Range-Bound Relative Value & Selective Vol-Adjusted Carry\n"
        f"- **Dominant Pillar**: {dom} (`{dom_z:+.2f}σ`) in Neutral / Transitioning Macro Regime.\n"
        "- **Primary Expression**: Market-neutral Cross-Asset Pairs (`Long EURUSD / Short GBPUSD` cointegration mean-reversion, selective `Long MXN / Short CHF` vol-capped carry) + `Short SPX Variance` vs `Long Tail Protection (VIX 30C)`.\n"
        "- **Vol-Targeted Sizing**: 0.50%–0.75% NAV capped per leg; delta-neutral beta `|β| <= 0.05`.\n"
        "- **Invalidation / Stop**: De-risk if Composite Z breaks outside `±0.75σ` or cross-pillar 1M velocity triggers BREACH."
    )
