# -*- coding: utf-8 -*-
"""
Stitch Institutional Page Header & Documentation Banner
Renders the terminal master desk ribbon, breadcrumbs, live pricer telemetry,
subtitles, data-source metadata pills, and collapsible methodology guide.
"""

from __future__ import annotations
import os
import json
import logging
import re
from dash import html, dcc, callback, Input, Output, State, MATCH
import dash_bootstrap_components as dbc
from dash_iconify import DashIconify

logger = logging.getLogger(__name__)

PAGE_META_FILE = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))),
    'config',
    'page_metadata.json'
)

# Canonical Default Page Registry for institutional terminal pages
DEFAULT_PAGE_REGISTRY = {
    '/fxvol': {
        'title': 'FX Volatility Suite',
        'group_label': 'MARKETS',
        'breadcrumb_sub': 'FX Volatility',
        'description': 'Implied & Historical Vol, Forward Curve Structure, Vol-Carry, and Correlation Analysis.',
        'pills': [('DATA', 'UNIFIED DAO / FXVOL'), ('SURFACE', 'SABR-NORMAL'), ('CUT', 'NY CLOSE')],
        'information_sources': [
            'Unified DAO: market.intraday.recent',
            'Institutional FX Options Surfaces (Bloomberg / ICAP)',
            'CFTC Commitments of Traders Macro Positions'
        ],
        'calculation_method': [
            'SABR-Normal volatility smile interpolation and sticky strike surfaces',
            'Real-time forward delta smile surfaces & smile curvature',
            'Vol-Carry risk-adjusted roll-down and term structure slope'
        ],
        'how_to_steps': [
            'Select FX universes and target currency pairs from Global FX Controls',
            'Filter macroeconomic event markers (FOMC, NFP, CPI, PBOC)',
            'Evaluate volatility term structure, smile cones, and relative value trade screens'
        ]
    },
    '/rates': {
        'title': 'Rates Analytics & Term Structure Suite',
        'group_label': 'MARKETS',
        'breadcrumb_sub': 'Rates Analytics',
        'description': 'Multi-currency curve construction, Vanilla IRS pricing, swaptions normal volatility & butterfly relative value.',
        'pills': [('CALC', 'DUAL-OIS PROJ'), ('MODEL', 'SABR-NORMAL'), ('VALUATION', 'NYC CLOSE')],
        'information_sources': [
            'Institutional OIS & SOFR Discount Feeds',
            'Unified DAO Yield Curve Engine',
            'BBA / ICAP Broker Swaption Cubes'
        ],
        'calculation_method': [
            'Dual-curve bootstrapping (SOFR / FedFunds / ESTR / TONAR)',
            'QuantLib Piecewise Cubic Hermite & Monotonic Spline smoothing',
            'Taylor Rule monetary policy reaction models & butterfly curvature regression'
        ],
        'how_to_steps': [
            'Select curve currency, valuation date, and tenor horizon',
            'Inspect live zero-rate discount curves and DV01 risk ladders',
            'Analyze swaption normal vol smile cubes and box / butterfly relative value'
        ]
    },
    '/equity': {
        'title': 'Equities Monitor & Global Analytics',
        'group_label': 'MARKETS',
        'breadcrumb_sub': 'Equities Monitor',
        'description': 'Comprehensive equity market analytics spanning fundamentals, vol surfaces, and database price history.',
        'pills': [('DATA', 'UNIFIED DAO / EQUITIES'), ('SOURCE', 'CHINA EDB / AKSHARE'), ('STATUS', 'REAL-TIME')],
        'information_sources': [
            'Unified DAO Equities & Index Store',
            'China EDB Macro Database',
            'AKShare & Global Market Streaming Feeds'
        ],
        'calculation_method': [
            'CAPM & Fama-French multi-factor return decomposition',
            'Black-Scholes & Local Volatility implied surfaces',
            'Qlib Quantitative Alpha Signal Pipeline & ETF flow liquidity metrics'
        ],
        'how_to_steps': [
            'Select benchmark index or single stock ticker',
            'Evaluate multi-factor return attribution and index contribution',
            'Review options implied volatility surface and liquidity positioning'
        ]
    },
    '/korea-flows': {
        'title': 'Korea Market Flows & BoP Monitor',
        'group_label': 'MARKETS',
        'breadcrumb_sub': 'Korea Market Flows',
        'description': 'Macro FX Supply-Demand Dissection: Exporter USD Dominance, NPS Counter-Flows, Household SEIBRO Outbound, and KOSPI Forward Hedge Tail Risk.',
        'pills': [('DATA', 'BOK BoP / SEIBRO'), ('CURRENCY', 'KRW / USD'), ('FREQUENCY', 'DAILY / MONTHLY')],
        'information_sources': [
            'Bank of Korea (BOK) Balance of Payments — Current Account Series',
            'SEIBRO Overseas Securities Settlement Repository',
            'KOFIA Margin & Customer Deposit Store'
        ],
        'calculation_method': [
            'Net FX Flow Imbalance decomposition (Exporter supply vs. Outbound demand)',
            'NPS Foreign Asset target tracking & FX swap proxy',
            'KOSPI retail credit leverage beta and margin exhaustion thresholds'
        ],
        'how_to_steps': [
            'Select historical date range and analytical granularity',
            'Inspect Current Account semiconductor export conversion flows',
            'Evaluate outbound US equity purchases and institutional hedging pressure'
        ]
    },
    '/commodity': {
        'title': 'Commodity Monitor & Term Structures',
        'group_label': 'MARKETS',
        'breadcrumb_sub': 'Commodity Monitor',
        'description': 'Futures curves, spreads, fundamentals & precious metals models across energy, metals, and agriculture.',
        'pills': [('DATA', 'CME / ICE / LME'), ('MODEL', 'CARRY & ROLL'), ('STATUS', 'REAL-TIME')],
        'information_sources': [
            'CME / ICE / LME Exchange Settlement Feeds',
            'CFTC Disaggregated Commitments of Traders (COT)',
            'US EIA Energy Inventory Reports & Bullion Lease Rates'
        ],
        'calculation_method': [
            'Contango / Backwardation roll yield curve modeling',
            'Seasonal calendar spread historical distributions and Z-scores',
            'Precious metals physical lease rate & cointegration dynamics'
        ],
        'how_to_steps': [
            'Select commodity sector (Energy, Metals, Ags)',
            'Inspect futures forward curve slope and calendar spread basis',
            'Analyze speculative positioning percentiles and inventory shocks'
        ]
    },
    '/cross-asset': {
        'title': 'Cross-Asset Correlation & Analytics',
        'group_label': 'EVIDENCE',
        'breadcrumb_sub': 'Cross-Asset Correlation',
        'description': 'Risk Regimes, CIP Basis Monitor, FX Correlation & Funding Stress Proxies across global assets.',
        'pills': [('REGIME', 'MULTI-ASSET'), ('ENGINE', 'PCA & CORRELATION'), ('WINDOW', '90D / 252D')],
        'information_sources': [
            'Unified DAO Cross-Asset Daily Returns Store',
            'BIS Cross-Currency Basis Repository',
            'Global Central Bank Liquidity Indicators'
        ],
        'calculation_method': [
            'Rolling exponential covariance & correlation matrices',
            'Principal Component Analysis (PCA) risk regime detection',
            'Covered Interest Parity (CIP) deviation basis pricing'
        ],
        'how_to_steps': [
            'Configure target asset universes and lookback window',
            'Run cross-asset correlation cluster analysis',
            'Inspect systemic stress proxies and cross-currency funding basis'
        ]
    },
    '/curve-hub': {
        'title': 'Yield Curve Construction & Hub',
        'group_label': 'DATA HUB',
        'breadcrumb_sub': 'Yield Curves',
        'description': 'Real-time zero-coupon discount curves, forward rate structures, and cross-currency basis spreads.',
        'pills': [('ENGINE', 'QUANTLIB DUAL-CURVE'), ('TENORS', 'O/N TO 30Y'), ('FEED', 'CANONICAL')],
        'information_sources': [
            'Government Bond Yield Benchmarks',
            'Interbank OIS & Libor/SOFR Swap Rates',
            'Central Bank Target Rate Announcements'
        ],
        'calculation_method': [
            'QuantLib Monotonic Cubic Spline Curve Fitting',
            'Nelson-Siegel-Svensson parametric yield modeling',
            'Instantaneous forward rate derivation & discount factors'
        ],
        'how_to_steps': [
            'Select currency jurisdiction (USD, EUR, GBP, JPY, CNY)',
            'Configure deposit, futures, and swap instruments',
            'Generate and export zero-coupon discount curves'
        ]
    },
    '/curve-monitor': {
        'title': 'Curve Cache & Health Monitor',
        'group_label': 'DATA HUB',
        'breadcrumb_sub': 'Curve Cache Monitor',
        'description': 'Live tracking of curve construction caches, data freshness, and spline convergence telemetry.',
        'pills': [('CACHE', 'IN-MEMORY / DISK'), ('STATUS', 'SYNCHRONIZED'), ('REFRESH', '30S')],
        'information_sources': [
            'Internal Curve Cache Engine',
            'Unified DAO Ingestion Workers'
        ],
        'calculation_method': [
            'Cache hit/miss latency metrics',
            'Spline knot continuity and convergence validation'
        ],
        'how_to_steps': [
            'Review live curve cache timestamps and health indicators',
            'Trigger manual cache flush or forced recalculation if needed'
        ]
    },
    '/variable-workshop': {
        'title': 'Variable & Universe Workshop',
        'group_label': 'DATA HUB',
        'breadcrumb_sub': 'Variable Workshop',
        'description': 'Interactive workspace for defining dynamic market universes, custom synthetic assets, and data transformations.',
        'pills': [('WORKSPACE', 'ACTIVE'), ('SYNTHETICS', 'LIVE'), ('ENGINE', 'PANDAS / POLARS')],
        'information_sources': [
            'Universe Registry Configuration',
            'Unified DAO Variable Mappings'
        ],
        'calculation_method': [
            'Formula parsing and vector algebraic transformations',
            'Time-series synchronization & forward filling'
        ],
        'how_to_steps': [
            'Define target universe tickers and constituent weights',
            'Compose synthetic expression formulas and validate outputs'
        ]
    },
    '/data-ingestion': {
        'title': 'Data Ingestion Pipeline Monitor',
        'group_label': 'DATA HUB',
        'breadcrumb_sub': 'Data Ingestion',
        'description': 'End-to-end telemetry, job logs, and status for institutional market data harvesters.',
        'pills': [('PIPELINE', 'AUTOMATED'), ('QUEUE', 'CLEARED'), ('HEALTH', '100%')],
        'information_sources': [
            'Harvester Daemon Status Logs',
            'ETL Task Scheduler'
        ],
        'calculation_method': [
            'Throughput rate metrics & ingestion health checks',
            'Data integrity and checksum validation'
        ],
        'how_to_steps': [
            'Inspect harvester execution schedules and latest completion status',
            'Trigger targeted backfill jobs for missing market data intervals'
        ]
    },
    '/database': {
        'title': 'Database Viewer & Health Monitor',
        'group_label': 'DATA HUB',
        'breadcrumb_sub': 'Database Viewer',
        'description': 'Direct inspection of SQLite/DuckDB/Parquet tables, schema verification, and query benchmarking.',
        'pills': [('STORE', 'DUCKDB / PARQUET'), ('SCHEMA', 'CANONICAL v4'), ('STATUS', 'MOUNTED')],
        'information_sources': [
            'Unified DAO Datasets Engine',
            'Filesystem Parquet Partitions'
        ],
        'calculation_method': [
            'SQL query execution profiling',
            'Table row count and memory usage inspection'
        ],
        'how_to_steps': [
            'Select database table or partitioned dataset',
            'Execute interactive SQL filter queries and inspect schema'
        ]
    },
    '/singapore-rates': {
        'title': 'Singapore Rates & SORA Term Structure',
        'group_label': 'MARKETS',
        'breadcrumb_sub': 'Singapore Rates & SORA',
        'description': 'MAS monetary policy stance, SORA compounded indices, MAS bills auction results, and SGS yield curve.',
        'pills': [('BENCHMARK', 'SORA / MAS BILLS'), ('JURISDICTION', 'SGD / MAS'), ('FREQUENCY', 'DAILY')],
        'information_sources': [
            'Monetary Authority of Singapore (MAS) API',
            'Singapore Government Securities (SGS) Auction Feeds'
        ],
        'calculation_method': [
            'Compounded SORA calculation engine',
            'SGS sovereign curve fitting & MAS Net FX Forward intervention models'
        ],
        'how_to_steps': [
            'Select SGS curve or SORA compounding tenor',
            'Review historical auction bid-to-cover ratios and policy band positioning'
        ]
    },
    '/interbank-liquidity': {
        'title': 'Interbank Liquidity & Money Markets',
        'group_label': 'MARKETS',
        'breadcrumb_sub': 'Interbank Liquidity',
        'description': 'Central bank liquidity balances, interbank repo markets, and commercial bank surplus reserves.',
        'pills': [('LIQUIDITY', 'SURPLUS'), ('REPO', 'DAILY FIX'), ('MONITOR', 'ACTIVE')],
        'information_sources': [
            'MAS & RBI Daily Banking System Liquidity Publications',
            'Clearing Corporation Repurchase Rate Feeds'
        ],
        'calculation_method': [
            'Liquidity absorption/injection net delta calculation',
            'Term liquidity spread regression models'
        ],
        'how_to_steps': [
            'Examine daily system liquidity injections vs absorptions',
            'Inspect interbank borrowing rate corridors and credit growth'
        ]
    },
    '/cfets': {
        'title': 'CFETS Renminbi Index & Basket Model',
        'group_label': 'MARKETS',
        'breadcrumb_sub': 'CFETS Model',
        'description': 'Real-time tracking of CFETS, BIS, and SDR RMB currency basket indices and currency contribution drivers.',
        'pills': [('BASKET', 'CFETS RMB'), ('BASE', '2014-12-31 = 100'), ('FREQUENCY', 'INTRADAY')],
        'information_sources': [
            'China Foreign Exchange Trade System (CFETS)',
            'PBOC Central Parity Announcements'
        ],
        'calculation_method': [
            'Trade-weighted 24-currency basket index calculation',
            'Intraday basket price attribution and cross-rate impact decomposition'
        ],
        'how_to_steps': [
            'Inspect current CFETS index valuation versus official weekly fixings',
            'Review USD/CNY contribution compared to EUR/CNY and JPY/CNY'
        ]
    },
    '/bfix': {
        'title': 'BFIX Prediction & PBOC Fixing Predictor',
        'group_label': 'MARKETS',
        'breadcrumb_sub': 'BFIX Prediction',
        'description': '3-component quantitative PBOC USD/CNY central parity fixing model and Counter-Cyclical Factor (CCF) estimator.',
        'pills': [('MODEL', '3-COMPONENT'), ('ESTIMATOR', 'CCF FILTER'), ('CURRENCY', 'USD/CNY')],
        'information_sources': [
            'Bloomberg BFIX Fixing Timestamps',
            'CFETS Official Overnight Rates',
            'Major FX Spot Feeds'
        ],
        'calculation_method': [
            'Closing Price + Overnight Basket Currency Moves + CCF Filter',
            'Rolling ridge regression for counter-cyclical factor calibration'
        ],
        'how_to_steps': [
            'Input overnight EUR/USD and USD/JPY market adjustments',
            'Run PBOC fixing prediction model before 09:15 Beijing time',
            'Inspect estimated CCF intervention bias'
        ]
    },
    '/macro-monitor': {
        'title': 'Macro Monitor Board & Economic Indicators',
        'group_label': 'MACRO',
        'breadcrumb_sub': 'Macro Monitor Board',
        'description': 'Global economic activity, labor market indicators, inflation nowcasts, and cross-country macro scoreboards.',
        'pills': [('COVERAGE', 'G10 + EM'), ('SERIES', '2,400+'), ('CADENCE', 'REAL-TIME')],
        'information_sources': [
            'Federal Reserve FRED API',
            'OECD Main Economic Indicators',
            'National Statistical Bureaus'
        ],
        'calculation_method': [
            'Z-score standardization of macro time series',
            'Dynamic factor models for GDP nowcasting'
        ],
        'how_to_steps': [
            'Select target geographical economies',
            'Filter leading vs lagging economic indicators',
            'Inspect macro regime clusters and trend directions'
        ]
    },
    '/macro-surprise': {
        'title': 'Macro Economic Surprise Index',
        'group_label': 'MACRO',
        'breadcrumb_sub': 'Macro Surprise',
        'description': 'Quantifying economic release deviations against consensus median estimates across major economies.',
        'pills': [('INDEX', 'CESI EQUIVALENT'), ('WEIGHTING', 'TIME-DECAY'), ('WINDOW', '3M ROLLING')],
        'information_sources': [
            'Institutional Consensus Survey Feeds',
            'Official Government Statistical Releases'
        ],
        'calculation_method': [
            'Normalized surprise delta = (Actual - Consensus) / Historical StDev',
            'Exponential time-decay weighted surprise aggregation'
        ],
        'how_to_steps': [
            'Select country and indicator category (Inflation, Growth, Labor)',
            'Compare headline release against survey expectations',
            'Evaluate asset price beta following surprise releases'
        ]
    },
    '/cb-policy': {
        'title': 'Central Bank Policy & Rate Decision Tracker',
        'group_label': 'MACRO',
        'breadcrumb_sub': 'CB Policy Tracker',
        'description': 'FOMC, ECB, BOJ, PBOC, and BOE meeting calendars, market-implied rate hike/cut probabilities, and Taylor rules.',
        'pills': [('MEETINGS', 'NEXT 12M'), ('PROBABILITIES', 'FED FUNDS / OIS'), ('RULE', 'TAYLOR 1993/1999')],
        'information_sources': [
            'CME FedWatch Futures Pricing',
            'OIS Forward Swap Rates',
            'Central Bank Policy Statements'
        ],
        'calculation_method': [
            'Fed Funds futures contract implied hike/cut probability extraction',
            'Taylor Rule benchmark rate prescription comparison'
        ],
        'how_to_steps': [
            'Select central bank institution',
            'Review implied policy rate path across future FOMC/ECB meetings',
            'Compare market pricing against policy rule models'
        ]
    },
    '/macro-scoring': {
        'title': '9-Angle Macro Scoring Framework',
        'group_label': 'MACRO',
        'breadcrumb_sub': '9-Angle Macro Scoring',
        'description': 'Multi-dimensional quantitative scoring matrix assessing growth, inflation, liquidity, fiscal, and external vulnerability.',
        'pills': [('FRAMEWORK', '9-VECTOR'), ('SCALE', '-5.0 TO +5.0'), ('AGGREGATION', 'WEIGHTED')],
        'information_sources': [
            'Global Macro Database',
            'Sovereign Debt Metrics',
            'Current Account & FX Reserve Data'
        ],
        'calculation_method': [
            'Multi-metric normalized score synthesis',
            'Principal risk-on / risk-off composite score derivation'
        ],
        'how_to_steps': [
            'Review aggregate macroeconomic score breakdown across 9 vectors',
            'Drill into country-specific vulnerability indicators'
        ]
    },
    '/event-study': {
        'title': 'Event Study Analyzer & Multi-Asset P&L',
        'group_label': 'EVIDENCE',
        'breadcrumb_sub': 'Event Study Analyzer',
        'description': 'Empirical trade P&L vectors and cumulative asset returns surrounding scheduled economic and geopolitical events.',
        'pills': [('EVENTS', 'NFP, CPI, FOMC'), ('HORIZON', 'T-5 TO T+20'), ('METHOD', 'PARAMETRIC')],
        'information_sources': [
            'High-Frequency Tick Data Store',
            'Economic Calendar Historical Database'
        ],
        'calculation_method': [
            'Cumulative Abnormal Return (CAR) calculation',
            'Cross-event median trajectory and quantile bands'
        ],
        'how_to_steps': [
            'Select event catalyst and asset ticker',
            'Inspect median CAR path, win rates, and drawdowns'
        ]
    },
    '/bond-issuance': {
        'title': 'Bond Issuance & Sovereign Pricing',
        'group_label': 'EVIDENCE',
        'breadcrumb_sub': 'Bond Issuance Monitor',
        'description': 'Global government and corporate bond primary issuance schedules, book-building demand, and secondary pricing.',
        'pills': [('DATA', 'PRIMARY DEBT'), ('ISSUERS', 'SOVEREIGN + SSA'), ('STATUS', 'ACTIVE')],
        'information_sources': [
            'Treasury Auction Results',
            'Debt Management Office Bulletins'
        ],
        'calculation_method': [
            'Auction tail calculation (Stop-out yield - When-issued yield)',
            'Bid-to-Cover ratio trend normalization'
        ],
        'how_to_steps': [
            'Load sovereign auction schedule and historical issuance volumes',
            'Inspect concession size, dealer participation, and secondary absorption'
        ]
    },
    '/seasonality': {
        'title': 'Seasonality Scanner & Calendar Anomalies',
        'group_label': 'EVIDENCE',
        'breadcrumb_sub': 'Seasonality Scanner',
        'description': 'Historical recurring monthly, day-of-week, and turn-of-month return distributions across FX, equities, and rates.',
        'pills': [('ANOMALIES', 'CALENDAR CYCLES'), ('LOOKBACK', '10Y / 20Y'), ('TEST', 'BOOTSTRAP')],
        'information_sources': [
            'Historical Multi-Asset Daily Returns Database'
        ],
        'calculation_method': [
            'Day-of-year return averaging and statistical significance t-tests',
            'Detrended calendar window bootstrapping'
        ],
        'how_to_steps': [
            'Select asset class and lookback period',
            'Inspect monthly seasonality heatmaps and win rate distributions'
        ]
    },
    '/vision-quant': {
        'title': 'Vision Quant Analyst & Chart Pattern Scorer',
        'group_label': 'EVIDENCE',
        'breadcrumb_sub': 'Vision Quant Scorer',
        'description': 'Computer vision neural network scanning technical chart formations, support/resistance breakouts, and factor betas.',
        'pills': [('MODEL', 'CNN / ViT PATTERNS'), ('CONFIDENCE', 'CALIBRATED'), ('HORIZON', 'SWING')],
        'information_sources': [
            'Technical Price Action Image Canvas',
            'Multi-Timeframe Candlestick Engine'
        ],
        'calculation_method': [
            'Convolutional visual feature extraction',
            'Pattern recognition confidence scoring'
        ],
        'how_to_steps': [
            'Input asset ticker or upload chart image',
            'Run vision quant model to detect chart formations and risk levels'
        ]
    },
    '/trade-scanner': {
        'title': 'Trade Ideas & Signal Scanner',
        'group_label': 'IDEAS & DESIGN',
        'breadcrumb_sub': 'Trade Scanner',
        'description': 'Multi-factor systematic screener scanning across rates, FX, credit, and equity volatility anomalies.',
        'pills': [('SCANNER', 'MULTI-FACTOR'), ('SIGNALS', 'Z-SCORE > 2.0'), ('CADENCE', 'HOURLY')],
        'information_sources': [
            'Cross-Asset Real-Time Streaming Feeds',
            'Quant Factor Database'
        ],
        'calculation_method': [
            'Multi-factor ranking (Value, Momentum, Carry, Quality)',
            'Extreme percentile dislocation detection'
        ],
        'how_to_steps': [
            'Configure universe filters and conviction threshold',
            'Run scanner to populate live trade candidates'
        ]
    },
    '/signal-radar': {
        'title': 'Cross-Asset Signal Radar',
        'group_label': 'IDEAS & DESIGN',
        'breadcrumb_sub': 'Signal Radar',
        'description': 'Real-time multi-asset technical, macro, and quantitative signal monitoring grid with automated alert triggers.',
        'pills': [('RADAR', 'REAL-TIME'), ('CHANNELS', 'RATES / FX / EQ'), ('ALERT', 'ENABLED')],
        'information_sources': [
            'Intraday Stream Processing Engine',
            'Quantitative Rule Evaluator'
        ],
        'calculation_method': [
            'Composite signal scoring with dynamic weight allocation',
            'Threshold violation trigger logic'
        ],
        'how_to_steps': [
            'Review live radar matrix across asset classes',
            'Filter by high-conviction directional bias'
        ]
    },
    '/trade-expression': {
        'title': 'Trade Expression Optimizer & Payoff Architecture',
        'group_label': 'IDEAS & DESIGN',
        'breadcrumb_sub': 'Trade Expression',
        'description': 'Optimal instrument selection (Cash, Futures, Swaps, Vanilla Options, Structures) to maximize risk-adjusted trade return.',
        'pills': [('OPTIMIZER', 'PAYOFF ARCHITECTURE'), ('INSTRUMENTS', 'MULTI-TIER'), ('SOLVER', 'SLSQP')],
        'information_sources': [
            'Derivative Pricing Models',
            'Broker Transaction Cost Tables'
        ],
        'calculation_method': [
            'Cost-benefit optimization over probability distribution of returns',
            'Downside tail risk hedging efficiency maximization'
        ],
        'how_to_steps': [
            'Input market view and target price/time horizon',
            'Generate and compare optimized payoff structures'
        ]
    },
    '/quantlib': {
        'title': 'QuantLib Advanced Derivatives Pricer',
        'group_label': 'IDEAS & DESIGN',
        'breadcrumb_sub': 'QuantLib Pricer',
        'description': 'Institutional pricing and risk analytics for exotics, structured notes, Bermudan swaptions, and callable bonds.',
        'pills': [('LIBRARY', 'QUANTLIB PYTHON'), ('MODELS', 'HULL-WHITE / BLACK'), ('ACCURACY', 'HIGH PRECISION')],
        'information_sources': [
            'Market Term Structures',
            'Volatility Cubes'
        ],
        'calculation_method': [
            '1F / 2F Hull-White short rate lattice pricing',
            'Monte Carlo engine with Sobol quasi-random numbers'
        ],
        'how_to_steps': [
            'Select derivative contract specifications',
            'Compute price, Greeks, and cash flow schedule'
        ]
    },
    '/scenario': {
        'title': 'Scenario Planner & Macro Stress Testing',
        'group_label': 'IDEAS & DESIGN',
        'breadcrumb_sub': 'Scenario Planner',
        'description': 'Hypothetical and historical macroeconomic crisis simulations (e.g. 2008 GFC, 2013 Taper Tantrum, 2020 COVID).',
        'pills': [('SCENARIOS', 'HISTORICAL + HYPO'), ('SIMULATOR', 'MULTI-ASSET'), ('CAPITAL', 'STRESSED')],
        'information_sources': [
            'Historical Crisis Factor Returns',
            'Macroeconomic Shock Matrices'
        ],
        'calculation_method': [
            'Full revaluation under stressed factor shifts',
            'Non-linear correlation breakdown adjustments'
        ],
        'how_to_steps': [
            'Select preset crisis scenario or define custom shocks',
            'Run stress test simulation and review P&L impact'
        ]
    },
    '/rates-rv': {
        'title': 'Rates Relative Value & Pre-Trade Scanner',
        'group_label': 'IDEAS & DESIGN',
        'breadcrumb_sub': 'Rates RV Pre-Trade',
        'description': 'Scanning government bond basis, swap spreads (ASW), butterfly curvature, and invoice spreads across global yields.',
        'pills': [('STRATEGY', 'RATES RV'), ('SPREADS', 'ASW / BOX / FLY'), ('METRIC', 'Z-SCORE')],
        'information_sources': [
            'Government Bond Tick Data',
            'Interest Rate Swap Quotes'
        ],
        'calculation_method': [
            'Asset Swap Spread (ASW) calculation',
            'Spline-based fitted curve spread regression residuals'
        ],
        'how_to_steps': [
            'Select sovereign bond market (US Treasuries, Bunds, JGBs)',
            'Scan for historical Z-score extreme butterfly anomalies'
        ]
    },
    '/monte-carlo': {
        'title': 'Monte Carlo Simulation Engine',
        'group_label': 'IDEAS & DESIGN',
        'breadcrumb_sub': 'Monte Carlo',
        'description': 'Stochastic trajectory path simulation for portfolio risk, path-dependent options, and terminal wealth distributions.',
        'pills': [('SIMULATION', 'PATHS: 50,000'), ('PROCESS', 'GBM / HESTON / JUMP'), ('ENGINE', 'GPU ACCEL')],
        'information_sources': [
            'Historical Volatility & Correlation Matrices',
            'Jump-Diffusion Parameters'
        ],
        'calculation_method': [
            'Geometric Brownian Motion & Heston Stochastic Volatility',
            'Cholesky decomposition for correlated paths'
        ],
        'how_to_steps': [
            'Set asset drift, volatility, correlation, and horizon',
            'Analyze terminal return percentiles and VaR thresholds'
        ]
    },
    '/backtest': {
        'title': 'Strategy Backtester & Execution Engine',
        'group_label': 'IDEAS & DESIGN',
        'breadcrumb_sub': 'Strategy Backtester',
        'description': 'Vectorized and event-driven backtesting engine for cross-asset systematic quant strategies.',
        'pills': [('ENGINE', 'VECTORIZED / EVENT'), ('METRICS', 'SHARPE, SORTINO, DD'), ('COSTS', 'SLIPPAGE + COMM')],
        'information_sources': [
            'Point-in-Time Historical Price & Volume Store',
            'Corporate Actions Adjusted Returns'
        ],
        'calculation_method': [
            'Walk-forward optimization with out-of-sample cross validation',
            'Slippage, market impact, and fee models'
        ],
        'how_to_steps': [
            'Select strategy logic and asset universe',
            'Configure capital allocation and review Sharpe/drawdown metrics'
        ]
    },
    '/portfolio': {
        'title': 'Portfolio Risk & Factor Exposures',
        'group_label': 'PORTFOLIO',
        'breadcrumb_sub': 'Portfolio Manager',
        'description': 'Factor risk decomposition, margin optimization, stress testing, and real-time P&L attribution.',
        'pills': [('FRAMEWORK', 'BARRA / RISK METRICS'), ('CONFIDENCE', '99% VaR'), ('OPTIMIZER', 'SLSQP')],
        'information_sources': [
            'Live Book Positions & Order Executions',
            'Multi-Factor Risk Models'
        ],
        'calculation_method': [
            'Parametric & Historical Value at Risk (VaR / CVaR)',
            'Euler risk contribution & marginal VaR allocation'
        ],
        'how_to_steps': [
            'Review portfolio NAV, leverage, and factor risk exposures',
            'Run risk-budgeting rebalance optimizer'
        ]
    },
    '/ai-command': {
        'title': 'AI Command Center & Copilot Hub',
        'group_label': 'AI & RESEARCH',
        'breadcrumb_sub': 'AI Command Center',
        'description': 'Autonomous macro intelligence orchestration, multi-agent dispatching, and research synthesis.',
        'pills': [('LLM', 'GEMINI-PRO / CLAUDE'), ('AGENTS', 'ACTIVE'), ('RAG', 'HYBRID EMBEDDINGS')],
        'information_sources': [
            'Real-Time Global News Wire',
            'Institutional Research Papers',
            'Proprietary Strategy Database'
        ],
        'calculation_method': [
            'Multi-agent consensus synthesis',
            'Hierarchical retrieval-augmented generation (RAG)'
        ],
        'how_to_steps': [
            'Issue natural language query or research prompt to Copilot',
            'Review agent research breakdown and synthesized summaries'
        ]
    },
    '/llm': {
        'title': 'LLM Macro Assistant & Reasoning Engine',
        'group_label': 'AI & RESEARCH',
        'breadcrumb_sub': 'LLM Macro Assistant',
        'description': 'Interactive conversational macro strategist providing deep quantitative reasoning and cross-asset trade analysis.',
        'pills': [('MODEL', 'REASONING ENGINE'), ('TEMPERATURE', '0.2 LOW'), ('STREAMING', 'ON')],
        'information_sources': [
            'Pikachu Central Knowledge Graph',
            'Macro Model Output Store'
        ],
        'calculation_method': [
            'Chain-of-thought financial reasoning',
            'Semantic context grounding'
        ],
        'how_to_steps': [
            'Chat directly with macro analyst agent regarding market anomalies',
            'Request instant scenario payoff computations and briefings'
        ]
    },
    '/research-rag': {
        'title': 'Research Portal & Document RAG',
        'group_label': 'AI & RESEARCH',
        'breadcrumb_sub': 'Research Portal RAG',
        'description': 'Semantic search and Q&A across thousands of broker research PDFs, central bank minutes, and academic papers.',
        'pills': [('DOCUMENTS', 'INDEXED 10,000+'), ('EMBEDDINGS', 'VECTOR DB'), ('SEARCH', 'HYBRID')],
        'information_sources': [
            'Broker Strategy Research PDFs',
            'Federal Reserve / IMF Publications'
        ],
        'calculation_method': [
            'Dense vector cosine similarity retrieval',
            'Reciprocal Rank Fusion (RRF) reranking'
        ],
        'how_to_steps': [
            'Search research topic or specific company/macro keyword',
            'Review citations and synthesized executive summaries'
        ]
    },
    '/tagents': {
        'title': 'T-Agents (Quant Mind) Autonomous Lab',
        'group_label': 'AI & RESEARCH',
        'breadcrumb_sub': 'T-Agents (Quant Mind)',
        'description': 'Autonomous agent collective continuously generating, backtesting, and vetting algorithmic trading strategies.',
        'pills': [('AGENTS', '8 DEPLOYED'), ('CYCLE', 'AUTONOMOUS RESEARCH'), ('STATUS', 'RUNNING')],
        'information_sources': [
            'Global Market Data Feeds',
            'Strategy Performance Database'
        ],
        'calculation_method': [
            'Reinforcement learning policy optimization',
            'Autonomous code generation and sandbox backtesting'
        ],
        'how_to_steps': [
            'Monitor active autonomous agent research tasks',
            'Approve newly vetted candidate models for deployment'
        ]
    },
    '/vol-lab': {
        'title': 'Vol Lab & Exotic Structuring',
        'group_label': 'SYSTEM & UTILITIES',
        'breadcrumb_sub': 'Vol Lab',
        'description': 'Cross-asset volatility analytics, surface fitting, local/stochastic vol calibrations, and exotic option pricing.',
        'pills': [('SURFACE', 'SVI / SABR'), ('MODEL', 'DUPIRE LOCAL VOL'), ('ENGINE', 'GPU ACCEL')],
        'information_sources': [
            'Exchange Options Quote Feeds',
            'Over-the-Counter Volatility Surfaces'
        ],
        'calculation_method': [
            'Stochastic Volatility Inspired (SVI) parameter calibration',
            'Dupire equation local volatility surface extraction'
        ],
        'how_to_steps': [
            'Select underlying asset and options expiration slice',
            'Calibrate SVI / SABR parameters to market quotes and price exotics'
        ]
    },
    '/demark': {
        'title': 'DeMark TD Sequential & Timing Indicators',
        'group_label': 'SYSTEM & UTILITIES',
        'breadcrumb_sub': 'DeMark',
        'description': 'TD Sequential, TD Combo, and TD Setup count indicators identifying exhaustion and trend reversal inflection points.',
        'pills': [('INDICATOR', 'TD SEQUENTIAL'), ('COUNTS', 'SETUP 9 / CD 13'), ('STATUS', 'SCANNING')],
        'information_sources': [
            'Tick & Bar Daily Price History'
        ],
        'calculation_method': [
            'TD Setup (9 consecutive closes vs 4 bars prior)',
            'TD Countdown (13 closes vs high/low 2 bars prior)'
        ],
        'how_to_steps': [
            'Select target asset ticker and bar interval (Daily, Weekly)',
            'Inspect active TD Setup counts and completed 9/13 reversal signals'
        ]
    },
    '/logs': {
        'title': 'System Audit & Compliance Logs',
        'group_label': 'SYSTEM & UTILITIES',
        'breadcrumb_sub': 'System Audit Logs',
        'description': 'Real-time ingestion and compliance inspection of audit logs, runtime stderr tracebacks, and workstation diagnostics.',
        'pills': [('MODULE', 'SYSTEM AUDIT'), ('SOURCE', 'RUNTIME LOGS'), ('REFRESH', '5S POLL')],
        'live_badge': 'SYSTEM TELEMETRY · 5s poll',
        'information_sources': [
            'outputs/system_audit.log',
            'dash_out.log & dash_err.log'
        ],
        'calculation_method': [
            'Chronological descending multi-file log aggregation',
            'Parent-anchored multi-line traceback grouping'
        ],
        'how_to_steps': [
            'Filter runtime logs by severity level (ERROR, WARNING, INFO, DEBUG)',
            'Inspect full stack traces and refresh diagnostics on demand'
        ]
    },
    '/recreate': {
        'title': 'Autonomous Agent Replication Blueprint',
        'group_label': 'SYSTEM & UTILITIES',
        'breadcrumb_sub': 'Recreation Blueprint',
        'description': 'Static architectural specification, mathematical formulations, DAO contracts, and TDD verification runbook for Pikachu Quant Workstation.',
        'pills': [('DOC', 'STATIC SPEC'), ('FORMAT', 'MARKDOWN + KATEX'), ('RAW API', '/RECREATE.MD')],
        'live_badge': 'STATIC SPECIFICATION · DOC',
        'information_sources': [
            'docs/RECREATION_GUIDE.md (Repository Specification)'
        ],
        'calculation_method': [
            'Static reference specification (no live market feed required)'
        ],
        'how_to_steps': [
            'Review system architecture and mathematical formulations below',
            'Download or copy raw markdown via the action bar or GET /recreate.md'
        ]
    },
    '/data-ingestion': {
        'title': 'Data Ingestion & Hub Pipeline Center',
        'group_label': 'DATA HUB',
        'breadcrumb_sub': 'Data Ingestion Pipeline',
        'description': 'Governed database readiness matrix, proactive DAO gap Watchdog (Tier 1 / Tier 2), provenance lineage, and manual feed refresh triggers.',
        'pills': [('STORE', 'PIKACHU_V2'), ('WATCHDOG', 'TIER 1 / TIER 2'), ('SYNC', '30S PROBE')],
        'live_badge': 'DAO WATCHDOG · 30s probe',
        'information_sources': [
            'Unified DAO AdminService & MariaDB (pikachu_v2)',
            'Proactive DAO Watchdog Sweep Telemetry'
        ],
        'calculation_method': [
            'Concurrent 8-table row count & Watchdog gap gating',
            'Freshness SLA evaluation against MAX(trade_date) & UTC ingested_at'
        ],
        'how_to_steps': [
            'Inspect Top Freshness Banner and Watchdog Open Gap Alerts',
            'Trigger Tier 1 / Tier 2 healing sweeps or dataset refreshes'
        ]
    }
}


