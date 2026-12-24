"""Phase 3 verification tests: thread-safe QuantLib lock, RunManifest, zero-pickle caches, Layer 2 convergence."""

from __future__ import annotations

import ast
from concurrent.futures import ThreadPoolExecutor
import datetime as dt
import json
from pathlib import Path
import re

import numpy as np
import pandas as pd
from pydantic import ValidationError
import pytest
import QuantLib as ql

from src.backtest.data import BacktestData
from src.backtest.dnt_barrier_backtester import DNTBarrierBacktester, price_dnt_layer2
from src.backtest.engine import run_backtest
from src.backtest.fx_vol_backtest_engine import FXVolBacktestConfig, run_fx_vol_backtest
from src.backtest.fx_vol_portfolio_engine import (
    FXVolPortfolioConfig,
    FXVolPortfolioLeg,
    run_fx_vol_portfolio_backtest,
)
from src.backtest.manifest import (
    BacktestRunManifest,
    build_run_manifest,
    build_versioned_cache_key,
    compute_config_hash,
)
from src.backtest.matrix.orchestrator import load_matrix_snapshot, save_matrix_snapshot
from src.backtest.matrix.types import MatrixConfig, MatrixRunResult, StrategyDetail, StrategyWindowRow
from src.backtest.portfolio_backtester import PortfolioBacktester
from src.backtest.rates_rv_backtester import RatesRVBacktester
from src.backtest.validation import export_html_tearsheet
from src.pricing.common.contracts import InterestRateSwapInstrument
from src.pricing.common.market_env import MarketEnvironment
from src.pricing.common.ql_context import ql_eval_context
from src.pricing.ql_opt import ql_opt
from src.pricing.rates.adapter import RatesPricerAdapter

REPO_ROOT = Path(__file__).resolve().parents[2]


def _make_market_env(as_of: dt.date, usd_rate_pct: float = 4.25, spot: float = 1.085) -> MarketEnvironment:
    return MarketEnvironment(
        as_of_date=as_of,
        curves={
            "USD_SOFR_OIS": {"1M": usd_rate_pct, "1Y": usd_rate_pct, "2Y": usd_rate_pct + 0.1, "5Y": usd_rate_pct + 0.2, "10Y": usd_rate_pct + 0.3},
            "EUR-OIS": {"1M": 2.50, "1Y": 2.50, "5Y": 2.65, "10Y": 2.80},
        },
        fx_spots={"EURUSD": spot},
        fx_smiles={("EURUSD", 3): {"atm": 0.08, "rr25": -0.005, "bf25": 0.003}},
    )


def test_multithread_quantlib_eval_context_isolation():
    """Concurrent multi-date QuantLib option & swap pricing matches serial references with zero date leakage."""
    sentinel = ql.Date(15, 1, 2024)
    ql.Settings.instance().evaluationDate = sentinel
    adapter = RatesPricerAdapter()
    dates = [dt.date(2024, 3, 15), dt.date(2025, 6, 20), dt.date(2026, 9, 18), dt.date(2027, 1, 15)]

    def _price_pair(d: dt.date) -> tuple[float, float]:
        exp = d + dt.timedelta(days=90)
        opt = ql_opt.van_opt(100.0, 102.0, exp, d, "call", 0.04, 0.20, div_yield=0.01)
        swap = InterestRateSwapInstrument("IRS_5Y", currency="USD", maturity_years=5, fixed_rate=0.04, notional=10_000_000.0, payer=True)
        val = adapter.price(swap, _make_market_env(d, usd_rate_pct=4.50))
        return float(opt["price"]), float(val.pv_usd)

    refs = {d: _price_pair(d) for d in dates}
    tasks = [dates[i % len(dates)] for i in range(40)]

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(_price_pair, tasks))

    for d, (p_opt, p_swap) in zip(tasks, results):
        ref_opt, ref_swap = refs[d]
        assert p_opt == pytest.approx(ref_opt, rel=1e-10, abs=1e-10)
        assert p_swap == pytest.approx(ref_swap, rel=1e-9, abs=1e-6)

    assert ql.Settings.instance().evaluationDate == sentinel


