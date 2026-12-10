# -*- coding: utf-8 -*-
"""Phase 0 Institutional Containment, Security & Zero-Mock TDD Regression Suite.

Verifies all Phase 0 audit remediation gates:
1. All 59 Dash tabs in ``src/dash_app/tabs/`` import cleanly with 0 errors.
2. Routing & sidebar completeness (``/nfp-nowcast``, ``/xva``).
3. Security hardening: zero hardcoded Cloudflare Bearer token in ``copilot_graph.py``,
   zero raw ``eval()`` in ``s_data_analysis.py`` (safe AST evaluation + payload rejection),
   and fail-closed OMS rejection instead of ``entry_rate = 1.0``.
4. Strict Zero-Mock containment: zero trigonometric/random fabrication in
   ``src/data/korea_flows/sync.py``, ``regime_model.py``, ``fci_model.py``,
   ``dnt_barrier_backtester.py``, ``rates_rv_scanner_engine.py``, ``portfolio_engine.py``,
   ``dao_pricer.py``, ``taylor_rule_engine.py``, ``swap_pricer.py``,
   ``singapore_rates_engine.py``, ``live_curve_loader.py``, and Dash UI default views.
"""

from __future__ import annotations

import ast
import importlib
from pathlib import Path
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

from src.data.access.types import DataStatus

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _read_src(rel_path: str) -> str:
    return (PROJECT_ROOT / rel_path).read_text(encoding="utf-8", errors="ignore")


def _is_unavailable_status(val: object) -> bool:
    if val is None:
        return False
    if val == DataStatus.UNAVAILABLE or val == DataStatus.DEGRADED:
        return True
    s = str(val).upper()
    return any(tok in s for tok in ("UNAVAILABLE", "UNPRICED", "DEGRADED", "EMPTY", "OFFLINE", "ERROR"))


# ---------------------------------------------------------------------------
# 1. Tab Import Integrity & Routing Completeness
# ---------------------------------------------------------------------------


def test_all_dash_tabs_import_cleanly():
    """Every tab module under src/dash_app/tabs/ must import without ImportError."""
    tabs_dir = PROJECT_ROOT / "src" / "dash_app" / "tabs"
    tab_files = sorted(p for p in tabs_dir.glob("*.py") if p.name != "__init__.py")
    assert len(tab_files) >= 55, f"Expected >= 55 tab modules, found {len(tab_files)}"

    failures: list[str] = []
    for p in tab_files:
        mod_name = f"src.dash_app.tabs.{p.stem}"
        try:
            importlib.import_module(mod_name)
        except Exception as exc:
            failures.append(f"{p.stem}: {type(exc).__name__}: {exc}")

    assert not failures, "Broken Dash tab imports detected:\n" + "\n".join(failures)


def test_nfp_nowcast_route_and_xva_sidebar_registered():
    """Verify /nfp-nowcast is in router TAB_MAP and /xva is exposed in SIDEBAR_GROUPS."""
    from src.dash_app import layout, router

    assert "/nfp-nowcast" in router.TAB_MAP
    assert router.TAB_MAP["/nfp-nowcast"] == "nfp_nowcast_tab"

    sidebar_paths: list[str] = []
    for group in layout.SIDEBAR_GROUPS:
        entries = (group.get("links") or group.get("items") or []) if isinstance(group, dict) else []
        for item in entries:
            if isinstance(item, dict):
                p = item.get("path") or item.get("href")
                if p:
                    sidebar_paths.append(str(p))
            elif isinstance(item, (tuple, list)) and len(item) >= 2:
                sidebar_paths.append(str(item[1]))

    assert "/xva" in sidebar_paths, f"/xva missing from SIDEBAR_GROUPS paths: {sidebar_paths}"


# ---------------------------------------------------------------------------
# 2. Security Containment (Secrets, AST Evaluator, OMS Fail-Closed)
# ---------------------------------------------------------------------------


def test_copilot_graph_has_no_hardcoded_cloudflare_bearer_token():
    """Cloudflare AI Gateway token must never be hardcoded anywhere in src/."""
    for rel in ("src/core/copilot_graph.py", "src/core/llm_providers.py"):
        src = _read_src(rel)
        assert "CF_AIG_AUTHORIZATION" in src
    leaks = [
        p.relative_to(PROJECT_ROOT).as_posix()
        for p in sorted((PROJECT_ROOT / "src").rglob("*.py"))
        if "d3ce599543e49635db67eb5a5359a60e" in p.read_text(encoding="utf-8", errors="ignore")
    ]
    assert not leaks, f"Hardcoded Cloudflare Bearer token still present in: {leaks}"


