# -*- coding: utf-8 -*-
"""Risk, Portfolio, Backtest, Signals, and TradingAgents capabilities (12 DAO-first engines)."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Dict

import pandas as pd

from src.core.capabilities.registry import (
    CapabilityRegistry,
    CapabilitySpec,
    extract_close_series,
    format_df_markdown,
    format_kv_markdown,
    parse_csv_or_list,
)


def _risk_scenario_stress(args: Dict[str, Any]) -> str:
    from src.risk.scenario_engine import PREDEFINED_SCENARIOS, TradeIdea
    from src.risk.scenario_pricer import price_trade

    trade = TradeIdea(
        name=str(args["name"]),
        instrument=str(args["instrument"]).strip().upper(),
        asset_class=str(args.get("asset_class", "fx")).strip().lower(),
        direction=float(args.get("direction", 1.0)),
        notional=float(args.get("notional", 10_000_000.0)),
        sensitivity=float(args.get("sensitivity", 1.0)),
        sensitivity_unit=str(args.get("sensitivity_unit", "duration")),
    )
    res = price_trade(trade, PREDEFINED_SCENARIOS)
    lines = [
        f"**Scenario Stress Test — {trade.name}**",
        f"- **Expected P&L**: ${res.expected_pnl:,.2f}",
        f"- **P&L Std**: ${res.pnl_std:,.2f}",
        f"- **Scenario Sharpe**: {res.scenario_sharpe:.4f}",
        "- **By Scenario**:",
    ]
    for scen_name, pnl in res.pnl_by_scenario.items():
        lines.append(f"  - {scen_name}: ${pnl:,.2f}")
    return "\n".join(lines)


def _risk_xva_profile(args: Dict[str, Any]) -> str:
    from src.risk.xva_engine import compute_xva_profile

    res = compute_xva_profile(
        cpty_cds_spread_bps=float(args.get("cpty_cds_spread_bps", 120.0)),
        own_cds_spread_bps=float(args.get("own_cds_spread_bps", 60.0)),
        funding_spread_bps=float(args.get("funding_spread_bps", 80.0)),
        notional=float(args.get("notional", 10_000_000.0)),
        maturity_years=float(args.get("maturity_years", 10.0)),
        vol=float(args.get("vol", 0.1)),
        mtm=float(args.get("mtm", 0.0)),
        collateral=float(args.get("collateral", 0.0)),
    )
    return format_kv_markdown(
        "XVA Credit & Funding Profile",
        {
            "CVA (USD)": res.get("cva_usd"),
            "DVA (USD)": res.get("dva_usd"),
            "Net CVA (USD)": res.get("net_cva_usd"),
            "FVA (USD)": res.get("fva_usd"),
            "EPE (USD)": res.get("epe_usd"),
            "Peak PFE 95%": res.get("peak_pfe_95"),
            "Peak PFE 99%": res.get("peak_pfe_99"),
        },
    )


def _risk_monte_carlo(args: Dict[str, Any]) -> str:
    from src.data import unified_dao
    from src.risk.mc_portfolio_risk import run_portfolio_simulation

    tickers = [t.upper() for t in parse_csv_or_list(args["tickers"])]
    if not tickers:
        return "DataStatus.UNAVAILABLE: At least one ticker is required."
    days = int(args.get("days", 365))
    end_d = date.today()
    start_d = end_d - timedelta(days=max(60, days))
    res_hist = unified_dao.market.ensure_history(
        tickers, start_date=start_d, end_date=end_d, fields=("close_price",), allow_ingest=True
    )
    df = res_hist.require_usable() if hasattr(res_hist, "require_usable") else getattr(res_hist, "data", res_hist)
    price_data = {t: extract_close_series(df, t) for t in tickers}
    weights = args.get("weights")
    sim = run_portfolio_simulation(
        tickers=tickers,
        weights=weights,
        n_simulations=int(args.get("n_simulations", 5000)),
        time_horizon=int(args.get("time_horizon", 63)),
        method=str(args.get("method", "bootstrap")),
        price_data=price_data,
        notional=float(args.get("notional", 10_000_000.0)),
    )
    summary = {k: v for k, v in sim.items() if not isinstance(v, (list, dict)) and not hasattr(v, "shape")}
    if not summary:
        summary = {k: str(v)[:120] for k, v in list(sim.items())[:10]}
    return format_kv_markdown(f"Monte Carlo Portfolio Risk ({', '.join(tickers)})", summary)


def _portfolio_summary(args: Dict[str, Any]) -> str:
    from src.analytics.engines.portfolio_engine import PortfolioEngine
    from src.data import unified_dao

    eng = PortfolioEngine(unified_dao)
    portfolios = eng.get_portfolios()
    pid = args.get("portfolio_id")
    if pid is None:
        return format_df_markdown(portfolios, title="Portfolios")
    pid_int = int(pid)
    mtm = eng.mark_to_market(pid_int)
    cvar = eng.compute_frtb_cvar(
        pid_int,
        confidence=float(args.get("confidence", 0.99)),
        lookback_days=int(args.get("lookback_days", 252)),
    )
    parts = [format_df_markdown(mtm, title=f"Portfolio {pid_int} Mark-to-Market")]
    if isinstance(cvar, dict):
        parts.append(format_kv_markdown(f"Portfolio {pid_int} FRTB/CVaR", cvar))
    return "\n\n".join(parts)


def _portfolio_optimize(args: Dict[str, Any]) -> str:
    from src.analytics.engines.portfolio_engine import PortfolioEngine
    from src.data import unified_dao

    eng = PortfolioEngine(unified_dao)
    df = eng.generate_rebalance_trades(
        portfolio_id=int(args["portfolio_id"]),
        target_volatility=float(args.get("target_volatility", 0.10)),
        strategy=str(args.get("strategy", "ERC")),
        cov_estimator=str(args.get("cov_estimator", "ledoit_wolf")),
        use_rag_views=bool(args.get("use_rag_views", False)),
        alpha=float(args.get("alpha", 0.95)),
    )
    return format_df_markdown(df, title=f"Portfolio {args['portfolio_id']} Rebalance Trades ({args.get('strategy', 'ERC')})")


def _backtest_dnt_barrier(args: Dict[str, Any]) -> str:
    from src.backtest.dnt_barrier_backtester import DNTBarrierBacktester
    from src.data import unified_dao

    bt = DNTBarrierBacktester(
        symbol=str(args.get("symbol", "AUDNZD Curncy")),
        tenor_days=int(args.get("tenor_days", 30)),
        monitoring_mode=str(args.get("monitoring_mode", "intraday_hl")),
        data_access=unified_dao,
        unified_access=unified_dao,
    )
    res = bt.run()
    if isinstance(res, pd.DataFrame):
        return format_df_markdown(res, title=f"DNT Barrier Backtest ({args.get('symbol', 'AUDNZD Curncy')})")
    if isinstance(res, dict):
        summary = {k: v for k, v in res.items() if not hasattr(v, "empty")}
        return format_kv_markdown("DNT Barrier Backtest", summary)
    return f"DNT Barrier Backtest completed: {str(res)[:1200]}"


def _signals_demark(args: Dict[str, Any]) -> str:
    from src.analytics.engines.demark_engine import DeMarkEngine

    pairs = parse_csv_or_list(args.get("pairs")) or None
    df = DeMarkEngine.scan_multi_asset(pairs=pairs, timeframe=str(args.get("timeframe", "Daily")))
    return format_df_markdown(df, title="DeMark TD Sequential Scan")


def _signals_seasonality(args: Dict[str, Any]) -> str:
    from src.strategies.seasonality_scanner import SeasonalityScanner

    df = SeasonalityScanner().scan_ticker(
        ticker=str(args["ticker"]).strip().upper(),
        window_days=int(args.get("window_days", 30)),
        min_hit_rate=float(args.get("min_hit_rate", 0.65)),
        min_years=int(args.get("min_years", 3)),
    )
    return format_df_markdown(df, title=f"Seasonality Scan ({args['ticker']})")


def _signals_vecm_cointegration(args: Dict[str, Any]) -> str:
    from src.data import unified_dao
    from src.strategies.cross_fx_vecm import CrossFXCointegration

    leg1 = str(args.get("leg1", "USDKRW")).strip().upper()
    leg2 = str(args.get("leg2", "USDTWD")).strip().upper()
    days = int(args.get("days", 365))
    end_d = date.today()
    start_d = end_d - timedelta(days=max(90, days))
    res_hist = unified_dao.market.ensure_history(
        [leg1, leg2], start_date=start_d, end_date=end_d, fields=("close_price",), allow_ingest=True
    )
    df = res_hist.require_usable() if hasattr(res_hist, "require_usable") else getattr(res_hist, "data", res_hist)
    s1 = extract_close_series(df, leg1)
    s2 = extract_close_series(df, leg2)
    pair_df = pd.concat([s1, s2], axis=1).dropna()
    pair_df.columns = [leg1, leg2]
    res = CrossFXCointegration().analyze_pair(pair_df, leg1=leg1, leg2=leg2)
    summary = {k: v for k, v in res.items() if not hasattr(v, "empty") and not hasattr(v, "shape")}
    return format_kv_markdown(f"Cross-FX VECM Cointegration ({leg1} / {leg2})", summary)


def _signals_cta_positioning(args: Dict[str, Any]) -> str:
    from src.risk.cta_momentum_engine import get_cta_positioning

    df = get_cta_positioning(
        target_vol=float(args.get("target_vol", 0.15)),
        force_refresh=False,
    )
    return format_df_markdown(df, title="CTA Momentum Positioning")


def _signals_trade_expression(args: Dict[str, Any]) -> str:
    from src.analytics.engines.trade_expression_engine import TradeExpressionEngine

    df = TradeExpressionEngine().evaluate_expressions(
        view=str(args["view"]),
        asset=str(args["asset"]).strip().upper(),
        target_price=float(args["target_price"]),
        horizon_days=int(args["horizon_days"]),
        r_dom=args.get("r_dom"),
        r_for=args.get("r_for"),
    )
    return format_df_markdown(df, title=f"Trade Expressions ({args['asset']})")


def _agents_tagents_debate(args: Dict[str, Any]) -> str:
    from src.core.trading_agents_graph import run_trading_agents_debate
    from src.data import unified_dao

    res = run_trading_agents_debate(
        ticker=str(args["ticker"]).strip().upper(),
        as_of_date=args.get("as_of_date"),
        use_llm=bool(args.get("use_llm", False)),
        debate_rounds=int(args.get("debate_rounds", 1)),
        dao_client=unified_dao,
    )
    if not res:
        return "DataStatus.UNAVAILABLE: TradingAgents debate returned no result."
    summary = {k: (str(v)[:300] if isinstance(v, str) else v) for k, v in res.items() if not isinstance(v, (list, dict))}
    return format_kv_markdown(f"TradingAgents Debate ({args['ticker']})", summary)


def register_risk_portfolio_signals_capabilities(registry: CapabilityRegistry) -> None:
    """Register the 12 Risk, Portfolio, Backtest, Signals, and Agents capabilities."""
    specs = [
        CapabilitySpec(
            capability_id="risk.scenario_stress",
            domain="risk",
            title="Macro Scenario Stress Pricer",
            description="Stress-test a trade idea across the 5 predefined macro shock scenarios.",
            parameters={
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "instrument": {"type": "string"},
                    "asset_class": {"type": "string", "default": "fx"},
                    "direction": {"type": "number", "default": 1.0},
                    "notional": {"type": "number", "default": 10000000.0},
                    "sensitivity": {"type": "number", "default": 1.0},
                    "sensitivity_unit": {"type": "string", "default": "duration"},
                },
                "required": ["name", "instrument"],
            },
            handler=_risk_scenario_stress,
            tags=("risk", "scenario", "stress", "shock", "pnl"),
        ),
        CapabilitySpec(
            capability_id="risk.xva_profile",
            domain="risk",
            title="XVA Credit & Funding Profile",
            description="Compute CVA, DVA, net CVA, FVA, EPE, and PFE 95%/99% profile.",
            parameters={
                "type": "object",
                "properties": {
                    "cpty_cds_spread_bps": {"type": "number", "default": 120.0},
                    "own_cds_spread_bps": {"type": "number", "default": 60.0},
                    "funding_spread_bps": {"type": "number", "default": 80.0},
                    "notional": {"type": "number", "default": 10000000.0},
                    "maturity_years": {"type": "number", "default": 10.0},
                    "vol": {"type": "number", "default": 0.1},
                    "mtm": {"type": "number", "default": 0.0},
                    "collateral": {"type": "number", "default": 0.0},
                },
            },
            handler=_risk_xva_profile,
            tags=("risk", "xva", "cva", "dva", "fva", "pfe"),
        ),
        CapabilitySpec(
            capability_id="risk.monte_carlo",
            domain="risk",
            title="Monte Carlo Portfolio Risk Simulation",
            description="Run bootstrap/parametric Monte Carlo portfolio VaR/CVaR simulation from DAO history.",
            parameters={
                "type": "object",
                "properties": {
                    "tickers": {"type": "array", "description": "List of asset tickers"},
                    "weights": {"type": "array"},
                    "n_simulations": {"type": "integer", "default": 5000},
                    "time_horizon": {"type": "integer", "default": 63},
                    "days": {"type": "integer", "default": 365},
                    "method": {"type": "string", "default": "bootstrap"},
                    "notional": {"type": "number", "default": 10000000.0},
                },
                "required": ["tickers"],
            },
            handler=_risk_monte_carlo,
            tags=("risk", "monte carlo", "var", "cvar", "simulation"),
        ),
        CapabilitySpec(
            capability_id="portfolio.summary",
            domain="portfolio",
            title="Portfolio Mark-to-Market & FRTB CVaR",
            description="List portfolios or compute mark-to-market and FRTB/CVaR risk for a portfolio ID.",
            parameters={
                "type": "object",
                "properties": {
                    "portfolio_id": {"type": "integer"},
                    "confidence": {"type": "number", "default": 0.99},
                    "lookback_days": {"type": "integer", "default": 252},
                },
            },
            handler=_portfolio_summary,
            tags=("portfolio", "mtm", "positions", "frtb", "cvar"),
        ),
        CapabilitySpec(
            capability_id="portfolio.optimize",
            domain="portfolio",
            title="Portfolio Optimizer & Rebalance Trades",
            description="Generate optimal rebalance trades via PortfolioEngine (ERC/BL/HRP/MVO).",
            parameters={
                "type": "object",
                "properties": {
                    "portfolio_id": {"type": "integer"},
                    "target_volatility": {"type": "number", "default": 0.10},
                    "strategy": {"type": "string", "default": "ERC"},
                    "cov_estimator": {"type": "string", "default": "ledoit_wolf"},
                    "use_rag_views": {"type": "boolean", "default": False},
                    "alpha": {"type": "number", "default": 0.95},
                },
                "required": ["portfolio_id"],
            },
            handler=_portfolio_optimize,
            tags=("portfolio", "optimize", "rebalance", "erc", "hrp", "black-litterman"),
        ),
        CapabilitySpec(
            capability_id="backtest.dnt_barrier",
            domain="backtest",
            title="DNT Barrier Option Backtester",
            description="Run historical Double No-Touch barrier option corridor backtest via UnifiedDAO.",
            parameters={
                "type": "object",
                "properties": {
                    "symbol": {"type": "string", "default": "AUDNZD Curncy"},
                    "tenor_days": {"type": "integer", "default": 30},
                    "monitoring_mode": {"type": "string", "default": "intraday_hl"},
                },
            },
            handler=_backtest_dnt_barrier,
            tags=("backtest", "dnt", "barrier", "corridor", "option"),
        ),
        CapabilitySpec(
            capability_id="signals.demark",
            domain="signals",
            title="DeMark TD Sequential Multi-Asset Scanner",
            description="Scan assets for DeMark TD Setup/Countdown exhaustion signals.",
            parameters={
                "type": "object",
                "properties": {
                    "pairs": {"type": "string", "description": "Optional comma-separated pairs"},
                    "timeframe": {"type": "string", "default": "Daily"},
                },
            },
            handler=_signals_demark,
            tags=("signals", "demark", "td", "exhaustion", "technical"),
        ),
        CapabilitySpec(
            capability_id="signals.seasonality",
            domain="signals",
            title="Calendar Seasonality Scanner",
            description="Scan historical calendar seasonality windows and hit rates for a ticker.",
            parameters={
                "type": "object",
                "properties": {
                    "ticker": {"type": "string"},
                    "window_days": {"type": "integer", "default": 30},
                    "min_hit_rate": {"type": "number", "default": 0.65},
                    "min_years": {"type": "integer", "default": 3},
                },
                "required": ["ticker"],
            },
            handler=_signals_seasonality,
            tags=("signals", "seasonality", "calendar", "hit rate"),
        ),
        CapabilitySpec(
            capability_id="signals.vecm_cointegration",
            domain="signals",
            title="Cross-FX VECM Cointegration Analyzer",
            description="Analyze pair cointegration, hedge ratio, and spread z-score from DAO history.",
            parameters={
                "type": "object",
                "properties": {
                    "leg1": {"type": "string", "default": "USDKRW"},
                    "leg2": {"type": "string", "default": "USDTWD"},
                    "days": {"type": "integer", "default": 365},
                },
            },
            handler=_signals_vecm_cointegration,
            tags=("signals", "vecm", "cointegration", "pair", "spread", "fx"),
        ),
        CapabilitySpec(
            capability_id="signals.cta_positioning",
            domain="signals",
            title="CTA Momentum Positioning",
            description="Compute trend-following CTA positioning estimates scaled to target volatility.",
            parameters={
                "type": "object",
                "properties": {"target_vol": {"type": "number", "default": 0.15}},
            },
            handler=_signals_cta_positioning,
            tags=("signals", "cta", "momentum", "positioning", "flows"),
        ),
        CapabilitySpec(
            capability_id="signals.trade_expression",
            domain="signals",
            title="Optimal Trade Expression Evaluator",
            description="Compare spot, forward, and option structures to express a directional target view.",
            parameters={
                "type": "object",
                "properties": {
                    "view": {"type": "string", "description": "'bullish' or 'bearish'"},
                    "asset": {"type": "string"},
                    "target_price": {"type": "number"},
                    "horizon_days": {"type": "integer"},
                    "r_dom": {"type": "number"},
                    "r_for": {"type": "number"},
                },
                "required": ["view", "asset", "target_price", "horizon_days"],
            },
            handler=_signals_trade_expression,
            tags=("signals", "trade", "expression", "structuring", "options"),
        ),
        CapabilitySpec(
            capability_id="agents.tagents_debate",
            domain="agents",
            title="TradingAgents Multi-Agent Debate",
            description="Run structured multi-agent bull/bear/risk debate on a ticker via UnifiedDAO (deterministic by default).",
            parameters={
                "type": "object",
                "properties": {
                    "ticker": {"type": "string"},
                    "as_of_date": {"type": "string"},
                    "use_llm": {"type": "boolean", "default": False},
                    "debate_rounds": {"type": "integer", "default": 1},
                },
                "required": ["ticker"],
            },
            handler=_agents_tagents_debate,
            tags=("agents", "debate", "tradingagents", "bull", "bear", "thesis"),
        ),
    ]
    for spec in specs:
        registry.register(spec)