def test_no_unprotected_ql_evaluation_date_mutations_and_zero_pickle():
    """Verify only ql_context.py mutates evaluationDate and zero pickle exists in src/backtest."""
    eval_re = re.compile(r"evaluationDate\s*=")
    offenders: list[str] = []
    for root_dir in (REPO_ROOT / "src" / "backtest", REPO_ROOT / "src" / "pricing"):
        for py in root_dir.rglob("*.py"):
            rel = py.relative_to(REPO_ROOT).as_posix()
            if "fixing_predictor" in rel or rel == "src/pricing/common/ql_context.py":
                continue
            txt = py.read_text(encoding="utf-8", errors="ignore")
            if eval_re.search(txt):
                offenders.append(rel)
    assert offenders == [], f"Unprotected evaluationDate mutations found: {offenders}"

    pickle_offenders: list[str] = []
    for py in (REPO_ROOT / "src" / "backtest").rglob("*.py"):
        txt = py.read_text(encoding="utf-8", errors="ignore")
        if re.search(r"\bimport\s+pickle\b|\bpickle\.(load|loads|dump|dumps)\b", txt):
            pickle_offenders.append(py.relative_to(REPO_ROOT).as_posix())
    assert pickle_offenders == [], f"Raw pickle usage found in src/backtest: {pickle_offenders}"


def test_run_manifest_immutability_determinism_and_tearsheet_rendering():
    """Verify BacktestRunManifest is frozen, deterministic, strict-JSON, and renders in HTML tearsheet."""
    h1 = compute_config_hash({"b": 2, "a": 1, "nan_v": float("nan")})
    h2 = compute_config_hash({"a": 1, "b": 2, "nan_v": None})
    assert h1 == h2
    assert len(h1) == 64

    m = build_run_manifest(
        engine_tier="tier1_vectorized",
        config={"strategy": "momentum", "lookback": 20},
        snapshot_ids=["snap_001", "snap_001"],
        knowledge_cutoff=dt.datetime(2026, 12, 1, 23, 59, 59, tzinfo=dt.timezone.utc),
        seed=42,
        pit_warnings=["PIT_FALLBACK_NULL_AVAILABLE_AT"],
        data_grading=2,
        data_status="DEGRADED",
    )
    assert m.snapshot_ids == ("snap_001",)
    assert m.git_sha and len(m.git_sha) >= 6
    parsed = json.loads(m.to_strict_json())
    assert parsed["config_hash"] == m.config_hash
    with pytest.raises(ValidationError):
        m.data_grading = 1  # type: ignore[misc]

    k1 = build_versioned_cache_key(m.config_hash, "2026-12-01T00:00:00Z")
    k2 = build_versioned_cache_key(m.config_hash, "2026-12-02T00:00:00Z")
    assert k1 != k2

    idx = pd.bdate_range("2026-01-02", periods=60)
    rets = pd.Series(np.full(60, 0.001), index=idx)
    html_doc = export_html_tearsheet(rets, manifest=m)
    assert m.config_hash[:12] in html_doc
    assert m.git_sha in html_doc
    assert "tier1_vectorized" in html_doc