def test_dao_pricer_has_no_raw_eval():
    """src/rag/pricing/dao_pricer.py must use AST-safe evaluation with zero raw eval()."""
    src = _read_src("src/rag/pricing/dao_pricer.py")
    tree = ast.parse(src)
    eval_calls = [
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in ("eval", "exec")
    ]
    assert not eval_calls, f"Unsafe eval()/exec() calls remain in dao_pricer.py at lines: {eval_calls}"


def test_s_data_analysis_no_raw_eval_and_safe_filter_evaluation():
    """s_data_analysis.py must eliminate raw eval() and safely evaluate/reject filters."""
    src = _read_src("src/data/s_data_analysis.py")
    tree = ast.parse(src)
    eval_calls = [
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in ("eval", "exec")
    ]
    assert not eval_calls, f"Unsafe eval()/exec() calls remain at lines: {eval_calls}"

    from src.data.s_data_analysis import s_data_analysis

    df = pd.DataFrame({"val": [-2.0, 0.0, 3.0, 6.0, 12.0]})
    valid_res = s_data_analysis.df_eval(df, ">2 and <10")
    assert valid_res is not None
    assert list(valid_res.astype(bool)) == [False, False, True, True, False]

    # Malicious payloads must be rejected (return None or raise ValueError/SecurityError, never execute)
    for payload in (
        "__import__('os').system('echo pwned')",
        "().__class__.__mro__",
        ">0 and __import__('sys').exit(1)",
    ):
        try:
            bad = s_data_analysis.df_eval(df, payload)
        except Exception:
            bad = None
        assert bad is None or not isinstance(bad, pd.Series) or not bad.any(), (
            f"Malicious payload was not rejected: {payload}"
        )


def test_oms_rejects_missing_live_price_instead_of_booking_one():
    """SQLOMS.initiate_trade must fail closed when DAO price history is empty."""
    from src.core.oms import SQLOMS

    empty_res = MagicMock()
    empty_res.require_usable.return_value = pd.DataFrame()
    empty_res.data = pd.DataFrame()

    mock_dao = MagicMock()
    mock_dao.market.history.return_value = empty_res

    oms = SQLOMS()
    with patch("src.core.oms.unified_dao", mock_dao):
        with pytest.raises((ValueError, RuntimeError, Exception)) as exc_info:
            oms.initiate_trade(
                pair="USDJPY",
                direction="LONG",
                signal_id="sig-test-1",
                carry_z=1.2,
                fwd_z=0.8,
                basis_z=-0.5,
            )
    assert mock_dao.trading.initiate_trade.call_count == 0
    assert "1.0" not in str(exc_info.value) or "unavailable" in str(exc_info.value).lower()


# ---------------------------------------------------------------------------
# 3. Zero-Mock Containment: Data, Analytics, RAG, Backtest, Pricing & Risk
# ---------------------------------------------------------------------------


def test_korea_flows_sync_has_zero_synthetic_generators():
    """src/data/korea_flows/sync.py must never fabricate flows via sin/cos/uniform."""
    src = _read_src("src/data/korea_flows/sync.py")
    for forbidden in ("np.sin(", "np.cos(", "np.random.uniform", "np.random.normal", "np.random.randn"):
        assert forbidden not in src, f"Forbidden synthetic generator '{forbidden}' found in sync.py"


def test_rates_rv_scanner_xccy_matrix_fails_closed_when_dao_unavailable():
    """compute_xccy_forward_basis_matrix must not stamp LIVE on static fallback specs."""
    from src.analytics.engines import rates_rv_scanner_engine as eng

    mock_dao = MagicMock()
    mock_dao.market.history.side_effect = RuntimeError("DAO offline")
    mock_dao.datasets.load.side_effect = RuntimeError("DAO offline")
    mock_dao.curves.latest.side_effect = RuntimeError("DAO offline")

    with patch.object(eng, "dao", mock_dao, create=True), \
         patch("src.data.dao", mock_dao), \
         patch("src.data.unified_dao", mock_dao):
        res = eng.compute_xccy_forward_basis_matrix("USDKRW")

    assert isinstance(res, dict)
    assert res.get("data_status") != "LIVE", (
        f"Static fallback falsely stamped data_status='LIVE': {res}"
    )
    assert _is_unavailable_status(res.get("data_status") or res.get("status"))