def load_all_metadata():
    if os.path.exists(PAGE_META_FILE):
        try:
            with open(PAGE_META_FILE, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception as e:
            logger.error(f'Error reading page metadata: {e}')
    return {}

load_page_metadata = load_all_metadata


def save_all_metadata(data):
    try:
        os.makedirs(os.path.dirname(PAGE_META_FILE), exist_ok=True)
        with open(PAGE_META_FILE, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        return True
    except Exception as e:
        logger.error(f'Error saving page metadata: {e}')
        return False

save_page_metadata = save_all_metadata


def _resolve_dynamic_metadata(norm_path: str) -> dict:
    """Resolve group and clean title from sidebar layout navigation when not in registry."""
    try:
        from src.dash_app.layout import SIDEBAR_GROUPS, PATH_TO_GROUP
        grp_val = PATH_TO_GROUP.get(norm_path, 'markets')
        grp_name = 'MARKETS'
        title = norm_path.strip('/').replace('-', ' ').title() or 'Overview'
        for g in SIDEBAR_GROUPS:
            if g.get('value') == grp_val:
                grp_name = g.get('label', 'MARKETS')
            for label, href, icon in g.get('links', []):
                if href.lower().rstrip('/') == norm_path:
                    # Strip leading icon emojis if present in label
                    title = label.split(' ', 1)[1] if any(char in label[:2] for char in ['📊', '📈', '💹', '🌐', '🛢️', '🏛️', '🇸🇬', '📄', '🔬']) else label
                    break
    except Exception:
        grp_name = 'MARKETS'
        title = norm_path.strip('/').replace('-', ' ').title() or 'Overview'

    return {
        'title': f'{title} Suite' if not title.lower().endswith(('suite', 'monitor', 'hub', 'pricer', 'lab')) else title,
        'group_label': grp_name,
        'breadcrumb_sub': title,
        'description': f'Institutional quant analytics, monitoring, and execution workbench for {title}.',
        'pills': [('DATA', 'UNIFIED DAO'), ('STATUS', 'LIVE'), ('CUT', 'NY CLOSE')],
        'sources': ['Institutional Bloomberg Market Data feeds', 'Unified DAO cross-asset staging database'],
        'calc_method': ['Real-time continuous mark-to-market calculations', 'Institutional risk and quantitative models'],
        'steps': ['Select target parameters and filters from the control panel', 'Execute quantitative analytics pipeline', 'Inspect generated analytical figures and data tables']
    }


def get_page_doc(pathname):
    norm_path = (pathname or '/').strip().lower().rstrip('/')
    if norm_path in ('', '/home'):
        norm_path = '/'

    # 1. Check user-saved custom metadata
    meta = load_all_metadata()
    data = None
    if norm_path in meta:
        data = dict(meta[norm_path])
    else:
        for k, v in meta.items():
            if k.lower().rstrip('/') == norm_path or v.get('route', '').lower().rstrip('/') == norm_path:
                data = dict(v)
                break

    # 2. Check canonical default registry
    if not data:
        if norm_path in DEFAULT_PAGE_REGISTRY:
            data = dict(DEFAULT_PAGE_REGISTRY[norm_path])
        else:
            # Check route without leading slash or alias
            for k, v in DEFAULT_PAGE_REGISTRY.items():
                if k.lower().rstrip('/') == norm_path:
                    data = dict(v)
                    break

    # 2b. Resolve secondary alias routes via router.TAB_MAP to canonical route metadata
    if not data:
        try:
            from src.dash_app.router import TAB_MAP
        except Exception:
            TAB_MAP = {}
        tab_mod = TAB_MAP.get(norm_path)
        if tab_mod:
            canonical_candidates = [
                r for r, mod in TAB_MAP.items()
                if mod == tab_mod and r.lower().rstrip('/') != norm_path
            ]
            for cand in canonical_candidates:
                cand_norm = cand.lower().rstrip('/')
                if cand_norm in meta:
                    data = dict(meta[cand_norm])
                    data['route'] = norm_path
                    break
            if not data:
                for cand in canonical_candidates:
                    cand_norm = cand.lower().rstrip('/')
                    if cand_norm in DEFAULT_PAGE_REGISTRY:
                        data = dict(DEFAULT_PAGE_REGISTRY[cand_norm])
                        data['route'] = norm_path
                        break

    # 2c. Resolve consolidated legacy alias routes (e.g. /india-rates -> /interbank-liquidity)
    if not data:
        _consolidated_aliases = {
            '/india-rates': '/interbank-liquidity',
        }
        target_canon = _consolidated_aliases.get(norm_path)
        if target_canon:
            if target_canon in meta:
                data = dict(meta[target_canon])
                data['route'] = norm_path
            elif target_canon in DEFAULT_PAGE_REGISTRY:
                data = dict(DEFAULT_PAGE_REGISTRY[target_canon])
                data['route'] = norm_path

    # 3. Dynamic layout resolution fallback
    if not data:
        data = _resolve_dynamic_metadata(norm_path)

    if not data.get('route'):
        data['route'] = norm_path

    # Normalize aliases across schema versions
    if 'information_sources' not in data and 'sources' in data:
        data['information_sources'] = data['sources']
    if 'sources' not in data and 'information_sources' in data:
        data['sources'] = data['information_sources']

    if 'calculation_method' not in data and 'calc_method' in data:
        data['calculation_method'] = data['calc_method']
    if 'calc_method' not in data and 'calculation_method' in data:
        data['calc_method'] = data['calculation_method']

    if 'how_to_steps' not in data and 'steps' in data:
        data['how_to_steps'] = data['steps']
    if 'steps' not in data and 'how_to_steps' in data:
        data['steps'] = data['how_to_steps']

    return data

get_page_metadata = get_page_doc


def save_page_doc(pathname, doc_data):
    norm_path = (pathname or '/').strip().lower().rstrip('/')
    if norm_path in ('', '/home'):
        norm_path = '/'
    meta = load_all_metadata()
    target_key = None
    if norm_path in meta:
        target_key = norm_path
    else:
        for k, v in meta.items():
            if k.lower().rstrip('/') == norm_path or v.get('route', '').lower().rstrip('/') == norm_path:
                target_key = k
                break
    if not target_key:
        target_key = norm_path
    existing = meta.get(target_key, {}) if isinstance(meta.get(target_key), dict) else {}
    merged = {**existing, **doc_data}
    meta[target_key] = merged
    return save_all_metadata(meta)


def _resolve_workflow_group_label(pathname: str, fallback: str) -> str:
    """Sync page breadcrumb group label with the active 7 Trader's Workflow sidebar groups."""
    norm = (pathname or '/').strip().lower().rstrip('/') or '/'
    try:
        from src.dash_app.layout import PATH_TO_META
    except Exception:
        return fallback
    meta = PATH_TO_META.get(norm)
    if meta:
        return meta[3]
    try:
        from src.dash_app.router import TAB_MAP
        target_mod = TAB_MAP.get(norm)
        if target_mod:
            for route, mod in TAB_MAP.items():
                if mod == target_mod and route in PATH_TO_META:
                    return PATH_TO_META[route][3]
    except Exception:
        pass
    return fallback


def render_page_doc_banner(pathname):
    """
    Renders a compact single-row Stitch Institutional Desk Ribbon (breadcrumb + title +
    real elapsed freshness badge + safe action buttons) with subtitle, non-redundant
    metadata pills, and 3-column Methodology guide tucked inside a collapsible drawer.
    """
    import time as _time
    page_info = get_page_doc(pathname)
    title = page_info.get('title', 'Page Analytics')
    group_label = _resolve_workflow_group_label(pathname, page_info.get('group_label', 'MARKETS'))
    breadcrumb_sub = page_info.get('breadcrumb_sub', title)
    desc = page_info.get('description', '')
    raw_pills = page_info.get('pills', [('DATA', 'UNIFIED DAO')])
    # Omit redundant STATUS/CUT pills already displayed in the global AppShell header bar
    pills = [
        (lbl, val) for lbl, val in raw_pills
        if str(lbl).strip().upper() not in ('STATUS', 'CUT')
    ] or [('DATA', 'UNIFIED DAO')]
    sources = page_info.get('information_sources', [])
    calc_methods = page_info.get('calculation_method', [])
    steps = page_info.get('how_to_steps', [])
    mounted_epoch = int(_time.time())
    custom_badge = page_info.get('live_badge')
    live_badge = custom_badge if (custom_badge and '4s ago' not in str(custom_badge)) else 'LIVE · just now'

    if isinstance(sources, str):
        sources = [s.strip() for s in sources.split('\n') if s.strip()]
    if isinstance(calc_methods, str):
        calc_methods = [c.strip() for c in calc_methods.split('\n') if c.strip()]
    if isinstance(steps, str):
        steps = [s.strip() for s in steps.split('\n') if s.strip()]
    steps = [re.sub(r'^\s*\d+\.\s*', '', str(s).strip()) for s in steps if str(s).strip()]

    clean_path = (pathname or 'page').replace('/', '_').replace('-', '_').strip('_') or 'page'

    # Master Desk Ribbon (Top Row)
    master_ribbon = html.Div([
        # Left cluster: Breadcrumb + Title + Live Pulsing Status
        html.Div([
            # Theme-aware Caption Breadcrumb
            html.Div([
                html.Span(group_label.upper(), style={
                    'color': 'var(--text-muted)',
                    'fontWeight': 'var(--fw-caption)',
                    'fontSize': 'var(--fs-caption)',
                    'letterSpacing': 'var(--ls-caption)',
                    'fontFamily': 'var(--font-caption)'
                }),
                html.Span(' / ', style={
                    'color': 'var(--text-muted)',
                    'opacity': '0.5',
                    'margin': '0 4px',
                    'fontSize': 'var(--fs-caption)',
                    'fontFamily': 'var(--font-caption)'
                }),
                html.Span(breadcrumb_sub.upper(), style={
                    'color': 'var(--accent-gold)',
                    'fontWeight': 'var(--fw-caption)',
                    'fontSize': 'var(--fs-caption)',
                    'letterSpacing': 'var(--ls-caption)',
                    'fontFamily': 'var(--font-caption)'
                }),
            ], className='d-flex align-items-center shrink-0'),

            html.Span('|', style={'color': 'var(--border-subtle)', 'fontSize': '12px', 'margin': '0 6px'}),

            # Main Page Title
            html.Span(title, className='stitch-page-title', title=desc or title, style={
                'color': 'var(--text-primary)',
                'fontWeight': '700',
                'fontSize': 'var(--fs-hero)',
                'letterSpacing': '-0.01em',
                'fontFamily': 'var(--font-heading)'
            }),

            # Real Live Freshness Badge (updated client-side via data-banner-mounted-at)
            html.Div([
                html.Span(className='stitch-live-dot me-1.5'),
                html.Span(live_badge, style={
                    'color': 'var(--accent-green)',
                    'fontWeight': '600',
                    'fontSize': '10px',
                    'letterSpacing': '0.04em',
                    'fontFamily': 'var(--font-caption)'
                }, **{'data-banner-mounted-at': str(mounted_epoch)}),
            ], className='d-flex align-items-center px-2 py-0.5 rounded ms-2', style={
                'backgroundColor': 'var(--bg-tertiary)',
                'border': '1px solid var(--border-subtle)'
            })
        ], className='d-flex align-items-center flex-wrap gap-1 min-w-0'),

        # Right cluster: Compact Action Buttons + Methodology Toggle (F9 hotkey remains active)
        html.Div([
            html.Button([
                DashIconify(icon='akar-icons:download', width=12, className='me-1', style={'color': 'var(--text-muted)'}),
                html.Span('EXPORT'),
            ], id={'type': 'stitch-export-btn', 'index': clean_path}, className='stitch-hdr-btn', title='Export Active View Summary (.md)', type='button', **{'data-banner-action': 'export', 'data-route': pathname, 'data-page-title': title, 'data-page-desc': desc}),

            html.Button([
                DashIconify(icon='akar-icons:arrow-cycle', width=12, className='me-1', style={'color': 'var(--accent-gold)'}),
                html.Span('REFRESH'),
            ], id={'type': 'stitch-sync-btn', 'index': clean_path}, className='stitch-hdr-btn', title='Refresh Active Page Data', type='button', **{'data-banner-action': 'sync', 'data-route': pathname, 'data-page-title': title}),

            html.Button([
                html.Span('F9'),
            ], id={'type': 'stitch-f9-btn', 'index': clean_path}, className='stitch-hdr-btn', title='Toggle Sidebar Layout (F9)', type='button', **{'data-banner-action': 'f9'}),

            # Methodology Toggle Button
            dbc.Button([
                DashIconify(icon='akar-icons:book-open', width=12, className='me-1', style={'color': 'var(--accent-gold)'}),
                html.Span('METHODOLOGY'),
                html.Span(' ▾', className='ms-1 small'),
            ], id={'type': 'stitch-doc-btn', 'index': clean_path}, className='stitch-hdr-btn stitch-hdr-btn-accent', title=desc or 'Show methodology & data sources', size='sm'),
        ], className='d-flex align-items-center gap-1.5 shrink-0')
    ], className='stitch-master-ribbon')

    # Subtitle & Non-Redundant Metadata Strip (tucked inside collapsible drawer to save vertical viewport)
    drawer_meta_strip = html.Div([
        html.Div(desc, style={
            'color': 'var(--text-secondary)',
            'fontSize': 'var(--fs-body)',
            'fontFamily': 'var(--font-caption)'
        }, className='me-2'),
        html.Div([
            html.Span([
                html.Span(f'{lbl}: ', style={'color': 'var(--text-muted)', 'fontWeight': '600', 'fontFamily': 'var(--font-caption)'}),
                html.Span(val, style={
                    'color': 'var(--accent-gold)' if any(k in lbl.upper() for k in ['DATA', 'SURFACE', 'CALC']) else 'var(--text-primary)',
                    'fontWeight': '600',
                    'fontFamily': 'var(--font-data)'
                }),
            ], className='px-2 py-0.5 rounded me-1.5', style={
                'backgroundColor': 'var(--bg-card)',
                'border': '1px solid var(--border-subtle)',
                'fontSize': 'var(--fs-caption)'
            })
            for lbl, val in pills
        ], className='d-flex align-items-center flex-wrap shrink-0')
    ], className='stitch-subtitle-strip')

    # Collapsible 3-Column Methodology Drawer
    methodology_card = dbc.Collapse(
        dbc.Card(
            dbc.CardBody([
                drawer_meta_strip,
                dbc.Row([
                    # Col 1: Information Sources
                    dbc.Col([
                        html.Div([
                            DashIconify(icon='akar-icons:statistic-up', width=13, className='me-1.5', style={'color': 'var(--accent-cyan)'}),
                            html.Span('INFORMATION SOURCES', style={
                                'color': 'var(--accent-cyan)',
                                'fontSize': 'var(--fs-caption)',
                                'fontWeight': 'var(--fw-caption)',
                                'letterSpacing': 'var(--ls-caption)',
                                'fontFamily': 'var(--font-caption)'
                            }),
                        ], className='d-flex align-items-center mb-2'),
                        html.Ul([
                            html.Li(s, style={'fontSize': 'var(--fs-body)', 'color': 'var(--text-secondary)', 'marginBottom': '4px'})
                            for s in sources
                        ] if sources else [html.Li('Institutional live market feeds', style={'fontSize': 'var(--fs-body)', 'color': 'var(--text-secondary)'})], className='ps-3 mb-0')
                    ], md=4, className='border-end border-secondary border-opacity-10 mb-2 mb-md-0'),

                    # Col 2: Calculation Method
                    dbc.Col([
                        html.Div([
                            DashIconify(icon='akar-icons:gear', width=13, className='me-1.5', style={'color': 'var(--accent-green)'}),
                            html.Span('CALCULATION METHOD', style={
                                'color': 'var(--accent-green)',
                                'fontSize': 'var(--fs-caption)',
                                'fontWeight': 'var(--fw-caption)',
                                'letterSpacing': 'var(--ls-caption)',
                                'fontFamily': 'var(--font-caption)'
                            }),
                        ], className='d-flex align-items-center mb-2'),
                        html.Ul([
                            html.Li(c, style={'fontSize': 'var(--fs-body)', 'color': 'var(--text-secondary)', 'marginBottom': '4px'})
                            for c in calc_methods
                        ] if calc_methods else [html.Li('Standard quantitative model engines', style={'fontSize': 'var(--fs-body)', 'color': 'var(--text-secondary)'})], className='ps-3 mb-0')
                    ], md=4, className='border-end border-secondary border-opacity-10 mb-2 mb-md-0'),

                    # Col 3: How-To Steps
                    dbc.Col([
                        html.Div([
                            DashIconify(icon='akar-icons:check-box', width=13, className='me-1.5', style={'color': 'var(--accent-amber)'}),
                            html.Span('HOW TO USE & CREATE OUTPUT', style={
                                'color': 'var(--accent-amber)',
                                'fontSize': 'var(--fs-caption)',
                                'fontWeight': 'var(--fw-caption)',
                                'letterSpacing': 'var(--ls-caption)',
                                'fontFamily': 'var(--font-caption)'
                            }),
                        ], className='d-flex align-items-center mb-2'),
                        html.Ol([
                            html.Li(st, style={'fontSize': 'var(--fs-body)', 'color': 'var(--text-secondary)', 'marginBottom': '4px'})
                            for st in steps
                        ] if steps else [html.Li('Configure parameters and evaluate outputs', style={'fontSize': 'var(--fs-body)', 'color': 'var(--text-secondary)'})], className='ps-3 mb-0')
                    ], md=4),
                ])
            ], style={
                'backgroundColor': 'var(--bg-card)',
                'border': '1px solid var(--border-subtle)',
                'borderRadius': 'var(--card-radius)',
                'padding': '14px 18px',
                'marginTop': '8px',
                'marginBottom': '14px'
            })
        ),
        id={'type': 'stitch-doc-collapse', 'index': clean_path},
        is_open=False
    )

    return html.Div([
        master_ribbon,
        methodology_card
    ], className='stitch-page-header-wrapper')


@callback(
    Output({'type': 'stitch-doc-collapse', 'index': MATCH}, 'is_open'),
    Input({'type': 'stitch-doc-btn', 'index': MATCH}, 'n_clicks'),
    State({'type': 'stitch-doc-collapse', 'index': MATCH}, 'is_open'),
    prevent_initial_call=True
)
def toggle_stitch_doc(n_clicks, is_open):
    if n_clicks:
        return not is_open
    return is_open


render_doc_banner = render_page_doc_banner