def test_manifests_attached_to_tier1_tier2_and_parquet_json_snapshot_roundtrip(tmp_path, monkeypatch):
    """Verify BacktestResult, FXVolBacktestResult, FXVolPortfolioResult, and MatrixRunResult carry manifests."""
    idx = pd.bdate_range("2026-01-02", periods=80)
    rng = np.random.default_rng(11)
    closes = 100.0 * np.exp(np.cumsum(rng.normal(0.0005, 0.01, len(idx))))
    df = pd.DataFrame({"open_price": closes, "high_price": closes * 1.005, "low_price": closes * 0.995, "close_price": closes}, index=idx)
    bt_data = BacktestData()
    bt_data.load_from_dataframe(df, symbol="TEST_FX")

    res_vec = run_backtest(bt_data, "momentum", {"mom_period": 10}, mode="vectorized", verbose=False)
    res_evt = run_backtest(bt_data, "momentum", {"mom_period": 10}, mode="event", verbose=False)
    assert isinstance(res_vec.manifest, BacktestRunManifest)
    assert res_vec.manifest.engine_tier == "tier1_vectorized"
    assert isinstance(res_evt.manifest, BacktestRunManifest)
    assert res_evt.manifest.engine_tier == "tier2_event"
    assert res_vec.to_dict()["manifest"]["config_hash"] == res_vec.manifest.config_hash

    # Matrix Parquet+JSON snapshot round-trip
    from src.backtest.matrix import orchestrator as orch

    monkeypatch.setattr(orch, "_resolve_cache_path", lambda key, fallback=False: tmp_path / f"{key}.json")
    orch._SNAPSHOT_MEMORY_CACHE.clear()
    cfg = MatrixConfig(start_date=dt.date(2026, 1, 2), end_date=dt.date(2026, 3, 31), windows=("1W",))
    row = StrategyWindowRow(
        row_id="r1", asset_class="FX Spot", instrument="EURUSD", strategy="Long Spot+Carry",
        window="1W", direction="Long", moneyness="Spot", strike_mode="fixed", hedge_mode="Unhedged",
        entry_mode="unconditional", sampling_mode="non_overlapping", n_trades=5,
        native_total_pnl=1.2, native_mean_trade_pnl=0.24, native_unit="%", sharpe=1.1,
    )
    m_mat = build_run_manifest(engine_tier="tier2_matrix", config=cfg, snapshot_ids=["s1"])
    mat_res = MatrixRunResult(config=cfg, rows=[row], details={"r1": StrategyDetail(row_id="r1", dates=["2026-01-02"], daily_returns=[0.001])}, manifest=m_mat)
    saved_path = save_matrix_snapshot(mat_res, cache_key="phase3_test_snap")
    assert saved_path.is_file()
    assert saved_path.with_suffix(".rows.parquet").is_file()
    raw_json = json.loads(saved_path.read_text(encoding="utf-8"))
    assert raw_json["schema_version"] == "2.0.0"
    assert raw_json["config_hash"] == m_mat.config_hash
    assert raw_json["rows_parquet"].endswith(".rows.parquet")

    orch._SNAPSHOT_MEMORY_CACHE.clear()
    loaded = load_matrix_snapshot("phase3_test_snap")
    assert loaded is not None
    assert isinstance(loaded.manifest, BacktestRunManifest)
    assert loaded.manifest.config_hash == m_mat.config_hash
    assert len(loaded.rows) == 1

    # Unavailable FXVol single & portfolio runs still attach valid manifests
    fx_res = run_fx_vol_backtest(FXVolBacktestConfig(pair="EURUSD", notional_usd=-1.0))
    assert isinstance(fx_res.manifest, BacktestRunManifest)
    assert fx_res.manifest.engine_tier == "tier2_fx_vol"
    port_res = run_fx_vol_portfolio_backtest(FXVolPortfolioConfig(legs=[], notional_usd=1_000_000.0))
    assert isinstance(port_res.manifest, BacktestRunManifest)
    assert port_res.manifest.engine_tier == "tier2_fx_vol_portfolio"