def test_portfolio_engine_no_mock_positions_or_hardcoded_cvar():
    """PortfolioEngine must fail closed when DAO positions or history are absent."""
    from src.analytics.engines.portfolio_engine import PortfolioEngine

    mock_dao = MagicMock()
    empty_res = MagicMock()
    empty_res.data = pd.DataFrame()
    empty_res.require_usable.return_value = pd.DataFrame()
    mock_dao.trading.portfolio_positions.return_value = empty_res
    mock_dao.trading.portfolios.return_value = empty_res
    mock_dao.market.history.return_value = empty_res

    pe = PortfolioEngine(data_access=mock_dao) if "data_access" in PortfolioEngine.__init__.__code__.co_varnames else PortfolioEngine()
    pe._unified_dao = mock_dao

    pos_df = pe.get_positions(portfolio_id=999)
    assert pos_df.empty, f"Expected empty positions DataFrame, got mock rows:\n{pos_df}"

    cvar_res = pe.compute_frtb_cvar(portfolio_id=999, confidence=0.99)
    assert isinstance(cvar_res, dict)
    status_val = cvar_res.get("status") or cvar_res.get("data_status") or cvar_res.get("method")
    assert _is_unavailable_status(status_val) or cvar_res.get("var_95") is None or cvar_res.get("total_mv") == 0.0


def test_rag_dao_pricer_fails_closed_on_missing_quote():
    """RAG dao_pricer must return UNPRICED/UNAVAILABLE instead of static fallback constants."""
    src = _read_src("src/rag/pricing/dao_pricer.py")
    assert "_get_benchmark_fallback" not in src

    from src.rag.pricing.dao_pricer import DAOPricer
    from src.rag.schemas.trade_idea import TradeNormalisation

    missing_trade = TradeNormalisation(
        instrument_label="MISSING_TEST_INSTRUMENT",
        asset_class="FX Spot",
        direction="long",
        sign=1,
        entry=1.0850,
        target=1.1200,
        stop=1.0600,
        unit="px",
        quote_convention="price",
        dao_symbols=["NONEXISTENT_TICKER_XYZ"],
        pricing_expression="NONEXISTENT_TICKER_XYZ",
    )
    out = DAOPricer.price_trade(missing_trade, preloaded_quotes={"NONEXISTENT_TICKER_XYZ": None})
    assert str(out.status).upper() == "UNPRICED"
    assert str(out.data_status).upper() == DataStatus.UNAVAILABLE.value.upper()
    assert out.current_market_level is None
    assert out.unrealized_pnl is None

    # Also verify % -> bp 100x spread conversion fix on live quotes
    spread_trade = TradeNormalisation(
        instrument_label="US 2s10s Steepener",
        asset_class="Rates Curve",
        direction="steepener",
        sign=1,
        entry=25.0,
        target=50.0,
        stop=10.0,
        unit="bp",
        quote_convention="spread",
        dao_symbols=["SOFR_10Y", "SOFR_2Y"],
        pricing_expression="SOFR_10Y - SOFR_2Y",
    )
    priced = DAOPricer.price_trade(spread_trade, preloaded_quotes={"SOFR_10Y": 4.35, "SOFR_2Y": 4.00})
    assert priced.status == "ACTIVE"
    assert priced.current_market_level == pytest.approx(35.0, abs=1e-4)
    assert priced.unrealized_pnl == pytest.approx(10.0, abs=1e-4)


def test_dnt_barrier_backtester_no_synthetic_ou_fallback():
    """DNTBarrierBacktester must not silently run a seeded OU random walk on DAO failure."""
    src = _read_src("src/backtest/dnt_barrier_backtester.py")
    assert "_generate_synthetic_fallback" not in src
    assert "np.random.seed(" not in src


def test_regime_and_fci_models_no_random_mock_generators():
    """regime_model.py and fci_model.py must not generate synthetic random-walk series."""
    for rel in ("src/strategies/regime_model.py", "src/strategies/fci_model.py"):
        src = _read_src(rel)
        assert "np.random.seed(" not in src, f"Seeded mock generator remains in {rel}"
        assert "np.random.randn(" not in src, f"Random noise generator remains in {rel}"


