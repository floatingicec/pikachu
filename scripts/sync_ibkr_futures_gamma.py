# -*- coding: utf-8 -*-
"""CLI sync script: Pull daily OHLCV, Futures OI, and FOP Option Chains from IBKR TWS."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.data.access.providers.ibkr import refresh_all_ibkr_gamma_and_oi
from src.risk.futures_gamma_positioning_engine import compute_all_markets_overview


def main() -> None:
    res = refresh_all_ibkr_gamma_and_oi()
    print("=== IBKR TWS SYNC RESULT ===")
    print(json.dumps(res, indent=2, default=str))

    print("\n=== 5-MARKET GEX & POSITIONING OVERVIEW ===")
    rows = compute_all_markets_overview()
    for r in rows:
        print(
            f"  {r['market_key']:4s} | spot={r['spot']} | futOI={r['futures_oi']} | "
            f"GEX={r['net_gex']} {r['gex_unit']} (pin={r['gross_pin_gex']}) | "
            f"flip={r['gamma_flip']} callW={r['call_wall']} putW={r['put_wall']} [{r['gex_status']}] | "
            f"COT_Z={r['cot_z_3y']} CTA={r['cta_signal']} Comp={r['composite_position_score']} ({r['crowding_regime']})"
        )


if __name__ == "__main__":
    main()