def test_layer2_dnt_portfolio_and_rates_rv_convergence():
    """Verify DNT, PortfolioBacktester, and RatesRVBacktester converge cleanly onto Layer 1-3."""
    idx = pd.bdate_range("2026-01-02", periods=70)
    rng = np.random.default_rng(7)
    spot = 1.085 * np.exp(np.cumsum(rng.normal(0.0, 0.003, len(idx))))
    df = pd.DataFrame({"open": spot, "high": spot * 1.002, "low": spot * 0.998, "close": spot}, index=idx)
    iv_hist = pd.Series(np.full(len(idx), 0.075), index=idx)
    rr_hist = pd.Series(np.full(len(idx), -0.004), index=idx)
    bf_hist = pd.Series(np.full(len(idx), 0.0025), index=idx)
    rd_hist = pd.Series(np.full(len(idx), 0.042), index=idx)
    rf_hist = pd.Series(np.full(len(idx), 0.025), index=idx)

    dnt_l2 = price_dnt_layer2("EURUSD", 1.085, 1.065, 1.105, 0.075, 30, 0.042, 0.025, as_of_date=dt.date(2026, 3, 1), rr25=-0.004, bf25=0.0025)
    assert 0.0 < dnt_l2["survival_prob"] < 1.0
    assert dnt_l2["layer2_pv_pct"] is not None

    bt_dnt = DNTBarrierBacktester(
        symbol="EURUSD Curncy", tenor_days=30, corridors=[(-0.015, 0.015)], data=df,
        iv_history=iv_hist, rr25_history=rr_hist, bf25_history=bf_hist, rd_history=rd_hist, rf_history=rf_hist,
    )
    out = bt_dnt.run()
    assert out["vol_source"] == "canonical_iv_surface"
    assert isinstance(out["manifest"], BacktestRunManifest)
    assert out["manifest"].engine_tier == "tier2_dnt"
    assert out["layer2_valuation"]["layer2_pv_pct"] is not None

    # PortfolioBacktester & RatesRVBacktester Layer 2 valuation + Greek attribution
    env_t0 = _make_market_env(dt.date(2026, 3, 2), usd_rate_pct=4.25, spot=1.085)
    env_t1 = env_t0.bump(rates_bp={"USD": +10.0}, fx_pct={"EURUSD": +0.01}, dt_days=1)

    pb = PortfolioBacktester(dt.date(2026, 3, 2), dt.date(2026, 3, 3))
    pb.add_trade("IRS_5Y", "Swap", {"currency": "USD", "tenor": 5.0, "fixed_rate": 4.25, "notional": 10_000_000.0, "type": "payer"})
    pb.add_trade("FX_CALL", "Option", {"spot_ticker": "EURUSD Curncy", "strike": 1.09, "tenor_months": 3, "option_type": "call", "notional": 1_000_000.0})
    l2_out = pb.evaluate_via_layer2(dt.date(2026, 3, 3), env=env_t1, prev_env=env_t0)
    assert l2_out["data_status"] == "VALID"
    assert len(l2_out["valuations"]) == 2
    assert len(l2_out["attributions"]) == 2
    assert isinstance(l2_out["manifest"], BacktestRunManifest)

    rv = RatesRVBacktester(dt.date(2026, 3, 2), dt.date(2026, 3, 3), ccy="USD")
    rv.backtester.add_trade("RV_10Y", "Swap", {"currency": "USD", "tenor": 10.0, "fixed_rate": 4.50, "notional": 10_000_000.0, "type": "receiver"})
    rv_l2 = rv.evaluate_legs_via_layer2(dt.date(2026, 3, 3), env=env_t1, prev_env=env_t0)
    assert rv_l2["data_status"] == "VALID"
    assert len(rv_l2["valuations"]) == 1


def test_phase3_new_modules_satisfy_ast_function_length_budget():
    """Verify all functions in new Phase 3 modules stay <= 50 lines."""
    for rel in ("src/pricing/common/ql_context.py", "src/backtest/manifest.py"):
        tree = ast.parse((REPO_ROOT / rel).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                length = int(node.end_lineno) - int(node.lineno) + 1
                assert length <= 50, f"{rel}:{node.name} is {length} lines (> 50)"