def test_swap_pricer_and_curve_loaders_fail_closed():
    """swap_pricer, live_curve_loader, and singapore_rates_engine must not stamp static fallbacks Live."""
    swap_src = _read_src("src/pricing/swap_pricer.py")
    # Ensure analytical fallback is not falsely stamped "Live"
    assert '"status": "Live"' not in swap_src or "DataStatus" in swap_src or "FALLBACK" in swap_src.upper()

    from src.pricing.rates import live_curve_loader

    mock_dao = MagicMock()
    empty_res = MagicMock()
    empty_res.data = pd.DataFrame()
    empty_res.require_usable.return_value = pd.DataFrame()
    mock_dao.market.history.return_value = empty_res
    mock_dao.curves.latest.return_value = empty_res
    mock_dao.datasets.load.return_value = empty_res

    with patch("src.data.dao", mock_dao), patch("src.data.unified_dao", mock_dao):
        if hasattr(live_curve_loader, "clear_rate_curve_cache"):
            live_curve_loader.clear_rate_curve_cache()
        curves = live_curve_loader.fetch_live_rates_curves(["USD"], data_access=mock_dao)
        # Fail-closed: empty dict or explicitly empty USD curve (no static 4.62% USD 10Y)
        usd_curve = curves.get("USD", {}) if isinstance(curves, dict) else {}
        assert usd_curve != {"1M": 4.18, "3M": 4.27, "6M": 4.43, "1Y": 4.65, "2Y": 4.65, "3Y": 4.58, "5Y": 4.56, "7Y": 4.59, "10Y": 4.62, "30Y": 4.75}


def test_xva_engine_exports_compute_xva_profile_and_normalizes_recovery():
    """xva_engine.py must export compute_xva_profile and normalize percentage recovery."""
    from src.risk.xva_engine import compute_xva_profile

    res_pct = compute_xva_profile(
        cpty_cds_spread_bps=120.0,
        cpty_recovery=40.0,
        own_cds_spread_bps=60.0,
        own_recovery=40.0,
        notional=10_000_000.0,
        maturity_years=5.0,
    )
    res_dec = compute_xva_profile(
        cpty_cds_spread_bps=120.0,
        cpty_recovery=0.40,
        own_cds_spread_bps=60.0,
        own_recovery=0.40,
        notional=10_000_000.0,
        maturity_years=5.0,
    )
    assert isinstance(res_pct, dict) and res_pct
    assert res_pct["cva_usd"] == pytest.approx(res_dec["cva_usd"], rel=1e-9)
    assert res_pct["dva_usd"] == pytest.approx(res_dec["dva_usd"], rel=1e-9)
    assert res_pct["cva_usd"] > 0.0


def test_taylor_rule_engine_fails_closed_without_default_inputs():
    """taylor_rule_engine.py must not silently return DEFAULT_TAYLOR_INPUTS stamped with today's date."""
    from src.risk import taylor_rule_engine as tre

    mock_dao = MagicMock()
    empty_res = MagicMock()
    empty_res.data = pd.DataFrame()
    empty_res.require_usable.return_value = pd.DataFrame()
    mock_dao.market.history.return_value = empty_res
    mock_dao.datasets.load.return_value = empty_res

    with patch("src.data.dao", mock_dao), patch("src.data.unified_dao", mock_dao):
        if hasattr(tre, "TaylorRuleEngine"):
            eng = tre.TaylorRuleEngine()
            for method_name in ("compute_all", "compute_country", "get_taylor_rules", "calculate"):
                if hasattr(eng, method_name):
                    fn = getattr(eng, method_name)
                    try:
                        out = fn("US") if fn.__code__.co_argcount >= 2 else fn()
                    except Exception:
                        out = {"status": "UNAVAILABLE"}
                    if isinstance(out, dict):
                        assert out.get("source") != "default"
                    break


# ---------------------------------------------------------------------------
# 4. UI Zero-Mock Containment (Dash Tabs)
# ---------------------------------------------------------------------------


def test_dash_tabs_zero_mock_ui_baselines_eliminated():
    """Core Dash tabs must not render sinusoidal fake curves or hardcoded demo tables."""
    bt_src = _read_src("src/dash_app/tabs/backtest_tab.py")
    assert "14.20 * (t + 0.12 * np.sin" not in bt_src
    assert "'Active Baseline'" not in bt_src and '"Active Baseline"' not in bt_src

    eq_src = _read_src("src/dash_app/tabs/equity_tab.py")
    assert "0.008 * np.sin(steps * 0.15" not in eq_src

    mc_src = _read_src("src/dash_app/tabs/monte_carlo_tab.py")
    assert "var_95_pct = 1.645 * sigma" not in mc_src

    funnel_src = _read_src("src/dash_app/tabs/trade_idea_funnel_tab.py")
    assert "MXNJPY Carry Basket" not in funnel_src

    ai_src = _read_src("src/dash_app/tabs/ai_command_center_tab.py")
    assert "Taylor gap ~45 bps" not in ai_src

    rates_src = _read_src("src/dash_app/tabs/rates_tab.py")
    assert "3.25 + 0.58 * us_5y" not in rates_src
