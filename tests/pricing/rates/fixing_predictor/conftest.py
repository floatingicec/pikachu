from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from src.pricing.rates.fixing_predictor.types import BenchmarkId

_PANEL_CFG = {
    BenchmarkId.HIBOR_ON: (4.75, 7.80, -18.0, 48.0, 10000.0, 1, 0.045),
    BenchmarkId.HIBOR_1M: (4.75, 7.80, -110.0, 48.0, 10000.0, 30, 0.030),
    BenchmarkId.SORA_ON: (3.40, 1.33, -14.0, 20.0, 10000.0, 1, 0.035),
    BenchmarkId.THOR_ON: (2.25, 34.50, -0.25, 110.0, 100.0, 1, 0.020),
}


def make_rates_panel(
    benchmark_id: BenchmarkId = BenchmarkId.HIBOR_ON,
    n_days: int = 420,
    seed: int = 7,
) -> pd.DataFrame:
    """Deterministic rates panel fixture confined strictly to tests."""
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2024-01-02", periods=n_days, name="date")
    pol0, spot0, fwd0, liq0, _, tenor, sig = _PANEL_CFG[benchmark_id]
    steps = np.where(np.arange(n_days) > n_days // 2, -0.50, 0.0)
    policy = pol0 + steps
    sofr = 4.85 + steps + rng.normal(0.0, 0.015, n_days)
    spot = spot0 + np.cumsum(rng.normal(0.0, spot0 * 0.0004, n_days))
    if benchmark_id in (BenchmarkId.HIBOR_ON, BenchmarkId.HIBOR_1M):
        spot = np.clip(spot, 7.752, 7.848)
    fwd_pts = fwd0 + rng.normal(0.0, abs(fwd0) * 0.08, n_days)
    liq = np.clip(liq0 + np.cumsum(rng.normal(0.0, 0.6, n_days)), 12.0, 200.0)
    is_me = idx.is_month_end.astype(float)
    is_qe = idx.is_quarter_end.astype(float)
    fixing = np.empty(n_days, dtype=float)
    fixing[0] = policy[0] - 0.15
    for t in range(1, n_days):
        liq_push = 0.08 * max(0.0, (45.0 - liq[t - 1]) / 10.0)
        turn = 0.18 * is_qe[t] + 0.06 * is_me[t]
        eq = 0.70 * policy[t - 1] + 0.30 * sofr[t - 1] - 0.15
        fixing[t] = 0.78 * fixing[t - 1] + 0.22 * eq + liq_push + turn + rng.normal(0.0, sig)
    return pd.DataFrame(
        {
            "fixing": fixing,
            "policy_rate": policy,
            "us_sofr": sofr,
            "us_effr": sofr - 0.02,
            "fed_on_rrp": np.clip(180.0 - 0.35 * np.arange(n_days), 25.0, 500.0),
            "us_tga": 720000.0 + 1500.0 * ((np.arange(n_days) % 10) - 4.5),
            "spot_fx": spot,
            "fwd_points": fwd_pts,
            "fwd_tenor_days": float(tenor),
            "liquidity_metric": liq,
            "closing_balance": liq,
            "opening_balance": np.concatenate([[liq[0]], liq[:-1]]),
            "ois_1m": fixing + 0.04 + rng.normal(0.0, 0.01, n_days),
            "ois_3m": fixing + 0.08 + rng.normal(0.0, 0.01, n_days),
            "cnh_cnrr007": 1.85 + 0.15 * steps + rng.normal(0.0, 0.02, n_days),
            "usd_ois_1m": sofr - 0.03 + rng.normal(0.0, 0.01, n_days),
        },
        index=idx,
    )


@pytest.fixture
def rates_panel() -> pd.DataFrame:
    """Default deterministic HIBOR_ON rates panel fixture."""
    return make_rates_panel()


@pytest.fixture
def rates_panel_factory():
    """Factory fixture returning deterministic rates panels for any benchmark."""
    return make_rates_panel
