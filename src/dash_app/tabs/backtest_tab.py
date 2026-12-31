import logging
import re
import dash
from dash import html, dcc, callback_context, no_update
from dash.dependencies import Input, Output, State, ALL
import dash_bootstrap_components as dbc
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import pandas as pd
import numpy as np
from datetime import datetime, timedelta, date
import time
from src.dash_app.app import app
from src.dash_app.components.ag_grid import create_ag_grid
from src.dash_app.components.param_hint import param_label
from src.dash_app.components.tv_chart import build_line_records, create_tv_chart
from src.core.trade_ticket import extract_active_ticket
from src.data import dao, unified_dao
from src.analytics.engines.trade_idea_funnel_engine import TradeIdeaFunnelEngine
from src.backtest.validation import (
    analyze_parameter_sensitivity,
    bootstrap_input_series_strategy,
    bootstrap_performance_ci,
    deflated_sharpe_ratio,
    evaluate_strategy_promotion,
    export_html_tearsheet,
    probability_of_backtest_overfitting,
    run_cost_stress_sweep,
    run_crisis_and_regime_stress,
    run_multiple_randomized_backtests,
)
from src.dash_app.components.backtest_robustness_panel import (
    compact_bootstrap_summary,
    extract_active_params,
    get_param_spec,
    get_strategy_param_options,
    parse_axis_range,
    parse_wf_grid_text,
    render_bootstrap_view,
    render_promotion_decision_banner,
    render_randomized_wf_view,
    render_robustness_panel,
    render_sensitivity_view,
    render_stress_and_crisis_view,
    render_unavailable_alert,
    render_walk_forward_view,
)
logger = logging.getLogger(__name__)

def _build_backtest_equity_tv_chart(res, symbol: str, strat: str, initial_capital: float):
    eq = getattr(res, 'equity_curve', None)
    if eq is None or len(eq) < 2:
        return None
    eq_s = pd.Series(eq).dropna().astype(float)
    if eq_s.empty:
        return None
    dates = pd.to_datetime(eq_s.index).strftime('%Y-%m-%d').tolist()
    eq_vals = eq_s.tolist()
    running_max = eq_s.cummax().replace(0.0, np.nan)
    dd_pct = ((eq_s / running_max) - 1.0).fillna(0.0) * 100.0
    day_ret = eq_s.pct_change().fillna(0.0) * 100.0

    hist_rows = [
        {'time': t, 'value': round(float(d), 3), 'color': 'rgba(239, 68, 68, 0.48)' if d < 0 else 'rgba(148, 163, 184, 0.14)'}
        for t, d in zip(dates, dd_pct.tolist())
    ]
    bar_meta = {
        t: {'dd': round(float(d), 2), 'ret': round(float(r), 2)}
        for t, d, r in zip(dates, dd_pct.tolist(), day_ret.tolist())
    }

    markers = []
    trades_df = getattr(res, 'trades', None)
    if isinstance(trades_df, pd.DataFrame) and not trades_df.empty and len(trades_df) <= 80:
        d_col = next((c for c in ('Entry Date', 'entry_date', 'Date', 'date') if c in trades_df.columns), None)
        s_col = next((c for c in ('Direction', 'Side', 'side', 'direction') if c in trades_df.columns), None)
        if d_col:
            date_set = set(dates)
            for _, trow in trades_df.iterrows():
                try:
                    ts = pd.to_datetime(trow[d_col]).strftime('%Y-%m-%d')
                except Exception:
                    continue
                if ts not in date_set:
                    continue
                side = str(trow[s_col]).upper() if s_col else 'LONG'
                is_long = 'LONG' in side or 'BUY' in side
                markers.append({
                    'time': ts,
                    'position': 'belowBar' if is_long else 'aboveBar',
                    'color': '#22c55e' if is_long else '#ef4444',
                    'shape': 'arrowUp' if is_long else 'arrowDown',
                    'text': 'L' if is_long else 'S',
                    'size': 1,
                })

    init_cap = float(initial_capital or eq_vals[0])
    peak_eq = float(max(eq_vals))
    price_lines = [
        {'price': init_cap, 'color': '#64748b', 'title': 'START', 'lineWidth': 1, 'lineStyle': 2},
    ]
    if peak_eq > init_cap * 1.001:
        price_lines.append({'price': peak_eq, 'color': '#22c55e', 'title': 'HWM', 'lineWidth': 1, 'lineStyle': 2})

    return create_tv_chart(
        id='bt-equity-tv-chart',
        title=f'{symbol} ({strat}) — Equity Curve & Underwater Drawdown',
        subtitle=f'Start ${init_cap:,.0f} · Peak ${peak_eq:,.0f}',
        badge_text='TRADINGVIEW CANVAS',
        height=430,
        area_data=build_line_records(dates, eq_vals),
        default_mode='area',
        histogram={'name': 'Drawdown %', 'data': hist_rows, 'topMargin': 0.76, 'bottomMargin': 0.0, 'priceScaleId': 'bt_dd'},
        markers=markers,
        price_lines=price_lines,
        bar_meta=bar_meta,
        precision=2,
        min_move=0.01,
        show_sma_toggle=True,
        default_sma=True,
        default_range='ALL',
        png_filename=f'backtest_{str(symbol).replace(" ", "_")}_{strat}_equity.png',
    )


def _safe_data(res):
    if hasattr(res, 'data') and res.data is not None:
        return res.data
    return pd.DataFrame()

try:
    from src.backtest.data import BacktestData
    from src.backtest.engine import run_backtest
    from src.backtest.pnl_vector import RollSpec
    from src.backtest.strategy import create_strategy
    from src.backtest.optimization import run_walk_forward_backtest
    from src.backtest.visualization import BacktestVisualizer
    from src.strategies.backtest_adapters import create_strategy_with_adapters, get_strategy_grid
    HAS_BACKTEST = True
    BACKTEST_ERROR = None
except ImportError as e:
    HAS_BACKTEST = False
    BACKTEST_ERROR = str(e)


def build_trade_ledger_table(res, symbol="USD/KRW", initial_capital=100000.0):
    """Render only engine-produced round trips; never synthesize executions."""
    trades_df = getattr(res, 'trades', None)
    if trades_df is None or not isinstance(trades_df, pd.DataFrame) or trades_df.empty:
        return dbc.Alert(
            'No round-trip trades were generated. The P&L vector below still shows all marked positions and costs.',
            color='secondary',
        )
    trades_df = trades_df.copy()
    for column in ('Position Sizing ($)', 'Trade PnL ($)', 'Cumulative PnL ($)'):
        if column in trades_df:
            trades_df[column] = pd.to_numeric(trades_df[column], errors='coerce').map(
                lambda value: f"${value:+,.2f}" if pd.notna(value) else ''
            )
    if 'return_dec' in trades_df.columns:
        trades_df['Return (%)'] = pd.to_numeric(trades_df['return_dec'], errors='coerce').map(
            lambda value: f"{value:+.2%}" if pd.notna(value) else ''
        )
        trades_df = trades_df.drop(columns=['return_dec'])
    elif 'Return (%)' in trades_df.columns:
        trades_df['Return (%)'] = pd.to_numeric(trades_df['Return (%)'], errors='coerce').map(
            lambda value: f"{value:+.2f}%" if pd.notna(value) else ''
        )
    pnl_cols = tuple(c for c in ('Trade PnL ($)', 'Cumulative PnL ($)', 'Return (%)') if c in trades_df.columns)
    status_cols = tuple(c for c in ('Direction', 'Side') if c in trades_df.columns)
    return create_ag_grid(
        trades_df,
        title=f"Trade Ledger — {symbol}" if symbol else "Trade Ledger",
        height=380,
        page_size=10,
        floating_filter=True,
        quick_filter=True,
        pnl_cols=pnl_cols,
        status_cols=status_cols,
        csv_filename="backtest_trade_ledger.csv",
    )


def resolve_roll_spec(mode, value_bps, symbol, start_date):
    """Translate UI controls into the engine's strict roll-data contract."""
    selected = str(mode or 'none').lower()
    if selected == 'none':
        return RollSpec.none()
    if selected in {'manual_annualized_bps', 'manual_daily_bps'}:
        if value_bps is None:
            raise ValueError('Enter a roll value for the selected manual roll mode.')
        return RollSpec(
            mode='annualized_bps' if selected == 'manual_annualized_bps' else 'daily_bps',
            value_bps=float(value_bps),
            source='manual-ui',
            strict=True,
            time_cut='5pm_ny',
        )
    if selected != 'canonical_annualized_bps':
        raise ValueError(f'Unsupported roll mode: {mode}.')

    result = unified_dao.datasets.load(
        'analytics.fx_carry.history',
        filters={'start_date': pd.to_datetime(start_date).date()},
    )
    frame = result.require_usable().copy()
    required = {'analysis_date', 'carry_bps'}
    if not required.issubset(frame.columns):
        raise ValueError('Canonical roll history is missing analysis_date or carry_bps.')
    pair = str(symbol or '').upper().replace(' CURNCY', '').replace('/', '')[:6]
    if 'pair' in frame.columns:
        frame = frame[frame['pair'].astype(str).str.upper().str.replace('/', '', regex=False) == pair]
    if frame.empty:
        raise ValueError(f'Canonical roll history is unavailable for {pair}.')
    series = pd.Series(
        pd.to_numeric(frame['carry_bps'], errors='coerce').to_numpy(),
        index=pd.to_datetime(frame['analysis_date']),
    ).dropna()
    if series.empty:
        raise ValueError(f'Canonical roll history has no usable observations for {pair}.')
    return RollSpec(
        mode='annualized_bps',
        series=series,
        source=f'unified_dao:analytics.fx_carry.history:{pair}:5pm_ny',
        strict=True,
        time_cut='5pm_ny',
    )


def build_pnl_vector_view(res):
    vector = getattr(res, 'pnl_vector', None)
    if vector is None or not isinstance(vector, pd.DataFrame) or vector.empty:
        return dbc.Alert('The engine did not return a daily P&L vector.', color='warning')

    frame = vector.copy()
    fig = go.Figure()
    components = [
        ('daily_spot_pnl', 'Spot', '#00d2ff'),
        ('daily_roll_pnl', 'Roll', '#ffd166'),
        ('daily_transaction_cost', 'Transaction cost', '#ff6b6b'),
        ('daily_residual_pnl', 'Residual', '#b388ff'),
    ]
    for column, label, color in components:
        if column in frame:
            fig.add_trace(go.Bar(x=frame.index, y=frame[column], name=label, marker_color=color))
    fig.add_trace(go.Scatter(
        x=frame.index,
        y=frame['cumulative_total_pnl'],
        name='Cumulative total',
        line={'color': '#00ff88', 'width': 2.5},
        yaxis='y2',
    ))
    fig.update_layout(
        template='plotly_dark',
        barmode='relative',
        height=410,
        margin={'l': 0, 'r': 0, 't': 35, 'b': 0},
        plot_bgcolor='rgba(0,0,0,0)',
        paper_bgcolor='rgba(0,0,0,0)',
        yaxis={'title': 'Daily P&L ($)'},
        yaxis2={'title': 'Cumulative P&L ($)', 'overlaying': 'y', 'side': 'right'},
        legend={'orientation': 'h'},
    )

    display_columns = [
        'date', 'position', 'mark', 'daily_spot_pnl', 'daily_roll_pnl',
        'daily_transaction_cost', 'daily_residual_pnl', 'daily_total_pnl',
        'cumulative_total_pnl', 'data_status', 'roll_source',
    ]
    display = frame[[column for column in display_columns if column in frame.columns]].copy()
    if 'date' in display:
        display['date'] = pd.to_datetime(display['date']).dt.strftime('%Y-%m-%d')
    numeric = display.select_dtypes(include=[np.number]).columns
    display[numeric] = display[numeric].round(4)
    status = str(frame['data_status'].iloc[-1]) if 'data_status' in frame else 'UNKNOWN'
    source = str(frame['roll_source'].iloc[-1]) if 'roll_source' in frame else 'unknown'
    return html.Div([
        dbc.Alert(f'P&L vector status: {status}. Roll source: {source}.', color='info'),
        dcc.Graph(figure=fig),
        create_ag_grid(
            display,
            title='Daily P&L Vector',
            height=420,
            page_size=15,
            floating_filter=True,
            quick_filter=True,
            pnl_cols=tuple(c for c in display.columns if any(k in str(c).lower() for k in ('pnl', 'ret', 'carry', 'roll'))),
            csv_filename='backtest_pnl_vector.csv',
        ),
    ])

def get_available_symbols():
    try:
        frame = _safe_data(unified_dao.reference.instruments())
        syms = frame['symbol'].dropna().astype(str).tolist()
        return syms or ['USDKRW Curncy', 'EURUSD Curncy', 'USDJPY Curncy', 'SPX Index']
    except Exception:
        return ['USDKRW Curncy', 'EURUSD Curncy', 'USDJPY Curncy', 'SPX Index']

available_symbols = get_available_symbols()
default_symbol = 'USDKRW Curncy' if 'USDKRW Curncy' in available_symbols else available_symbols[0]

strategy_options = [
    {'label': 'Price Momentum Trend Filter (momentum)', 'value': 'momentum'},
    {'label': 'Z-Score Mean Reversion (mean_reversion)', 'value': 'mean_reversion'},
    {'label': 'Channel Breakout Strategy (breakout)', 'value': 'breakout'},
    {'label': 'Volatility Risk Premium / Carry (vol_risk)', 'value': 'vol_risk'},
    {'label': 'Cross-FX Cointegration VECM (cross_fx_vecm)', 'value': 'cross_fx_vecm'},
    {'label': 'Global Rates PCA Curve Model (global_rates_pca)', 'value': 'global_rates_pca'},
    {'label': 'KRW Foreign Equity Flow Signal (krw_flow)', 'value': 'krw_flow'},
    {'label': 'Dual Moving-Average Crossover (sma_crossover)', 'value': 'sma_crossover'},
    {'label': 'RSI Trend Oscillator (rsi_oscillator)', 'value': 'rsi_oscillator'},
]

def parse_backtest_prefill(search):
    payload = TradeIdeaFunnelEngine.decode_prefill_payload(search)
    if not payload:
        return {}
    params = payload.get('bt_params', {})
    return {
        'symbol': str(payload.get('bt_symbol', '')),
        'strategy': str(payload.get('bt_strategy', '')),
        'mode': str(payload.get('bt_mode', 'vectorized')),
        'params': params if isinstance(params, dict) else {},
        'note': str(payload.get('bt_validation_note', ''))
    }

def render_backtest_prefill_context(search):
    values = parse_backtest_prefill(search)
    if not values:
        return html.Div()
    summary = f"{values.get('strategy', 'Backtest')} on {values.get('symbol', 'selected instrument')}"
    note = values.get('note', '')
    return dbc.Alert([
        html.Strong('Trade Idea Funnel handoff: '),
        html.Span(summary),
        html.Div(note, className='small mt-1') if note else html.Div()
    ], color='info', className='mb-3')

def _compute_hac_ols_stats(X: np.ndarray, y: np.ndarray, beta_hat: np.ndarray):
    """Compute Newey-West HAC standard errors, t-statistics, and two-sided p-values."""
    from scipy import stats as _scipy_stats
    n, k = X.shape
    resid = y - (X @ beta_hat)
    xtx_inv = np.linalg.pinv(X.T @ X)
    lag = min(5, max(1, int(n ** 0.25)))
    # Bartlett-weighted Newey-West meat matrix
    uX = X * resid[:, None]
    S = uX.T @ uX
    for l in range(1, lag + 1):
        w = 1.0 - (l / (lag + 1.0))
        gamma_l = uX[l:].T @ uX[:-l]
        S = S + w * (gamma_l + gamma_l.T)
    cov = (n / max(1, n - k)) * (xtx_inv @ S @ xtx_inv)
    se = np.sqrt(np.maximum(np.diag(cov), 1e-18))
    t_vals = beta_hat / se
    df_dof = max(1, n - k)
    p_vals = 2.0 * _scipy_stats.t.sf(np.abs(t_vals), df=df_dof)
    return t_vals, p_vals


def compute_factor_attribution(returns: pd.Series, risk_free_rate: float = 0.04) -> dict:
    """
    Computes institutional Fama-French multi-factor beta decomposition with Newey-West HAC
    t-statistics and p-values using governed factor histories from Unified DAO.
    """
    unavail = {
        'alpha': 0.0,
        'mkt_rf': 0.0,
        'smb': 0.0,
        'hml': 0.0,
        'r_squared': 0.0,
        'beta_compliant': True,
        't_stats': {'alpha': None, 'mkt_rf': None, 'smb': None, 'hml': None},
        'p_vals': {'alpha': None, 'mkt_rf': None, 'smb': None, 'hml': None},
        'n_obs': 0,
        'available': False,
    }
    if returns is None or len(returns.dropna()) < 5:
        return unavail
    ret = returns.dropna()
    n = len(ret)
    rf_daily = (1.0 + risk_free_rate) ** (1.0 / 252.0) - 1.0
    excess_ret = ret - rf_daily

    try:
        from datetime import timezone
        from src.data import dao
        from src.data.access.types import AccessPolicy
        start_d = ret.index[0]
        end_d = ret.index[-1]
        start_date = start_d.date() if hasattr(start_d, 'date') else start_d
        end_date = end_d.date() if hasattr(end_d, 'date') else end_d

        factor_res = dao.market.history(
            symbols=('SPX Index', 'IWM US Equity', 'TLT US Equity'),
            start=start_date,
            end=end_date,
            policy=AccessPolicy.BACKTEST,
            knowledge_cutoff=datetime.now(timezone.utc),
        )
        if factor_res is not None and factor_res.data is not None and not factor_res.data.empty:
            f_df = factor_res.data.pct_change().dropna(how='all')
            common_idx = excess_ret.index.intersection(f_df.index)
            if len(common_idx) >= 10:
                y = excess_ret.loc[common_idx].to_numpy(dtype=float)
                mkt = (f_df.loc[common_idx, 'SPX Index'].fillna(0.0) - rf_daily).to_numpy(dtype=float) if 'SPX Index' in f_df else np.zeros(len(common_idx))
                smb = (f_df.loc[common_idx, 'IWM US Equity'].fillna(0.0) - f_df.loc[common_idx, 'SPX Index'].fillna(0.0)).to_numpy(dtype=float) if 'IWM US Equity' in f_df and 'SPX Index' in f_df else np.zeros(len(common_idx))
                hml = (f_df.loc[common_idx, 'TLT US Equity'].fillna(0.0) * -0.5).to_numpy(dtype=float) if 'TLT US Equity' in f_df else np.zeros(len(common_idx))

                X = np.column_stack([np.ones(len(common_idx)), mkt, smb, hml])
                beta_hat, _, _, _ = np.linalg.lstsq(X, y, rcond=None)
                t_vals, p_vals = _compute_hac_ols_stats(X, y, beta_hat)

                alpha_ann = float(beta_hat[0] * 252.0)
                beta_mkt = float(beta_hat[1])
                beta_smb = float(beta_hat[2])
                beta_hml = float(beta_hat[3])

                y_pred = X @ beta_hat
                ss_tot = float(np.sum((y - np.mean(y)) ** 2))
                ss_res = float(np.sum((y - y_pred) ** 2))
                r2 = float(1.0 - (ss_res / ss_tot)) if ss_tot > 0 else 0.0

                return {
                    'alpha': alpha_ann,
                    'mkt_rf': beta_mkt,
                    'smb': beta_smb,
                    'hml': beta_hml,
                    'r_squared': max(0.0, r2),
                    'beta_compliant': abs(beta_mkt) <= 0.02,
                    't_stats': {
                        'alpha': round(float(t_vals[0]), 2),
                        'mkt_rf': round(float(t_vals[1]), 2),
                        'smb': round(float(t_vals[2]), 2),
                        'hml': round(float(t_vals[3]), 2),
                    },
                    'p_vals': {
                        'alpha': round(float(p_vals[0]), 4),
                        'mkt_rf': round(float(p_vals[1]), 4),
                        'smb': round(float(p_vals[2]), 4),
                        'hml': round(float(p_vals[3]), 4),
                    },
                    'n_obs': int(len(common_idx)),
                    'available': True,
                }
    except Exception:
        pass

    ann_ret = float((1.0 + ret).prod() ** (252.0 / max(1, n)) - 1.0)
    unavail['alpha'] = ann_ret - risk_free_rate
    return unavail


class SlippageAdjustedResult(dict):
    """Result dictionary with attribute-style access for slippage adjusted metrics."""
    def __getattr__(self, name):
        try:
            return self[name]
        except KeyError:
            raise AttributeError(f"'SlippageAdjustedResult' object has no attribute '{name}'")
            
    def __setattr__(self, name, value):
        self[name] = value


def compute_slippage_adjusted_pnl(
    pnl_df: pd.DataFrame,
    slippage_bps: float = 2.5,
    borrow_rate_bps: float = 150.0,
    daily_adv: float = 50_000_000.0,
    initial_capital: float = 100000.0,
    slippage_already_applied: bool = False,
) -> SlippageAdjustedResult:
    """
    Computes institutional slippage-adjusted and short-borrow-adjusted net PnL,
    net Sharpe ratio, annualized turnover, and maximum strategy capacity (Two Sigma / AQR Gate G3 & G4).
    
    Args:
        pnl_df: DataFrame with backtest PnL vector or return series.
        slippage_bps: Mandatory trade execution slippage in basis points (default: 2.5 bps, range 2.0 - 5.0 bps).
        borrow_rate_bps: Short borrow cost in annualized basis points (default: 150.0 bps).
        daily_adv: Average Daily Volume in USD for capacity estimation (default: $50M).
        initial_capital: Portfolio starting capital (default: $100,000).
        
    Returns:
        SlippageAdjustedResult dict with:
            - gross_pnl (Series)
            - net_pnl (Series)
            - cumulative_gross_pnl (Series)
            - cumulative_net_pnl (Series)
            - slippage_cost (Series & total)
            - borrow_drag (Series & total)
            - gross_sharpe (float)
            - net_sharpe (float)
            - annualized_turnover_pct (float)
            - daily_turnover (float)
            - max_capacity_usd (float)
            - max_capacity_m (float)
            - adjusted_df (DataFrame)
    """
    if pnl_df is None or len(pnl_df) == 0:
        empty_s = pd.Series(dtype=float)
        return SlippageAdjustedResult({
            'gross_pnl': empty_s,
            'net_pnl': empty_s,
            'cumulative_gross_pnl': empty_s,
            'cumulative_net_pnl': empty_s,
            'total_gross_pnl': 0.0,
            'total_net_pnl': 0.0,
            'total_slippage_cost': 0.0,
            'total_borrow_drag': 0.0,
            'slippage_cost': empty_s,
            'borrow_drag': empty_s,
            'gross_sharpe': 0.0,
            'net_sharpe': 0.0,
            'annualized_turnover_pct': 0.0,
            'annualized_turnover': 0.0,
            'Annualized Turnover (%)': 0.0,
            'daily_turnover': 0.0,
            'max_capacity_usd': 0.0,
            'max_capacity_m': 0.0,
            'capacity_m': 0.0,
            'Estimated Strategy Capacity ($M)': 0.0,
            'Gross Sharpe': 0.0,
            'Slippage-Adjusted Net Sharpe': 0.0,
            'adjusted_df': pd.DataFrame(),
            'pnl_df': pd.DataFrame(),
            'df': pd.DataFrame(),
        })

    pdf = pnl_df.copy()
    n = max(1, len(pdf))
    
    # 1. Equity and notional baseline
    equity_series = pd.to_numeric(
        pdf.get('equity', pd.Series(initial_capital, index=pdf.index)), errors='coerce'
    ).fillna(initial_capital)
    init_cap = float(equity_series.iloc[0]) if len(equity_series) > 0 and not pd.isna(equity_series.iloc[0]) and equity_series.iloc[0] > 0 else initial_capital
    avg_equity = max(1.0, float(equity_series.mean()))
    
    # 2. Traded Notional calculation
    if 'traded_notional' in pdf.columns:
        traded_notional = pd.to_numeric(pdf['traded_notional'], errors='coerce').fillna(0.0).abs()
    elif 'position' in pdf.columns:
        pos = pd.to_numeric(pdf['position'], errors='coerce').fillna(0.0)
        pos_diff = pos.diff().abs()
        if len(pos_diff) > 0:
            pos_diff.iloc[0] = abs(pos.iloc[0])
        mark = pd.to_numeric(pdf.get('mark', pd.Series(1.0, index=pdf.index)), errors='coerce').fillna(1.0)
        if pos.abs().max() <= 2.0 and pos.abs().max() > 0:
            traded_notional = pos_diff * equity_series
        else:
            traded_notional = pos_diff * mark
    else:
        traded_notional = pd.Series(0.0, index=pdf.index)
        
    # 3. Short Notional calculation
    if 'short_notional' in pdf.columns:
        short_notional = pd.to_numeric(pdf['short_notional'], errors='coerce').fillna(0.0).abs()
    elif 'position' in pdf.columns:
        pos = pd.to_numeric(pdf['position'], errors='coerce').fillna(0.0)
        short_pos = (-pos).clip(lower=0.0)
        mark = pd.to_numeric(pdf.get('mark', pd.Series(1.0, index=pdf.index)), errors='coerce').fillna(1.0)
        if pos.abs().max() <= 2.0 and pos.abs().max() > 0:
            short_notional = short_pos * equity_series
        else:
            short_notional = short_pos * mark
    else:
        short_notional = pd.Series(0.0, index=pdf.index)

    # 4. Mandatory transaction slippage and short borrow drag (never double-deduct engine slippage)
    borrow_drag = short_notional * (float(borrow_rate_bps) / 10000.0) * (1.0 / 252.0)

    # 5. Gross & Net PnL
    if slippage_already_applied and 'daily_total_pnl' in pdf.columns:
        engine_net = pd.to_numeric(pdf['daily_total_pnl'], errors='coerce').fillna(0.0)
        engine_tc = (
            pd.to_numeric(pdf['daily_transaction_cost'], errors='coerce').fillna(0.0)
            if 'daily_transaction_cost' in pdf.columns
            else pd.Series(0.0, index=pdf.index)
        )
        slippage_cost = (-engine_tc).clip(lower=0.0)
        gross_pnl = engine_net - engine_tc
        net_pnl = engine_net - borrow_drag
    else:
        slippage_cost = traded_notional * (float(slippage_bps) / 10000.0)
        if 'daily_total_pnl' in pdf.columns:
            gross_pnl = pd.to_numeric(pdf['daily_total_pnl'], errors='coerce').fillna(0.0)
        elif 'daily_pnl' in pdf.columns:
            gross_pnl = pd.to_numeric(pdf['daily_pnl'], errors='coerce').fillna(0.0)
        elif 'pnl' in pdf.columns:
            gross_pnl = pd.to_numeric(pdf['pnl'], errors='coerce').fillna(0.0)
        elif 'strategy_return' in pdf.columns:
            ret = pd.to_numeric(pdf['strategy_return'], errors='coerce').fillna(0.0)
            gross_pnl = ret * init_cap
        elif 'returns' in pdf.columns:
            ret = pd.to_numeric(pdf['returns'], errors='coerce').fillna(0.0)
            gross_pnl = ret * init_cap
        elif 'equity' in pdf.columns:
            gross_pnl = equity_series.diff().fillna(0.0)
        else:
            gross_pnl = pd.Series(0.0, index=pdf.index)
        net_pnl = gross_pnl - slippage_cost - borrow_drag

    cum_gross = gross_pnl.cumsum()
    cum_net = net_pnl.cumsum()

    # 7. Returns and Sharpe Ratios
    if 'returns' in pdf.columns:
        gross_ret = pd.to_numeric(pdf['returns'], errors='coerce').fillna(0.0)
        net_ret = gross_ret - (slippage_cost + borrow_drag) / init_cap
    else:
        gross_ret = gross_pnl / init_cap
        net_ret = net_pnl / init_cap

    gross_std = float(gross_ret.std())
    gross_sharpe = float(gross_ret.mean() / gross_std * np.sqrt(252.0)) if gross_std > 1e-12 else 0.0

    net_std = float(net_ret.std())
    net_sharpe = float(net_ret.mean() / net_std * np.sqrt(252.0)) if net_std > 1e-12 else 0.0

    # 8. Turnover and Strategy Capacity (Gate G4)
    total_traded = float(traded_notional.sum())
    daily_turnover = total_traded / (2.0 * avg_equity * n)
    annualized_turnover_pct = daily_turnover * 252.0 * 100.0

    if daily_turnover > 1e-6:
        max_capacity_usd = (float(daily_adv) * 0.02) / daily_turnover
    else:
        max_capacity_usd = float(daily_adv) * 100.0
    max_capacity_m = max_capacity_usd / 1e6

    # 9. Build adjusted dataframe
    pdf['traded_notional'] = traded_notional
    pdf['short_notional'] = short_notional
    pdf['slippage_cost'] = slippage_cost
    pdf['borrow_drag'] = borrow_drag
    pdf['gross_pnl'] = gross_pnl
    pdf['net_pnl'] = net_pnl
    pdf['cumulative_gross_pnl'] = cum_gross
    pdf['cumulative_net_pnl'] = cum_net
    pdf['net_equity'] = init_cap + cum_net
    pdf['net_return'] = net_ret

    return SlippageAdjustedResult({
        'gross_pnl': gross_pnl,
        'net_pnl': net_pnl,
        'cumulative_gross_pnl': cum_gross,
        'cumulative_net_pnl': cum_net,
        'total_gross_pnl': float(gross_pnl.sum()),
        'total_net_pnl': float(net_pnl.sum()),
        'total_slippage_cost': float(slippage_cost.sum()),
        'total_borrow_drag': float(borrow_drag.sum()),
        'slippage_cost': slippage_cost,
        'borrow_drag': borrow_drag,
        'gross_sharpe': float(gross_sharpe),
        'net_sharpe': float(net_sharpe),
        'Gross Sharpe': float(gross_sharpe),
        'Slippage-Adjusted Net Sharpe': float(net_sharpe),
        'annualized_turnover_pct': float(annualized_turnover_pct),
        'annualized_turnover': float(annualized_turnover_pct),
        'Annualized Turnover (%)': float(annualized_turnover_pct),
        'daily_turnover': float(daily_turnover),
        'max_capacity_usd': float(max_capacity_usd),
        'max_capacity_m': float(max_capacity_m),
        'capacity_m': float(max_capacity_m),
        'Estimated Strategy Capacity ($M)': float(max_capacity_m),
        'adjusted_df': pdf,
        'pnl_df': pdf,
        'df': pdf,
    })


def compute_annualized_turnover(pnl_vector: pd.DataFrame, initial_capital: float = 100000.0) -> float:
    """
    Computes annualized portfolio turnover percentage from the pnl_vector position deltas.
    Turnover % = (Sum(|ΔPosition * Mark|) / (2 * Mean(Equity))) * (252 / N)
    """
    if pnl_vector is None or pnl_vector.empty or 'position' not in pnl_vector.columns:
        return 0.0
    pv = pnl_vector
    pos = pd.to_numeric(pv['position'], errors='coerce').fillna(0.0)
    mark = pd.to_numeric(pv.get('mark', pd.Series(1.0, index=pv.index)), errors='coerce').fillna(1.0)
    equity = pd.to_numeric(pv.get('equity', pd.Series(initial_capital, index=pv.index)), errors='coerce').fillna(initial_capital)
    
    pos_diff = pos.diff().abs()
    if not pos_diff.empty:
        pos_diff.iloc[0] = abs(pos.iloc[0])
    traded_val = (pos_diff * mark).sum()
    avg_equity = max(1.0, float(equity.mean()))
    days = max(1, len(pv))
    
    annual_turnover = (traded_val / (2.0 * avg_equity)) * (252.0 / days) * 100.0
    return float(annual_turnover)


def _build_factor_attribution_card(factor_attr: dict):
    """Builds Fama-French Factor Attribution card and table using live OLS/HAC t-stats."""
    mkt_val = factor_attr.get('mkt_rf', 0.0)
    smb_val = factor_attr.get('smb', 0.0)
    hml_val = factor_attr.get('hml', 0.0)
    alpha_val = factor_attr.get('alpha', 0.0)
    r2_val = factor_attr.get('r_squared', 0.0)
    is_compliant = abs(mkt_val) <= 0.02
    avail = bool(factor_attr.get('available', False))
    t_stats = factor_attr.get('t_stats') or {}
    p_vals = factor_attr.get('p_vals') or {}
    n_obs = factor_attr.get('n_obs', 0)

    def _fmt_tp(k: str) -> str:
        t_v = t_stats.get(k)
        p_v = p_vals.get(k)
        if avail and t_v is not None and p_v is not None:
            return f"{float(t_v):+.2f} (p={float(p_v):.3f})"
        return "N/A (No Factor Feed)"

    alpha_p = p_vals.get('alpha')
    if not avail:
        alpha_status = "No Factor Benchmark Feed"
    elif alpha_val > 0 and (alpha_p is None or float(alpha_p) < 0.05):
        alpha_status = "Significant Alpha (p<0.05)"
    elif alpha_val > 0:
        alpha_status = "Positive (Insignificant)"
    else:
        alpha_status = "Negative Alpha"

    table_data = [
        {'Factor': 'Market Excess (Mkt-RF)', 'Beta': f"{mkt_val:+.4f}" if avail else "N/A", 'T-Stat / P-Val': _fmt_tp('mkt_rf'), 'Threshold': '|Beta| <= 0.02', 'Status': ('Institutional Neutral' if is_compliant else 'Market Sensitive') if avail else 'Unavailable'},
        {'Factor': 'Size (SMB - Small Minus Big)', 'Beta': f"{smb_val:+.4f}" if avail else "N/A", 'T-Stat / P-Val': _fmt_tp('smb'), 'Threshold': '|Beta| <= 0.05', 'Status': ('Neutral' if abs(smb_val) <= 0.05 else 'Size Tilted') if avail else 'Unavailable'},
        {'Factor': 'Value (HML - High Minus Low)', 'Beta': f"{hml_val:+.4f}" if avail else "N/A", 'T-Stat / P-Val': _fmt_tp('hml'), 'Threshold': '|Beta| <= 0.05', 'Status': ('Neutral' if abs(hml_val) <= 0.05 else 'Value Tilted') if avail else 'Unavailable'},
        {'Factor': 'Idiosyncratic Alpha (Annualized)', 'Beta': f"{alpha_val:+.2%}", 'T-Stat / P-Val': _fmt_tp('alpha'), 'Threshold': 'Alpha > 0 & p < 0.05', 'Status': alpha_status},
        {'Factor': 'Factor Model R-Squared (R²)', 'Beta': f"{r2_val:.1%}" if avail else "N/A", 'T-Stat / P-Val': f"HAC OLS (N={n_obs})" if avail else "N/A", 'Threshold': 'R² < 0.20 (Macro Alpha)', 'Status': ('Pure Uncorrelated' if r2_val < 0.20 else 'Factor Exposed') if avail else 'Unavailable'},
    ]

    factor_table = create_ag_grid(
        table_data,
        title='Fama-French Multi-Factor Beta Attribution',
        auto_height=True,
        pagination=False,
        floating_filter=False,
        csv_filename='fama_french_attribution.csv',
        column_defs=[
            {'field': 'Factor', 'headerName': 'FACTOR DIMENSION', 'minWidth': 210, 'flex': 1.4},
            {'field': 'Beta', 'headerName': 'BETA / ESTIMATE', 'type': 'rightAligned', 'cellClass': 'stitch-ag-num', 'headerClass': 'ag-right-aligned-header', 'cellRenderer': 'StitchPnlCell'},
            {'field': 'T-Stat / P-Val', 'headerName': 'HAC T-STAT / P-VAL', 'type': 'rightAligned', 'cellClass': 'stitch-ag-num', 'headerClass': 'ag-right-aligned-header'},
            {'field': 'Threshold', 'headerName': 'INSTITUTIONAL GATE THRESHOLD', 'minWidth': 160},
            {'field': 'Status', 'headerName': 'STATUS / CLASSIFICATION', 'cellRenderer': 'StitchStatusPill', 'minWidth': 160},
        ],
    )

    return html.Div([
        html.H5('🏛️ Fama-French Multi-Factor Beta Attribution (Newey-West HAC, |Beta| <= 0.02 Gate)', className='mt-4 mb-2 text-info'),
        html.P('Decomposition of strategy returns against SPX / IWM / TLT factor proxies from Unified DAO with Newey-West HAC standard errors.', className='text-muted small'),
        factor_table
    ])


def _gate_badge_color(gate_status: str) -> str:
    status = str(gate_status or 'CAUTION').upper()
    if status == 'PASS':
        return 'success'
    if status == 'FAIL':
        return 'danger'
    return 'warning'


def _build_bootstrap_ci_row(bootstrap_result: dict | None):
    if not bootstrap_result or bootstrap_result.get('data_status') != 'VALID':
        return None
    sh = bootstrap_result.get('sharpe') or {}
    mdd = bootstrap_result.get('max_drawdown') or {}
    pval = float(bootstrap_result.get('p_value', 1.0))
    return dbc.Row([
        dbc.Col([html.Small('Bootstrap 95% Sharpe CI', className='text-muted d-block'), html.H5(f"[{float(sh.get('ci_low', 0.0)):.2f}, {float(sh.get('ci_high', 0.0)):.2f}]", className='mb-0 text-info')], md=4),
        dbc.Col([html.Small('Bootstrap 95% Max DD CI', className='text-muted d-block'), html.H5(f"[{float(mdd.get('ci_low', 0.0)):.1%}, {float(mdd.get('ci_high', 0.0)):.1%}]", className='mb-0 text-danger')], md=4),
        dbc.Col([html.Small('P(Boot Sharpe <= 0)', className='text-muted d-block'), html.H5(f"{pval:.2%}", className='mb-0 text-warning')], md=4),
    ], className='g-2')


def build_multileg_attribution_waterfall(pnl_vector: pd.DataFrame) -> dcc.Graph:
    """Build Plotly Waterfall over the 9 canonical P&L attribution legs -> Net Total."""
    pv = pnl_vector if isinstance(pnl_vector, pd.DataFrame) else pd.DataFrame()
    leg_specs = [
        ("Spot", "daily_spot_pnl"),
        ("Carry", "daily_carry_pnl"),
        ("Curve/Convexity", "daily_curve_pnl"),
        ("Roll", "daily_roll_pnl"),
        ("Hedge", "daily_hedge_pnl"),
        ("Funding", "daily_funding_pnl"),
        ("FX Translation", "daily_fx_conversion_pnl"),
        ("Transaction Costs", "daily_transaction_cost"),
        ("Residual", "daily_residual_pnl"),
    ]
    labels, vals, measures = [], [], []
    for label, col in leg_specs:
        v = float(pd.to_numeric(pv[col], errors="coerce").fillna(0.0).sum()) if col in pv.columns else 0.0
        labels.append(label)
        vals.append(v if np.isfinite(v) else 0.0)
        measures.append("relative")
    net_total = float(pd.to_numeric(pv["daily_total_pnl"], errors="coerce").fillna(0.0).sum()) if "daily_total_pnl" in pv.columns else float(sum(vals))
    labels.append("Net Total")
    vals.append(net_total if np.isfinite(net_total) else 0.0)
    measures.append("total")
    fig = go.Figure(go.Waterfall(
        x=labels, y=vals, measure=measures,
        text=[f"${v:+,.0f}" for v in vals], textposition="outside",
        increasing={"marker": {"color": "#00e676"}},
        decreasing={"marker": {"color": "#ff5252"}},
        totals={"marker": {"color": "#00d2ff"}},
    ))
    fig.update_layout(
        title="Multi-Leg P&L Attribution Waterfall ($)", template="plotly_dark",
        height=320, margin=dict(l=40, r=20, t=45, b=40),
        plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)",
    )
    return dcc.Graph(id="bt-attribution-waterfall", figure=fig)


def _build_pit_provenance_badges(
    data_grading: int, data_status: str, knowledge_cutoff, decision_clock, snapshot_ids, pit_warnings
) -> list:
    items = []
    if int(data_grading or 1) >= 2 or str(data_status or "").upper() == "DEGRADED":
        items.append(dbc.Alert(
            [dbc.Badge("DEGRADED / GRADING=2 — PROMOTION BLOCKED", color="danger", className="me-2"),
             html.Span("Dataset contains lag-shifted or unverified PIT vintages; live promotion is hard-blocked.")],
            color="danger", className="py-2 px-3 mb-2",
        ))
    if pit_warnings and "PIT_FALLBACK_NULL_AVAILABLE_AT" in [str(w) for w in pit_warnings]:
        items.append(dbc.Alert(
            [dbc.Badge("PIT_FALLBACK_NULL_AVAILABLE_AT", color="warning", className="me-2"),
             html.Span("Legacy rows without available_at timestamps fell back to trade_date filtering.")],
            color="warning", className="py-1 px-3 mb-2 small",
        ))
    meta_parts = []
    if decision_clock:
        meta_parts.append(f"Clock: {decision_clock}")
    if knowledge_cutoff:
        meta_parts.append(f"Cutoff: {str(knowledge_cutoff)[:19]}")
    if snapshot_ids:
        meta_parts.append(f"Snapshots: {', '.join(str(s) for s in snapshot_ids[:3])}")
    if meta_parts:
        items.append(html.Div(" · ".join(meta_parts), className="small text-muted mb-2"))
    return items


def build_institutional_validation_card(
    dsr_result: dict,
    pbo_result: dict | None = None,
    bootstrap_result: dict | None = None,
    *,
    data_grading: int = 1,
    data_status: str = "VALID",
    knowledge_cutoff: str | None = None,
    decision_clock: str | None = None,
    snapshot_ids: list[str] | None = None,
    pit_warnings: list[str] | None = None,
    promotion_decision: dict | None = None,
):
    """Render the Institutional Overfitting & Validation Card (PSR, DSR, PBO, Bootstrap, PIT Badges)."""
    dsr_data = dsr_result or {}
    gate = str(dsr_data.get('gate_status', 'CAUTION')).upper()
    psr_val = float(dsr_data.get('psr', 0.0))
    dsr_val = float(dsr_data.get('dsr', 0.0))
    skew_val = float(dsr_data.get('skewness', 0.0))
    kurt_val = float(dsr_data.get('excess_kurtosis', 0.0))
    n_trials = int(dsr_data.get('n_trials', 1))
    e_max_sr = float(dsr_data.get('expected_max_sharpe', 0.0))

    body_children = _build_pit_provenance_badges(
        data_grading, data_status, knowledge_cutoff, decision_clock, snapshot_ids, pit_warnings
    )
    if promotion_decision:
        body_children.append(render_promotion_decision_banner(promotion_decision))
    body_children.append(
        dbc.Row([
            dbc.Col([html.Small('Probabilistic Sharpe (PSR)', className='text-muted d-block'), html.H5(f'{psr_val:.2%}', className='mb-0 text-info')], md=3),
            dbc.Col([html.Small(f'Deflated Sharpe (DSR, N={n_trials})', className='text-muted d-block'), html.H5(f'{dsr_val:.2%}', className='mb-0 text-light')], md=3),
            dbc.Col([html.Small('Skew / Excess Kurtosis', className='text-muted d-block'), html.H5(f'{skew_val:+.2f} / {kurt_val:+.2f}', className='mb-0')], md=3),
            dbc.Col([html.Small('E[Max SR] Hurdle', className='text-muted d-block'), html.H5(f'{e_max_sr:.2f}', className='mb-0')], md=3),
        ], className='g-2')
    )

    if pbo_result:
        pbo_gate = str(pbo_result.get('gate_status', 'CAUTION')).upper()
        body_children.append(html.Hr(className='my-2'))
        body_children.append(
            dbc.Row([
                dbc.Col([html.Small('CSCV Backtest Overfitting (PBO)', className='text-muted d-block'), html.H5([f"{float(pbo_result.get('pbo', 0.0)):.2%} ", dbc.Badge(pbo_gate, color=_gate_badge_color(pbo_gate))], className='mb-0')], md=4),
                dbc.Col([html.Small('OOS Degradation Slope', className='text-muted d-block'), html.H5(f"{float(pbo_result.get('degradation_slope', 0.0)):+.3f}", className='mb-0')], md=4),
                dbc.Col([html.Small('Prob(OOS Loss) / Splits', className='text-muted d-block'), html.H5(f"{float(pbo_result.get('prob_oos_loss', 0.0)):.1%} ({int(pbo_result.get('n_combinations', 0)):,})", className='mb-0')], md=4),
            ], className='g-2')
        )

    boot_row = _build_bootstrap_ci_row(bootstrap_result)
    if boot_row is not None:
        body_children.extend([html.Hr(className='my-2'), boot_row])

    return dbc.Card([
        dbc.CardHeader(
            dbc.Row([
                dbc.Col(html.H6('🛡️ Institutional Overfitting & Validation Guard', className='mb-0 text-info'), md=9),
                dbc.Col(dbc.Badge(f'Overfit Gate: {gate}', color=_gate_badge_color(gate), className='float-end'), md=3),
            ])
        ),
        dbc.CardBody(body_children),
    ], id='bt-validation-guard-card', className='mb-4 bg-dark border-secondary')


def _serialize_series(series: pd.Series | None) -> dict | None:
    if series is None or len(series) == 0:
        return None
    clean = pd.to_numeric(series, errors='coerce').dropna()
    if clean.empty:
        return None
    dates = [idx.isoformat() if hasattr(idx, 'isoformat') else str(idx) for idx in clean.index]
    return {'dates': dates, 'values': [float(v) for v in clean.to_numpy()]}


def _deserialize_series(payload: dict | None) -> pd.Series | None:
    if not payload or not payload.get('values'):
        return None
    dates = payload.get('dates', [])
    values = [float(v) for v in payload['values']]
    try:
        idx = pd.to_datetime(dates)
    except Exception:
        idx = pd.Index(dates)
    return pd.Series(values, index=idx, dtype=float)


def serialize_tearsheet_payload(
    returns: pd.Series,
    equity_curve: pd.Series | None = None,
    metrics: dict | None = None,
    dsr_result: dict | None = None,
    pbo_result: dict | None = None,
    title: str = 'Pikachu Institutional Backtest Tearsheet',
    bootstrap_result: dict | None = None,
    data_snapshot_ids: list[str] | None = None,
    data_grading: int | None = None,
    pit_warnings: list[str] | None = None,
    promotion_decision: dict | None = None,
    manifest: dict | None = None,
) -> dict:
    """Serialize real backtest outputs into a JSON-safe dcc.Store session payload."""
    clean_metrics = {
        k: float(v) for k, v in (metrics or {}).items()
        if isinstance(v, (int, float, np.number)) and np.isfinite(float(v))
    }
    clean_pbo = None
    if pbo_result:
        clean_pbo = {k: v for k, v in pbo_result.items() if k != 'logits'}
    manifest_dict = manifest.to_dict() if hasattr(manifest, 'to_dict') else (dict(manifest) if isinstance(manifest, dict) else None)
    return {
        'title': str(title),
        'returns': _serialize_series(returns),
        'equity_curve': _serialize_series(equity_curve),
        'metrics': clean_metrics,
        'dsr_result': dsr_result,
        'pbo_result': clean_pbo,
        'bootstrap_result': compact_bootstrap_summary(bootstrap_result),
        'data_snapshot_ids': list(data_snapshot_ids or []),
        'data_grading': data_grading,
        'pit_warnings': list(pit_warnings or []),
        'promotion_decision': promotion_decision,
        'manifest': manifest_dict,
    }


def _build_default_backtest_view():
    """Render an honest empty-state prompt on initial mount (strict Zero-Mock policy)."""
    empty_fig = go.Figure()
    empty_fig.update_layout(
        title="Backtest Equity & Drawdown — Awaiting Run",
        template="plotly_dark",
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
        height=380,
        margin=dict(l=40, r=40, t=50, b=30),
        annotations=[
            dict(
                text="No backtest executed yet. Select a symbol & strategy and click 'Run Single Backtest' to compute empirical performance.",
                xref="paper",
                yref="paper",
                x=0.5,
                y=0.5,
                showarrow=False,
                font=dict(color="#94a3b8", size=13),
            )
        ],
    )
    return html.Div([
        dbc.Alert(
            [
                dbc.Badge("Ready", color="info", className="me-2"),
                html.Span(
                    "No backtest executed yet. Configure a canonical instrument, date range, roll policy, and strategy on the left, "
                    "then click 'Run Single Backtest' to generate empirical P&L attribution."
                ),
            ],
            color="dark",
            className="mb-3 border border-info",
        ),
        dcc.Graph(id='bt-baseline-chart', figure=empty_fig),
    ])

DEFAULT_PB_TRADES = [
    {"trade_id": "FX_CNH_1", "trade_type": "FX", "symbol": "USDCNH Curncy", "notional": 10_000_000.0, "direction": "Long"},
    {"trade_id": "IRS_USD_10Y", "trade_type": "Swap", "symbol": "USOSFR10 Curncy", "notional": 10_000_000.0, "fixed_rate": 4.0, "tenor": 10.0, "direction": "Receive"},
    {"trade_id": "OPT_SPX_CALL", "trade_type": "Option", "symbol": "SPX Index", "strike": 5800.0, "multiplier": 100.0, "direction": "Long"},
]

_build_strategy = create_strategy_with_adapters if HAS_BACKTEST else None

_BT_HINTS: dict[str, str] = {
    "symbol": "Canonical Bloomberg / DAO ticker (e.g. EURUSD Curncy, USDJPY Curncy) to backtest.",
    "start": "Inclusive start date of the historical backtest sample.",
    "end": "Inclusive end date of the historical backtest sample.",
    "knowledge-cutoff": "Optional point-in-time (PIT) UTC cutoff date restricting DAO reads to data available on or before this timestamp.",
    "decision-clock": "Daily market close convention (NY 17:00 ET, London 16:00 LDN, or Asia 17:00 SGT) aligning signal generation and execution.",
    "template": "One-click institutional baseline preset that pre-fills strategy, horizon, and canonical FX roll assumptions.",
    "strategy": "Rule-based signal generator to simulate on the selected symbol (FX Options & Exotics live in FX Vol Lab -> Backtest).",
    "mode": "Vectorized runs fast array simulation; Event-Driven steps bar-by-bar with explicit order & fill ledger tracking.",
    "capital": "Starting portfolio equity in USD used to compute dollar PnL and position sizing.",
    "comm": "Round-trip / per-side trading cost in basis points (1 bp = 0.01%) deducted on position turnover.",
    "roll-mode": "FX forward carry / roll accrual: None (spot only), Canonical annualized bps from DAO, or Manual override.",
    "roll-value": "Manual carry rate in bps (annualized or per calendar day) — used only when Roll Treatment is set to a Manual mode.",
    "dnt-pair": "FX currency pair evaluated for empirical Double No-Touch (DNT) barrier survival and knockout distribution.",
    "dnt-tenor": "Barrier option holding maturity in calendar days (e.g. 30D = 1M window).",
    "dnt-monitor": "Intraday High/Low checks continuous daily high/low breach; Daily Close checks end-of-day closes only.",
    "fast-period": "Short-window Simple Moving Average lookback (trading days); crossing above Slow triggers long.",
    "slow-period": "Long-window Simple Moving Average lookback (trading days) defining the slower baseline trend.",
    "rsi-period": "Trailing lookback window (trading days) for Wilder's Relative Strength Index.",
    "upper-bound": "RSI overbought threshold above which the oscillator signals mean-reversion short.",
    "lower-bound": "RSI oversold threshold below which the oscillator signals mean-reversion long.",
    "mom-period": "Trailing return lookback window (trading days) measuring directional price momentum.",
    "mom-threshold": "Minimum absolute cumulative return (%) required over the lookback window to enter a directional position.",
    "bb-period": "Moving average lookback (trading days) forming the Bollinger Band centerline.",
    "bb-std": "Number of rolling standard deviations setting the upper and lower mean-reversion bands.",
    "brk-lookback": "Donchian channel high/low lookback window (trading days) triggering trend breakouts.",
    "krw-method": "Factor residualization model (Ridge, PCA, or Kalman filter) isolating idiosyncratic KRW flow alpha.",
    "rolling-window": "Trailing estimation window (trading days) for rolling betas, PCA factors, or cointegration.",
    "z-window": "Rolling lookback window (trading days) used to standardize residuals into z-scores.",
    "rv-window": "Trailing trading-day window used to measure realized volatility.",
    "z-threshold": "Absolute z-score entry trigger threshold for mean-reversion or vol-risk positioning.",
    "var-threshold": "Cumulative variance fraction explained by retained PCA factors (e.g. 0.95 = 95%).",
    "dv01-ratio": "DV01-neutral hedge ratio between Leg 1 and Leg 2 rates instruments.",
    "vecm-window": "Lookback window (trading days) for Johansen / VECM cointegration estimation.",
    "leg-weight": "Notional allocation percentage assigned to this leg of the cross-FX spread.",
    "leg2": "Secondary hedge currency pair forming the cointegrated cross-FX spread.",
}


def _bt_lbl(key: str, text: str, *, bold: bool = False, extra_class: str = "") -> html.Span:
    return param_label(text, _BT_HINTS[key], f"bt-tip-{key}", bold=bold, extra_class=extra_class)


def _build_bt_exec_accordion_item() -> dbc.AccordionItem:
    return dbc.AccordionItem([
        _bt_lbl("mode", "Engine Mode", bold=True),
        dcc.RadioItems(
            id='bt-mode',
            options=[{'label': ' Vectorized (Fast)', 'value': 'vectorized'}, {'label': ' Event-Driven (Detailed)', 'value': 'event'}],
            value='vectorized',
            className='mb-2 small',
            inputStyle={'margin-right': '5px'},
        ),
        dbc.Row([
            dbc.Col([_bt_lbl("capital", "Initial Capital ($)"), dbc.Input(id='bt-capital', type='number', min=1000, value=100000, step=5000, size='sm')], md=6),
            dbc.Col([_bt_lbl("comm", "Commission (bps)"), dbc.Input(id='bt-comm', type='number', min=0, value=2, step=0.5, size='sm')], md=6),
        ], className='g-2 mb-2'),
        _bt_lbl("roll-mode", "Roll Treatment"),
        dcc.Dropdown(
            id='bt-roll-mode',
            options=[
                {'label': 'Spot only (no roll)', 'value': 'none'},
                {'label': 'Canonical FX carry (annualized bps, NY 5pm)', 'value': 'canonical_annualized_bps'},
                {'label': 'Manual annualized roll (bps/year)', 'value': 'manual_annualized_bps'},
                {'label': 'Manual daily roll (bps/calendar day)', 'value': 'manual_daily_bps'},
            ],
            value='none',
            clearable=False,
            className='text-light mb-2',
        ),
        _bt_lbl("roll-value", "Manual Roll Value (bps)"),
        dbc.Input(id='bt-roll-value', type='number', value=None, step=0.1, placeholder='Required only for manual modes', size='sm', className='mb-1'),
        html.Small('Roll accrues over actual calendar-day gaps. Requested canonical roll blocks the run if observations are missing.', className='text-muted d-block'),
    ], title="Execution, Capital & FX Roll (Defaults: Vectorized · $100k · 2bp)", item_id="bt-acc-exec")


def _build_bt_pit_accordion_item() -> dbc.AccordionItem:
    return dbc.AccordionItem([
        _bt_lbl("template", "Institutional Baseline Templates"),
        dcc.Dropdown(
            id='bt-template',
            options=[
                {'label': 'Cross-Asset Momentum Trend (Canonical)', 'value': 'momentum'},
                {'label': 'Standard FX Carry (Canonical Roll)', 'value': 'fx_carry_canon'},
                {'label': 'Vol-Hedged Tail Risk (SPX VRP)', 'value': 'tail_hedge'},
            ],
            placeholder="Select a baseline template to pre-fill...",
            className='text-light mb-2',
        ),
        dbc.Row([
            dbc.Col([_bt_lbl("knowledge-cutoff", "PIT Cutoff"), dbc.Input(id='bt-knowledge-cutoff', type='date', value=None, placeholder='Optional UTC cutoff', size='sm')], md=6),
            dbc.Col([_bt_lbl("decision-clock", "Decision Clock"), dcc.Dropdown(
                id='bt-decision-clock',
                options=[
                    {'label': 'NY Close (17:00 ET)', 'value': 'NY_CLOSE'},
                    {'label': 'London Close (16:00 LDN)', 'value': 'LONDON_CLOSE'},
                    {'label': 'Asia Close (17:00 SGT)', 'value': 'ASIA_CLOSE'},
                ],
                value='NY_CLOSE',
                clearable=False,
                className='text-light',
            )], md=6),
        ], className='g-2'),
    ], title="Institutional PIT & Presets (Default: NY Close)", item_id="bt-acc-pit")


_single_portfolio_backtest_layout = html.Div([
    dcc.Store(id='bt-store-state', storage_type='session'),
    dcc.Store(id='bt-last-cmd-id', storage_type='memory', data=None),
    dcc.Store(id='bt-comparison-basket', storage_type='session', data=[]),
    dcc.Store(id='bt-tearsheet-store', storage_type='session'),
    dcc.Store(id='pb-trades-store', storage_type='session', data=DEFAULT_PB_TRADES),
    dcc.Download(id='bt-tearsheet-download'),
    
    html.H3('⚡ Multi-Strategy Backtester & Comparative Optimizer'),
    html.P('Test single strategies or build a multi-strategy comparison basket with variable frequencies, horizons, costs, and roll policies.', className='text-muted'),
    html.Hr(),
    
    html.Div([dbc.Alert(f'Strategy Backtesting module failed to load: {BACKTEST_ERROR}', color='danger')]) if not HAS_BACKTEST else html.Div(),
    
    # Multi-Strategy Comparison Tray Card
    dbc.Card([
        dbc.CardHeader([
            dbc.Row([
                dbc.Col(html.H5('📊 Multi-Strategy Comparison Basket (Compare 2, 3, 4, or more Strategies)', className='mb-0 text-info'), md=6),
                dbc.Col(
                    dbc.ButtonGroup([
                        dbc.Button('🚀 Compare Basket', id='bt-run-compare-btn', color='success', size='sm'),
                        dbc.Button('⚡ All Frequencies', id='bt-quick-freq-compare-btn', color='warning', size='sm'),
                        dbc.Button('🗑️ Clear', id='bt-clear-basket-btn', color='outline-danger', size='sm')
                    ], className='float-end'),
                    md=6
                )
            ])
        ]),
        dbc.CardBody([
            html.Div(id='bt-basket-display', children=[
                html.P('No strategies in comparison basket. Configure a strategy below and click ➕ Add Strategy to Basket or ⚡ Compare All Frequencies.', className='text-muted small mb-0')
            ])
        ])
    ], className='mb-4 bg-dark border-info'),
    
    dbc.Row([
        dbc.Col([
            html.H5('⚙️ Strategy Configuration'),
            _bt_lbl("symbol", "Ticker Symbol", bold=True),
            html.Div(id='bt-prefill-context'),
            dcc.Dropdown(id='bt-symbol', options=[{'label': s, 'value': s} for s in available_symbols], value=default_symbol, className='text-light mb-2'),
            
            dbc.Row([
                dbc.Col([_bt_lbl("start", "Start Date", bold=True), dbc.Input(id='bt-start', type='date', value=(min(date.today(), date(2026, 9, 28)) - timedelta(days=90)).isoformat(), size='sm')]),
                dbc.Col([_bt_lbl("end", "End Date", bold=True), dbc.Input(id='bt-end', type='date', value=min(date.today(), date(2026, 9, 28)).isoformat(), size='sm')])
            ], className='g-2 mb-2'),
            
            _bt_lbl("strategy", "Strategy Template / Type", bold=True),
            dcc.Dropdown(id='bt-strategy', options=strategy_options, value='momentum', className='text-light mb-1'),
            html.Small([
                'FX Options & Exotics backtesting uses Layer 2 canonical IV surfaces in ',
                dcc.Link('FX Vol Lab -> Backtest', href='/fxvol?tab=tab-vol-backtest', className='text-info'),
                '.',
            ], className='text-muted d-block mb-2'),
            html.Div(id='bt-dynamic-params', className='mb-2'),

            dbc.Accordion(
                [_build_bt_exec_accordion_item(), _build_bt_pit_accordion_item()],
                start_collapsed=True,
                always_open=True,
                flush=True,
                class_name='pika-backtest-accordion my-3',
            ),
            
            dbc.Row([
                dbc.Col(dbc.Button('🚀 Run Single Backtest', id='bt-run-btn', color='primary', className='w-100'), md=6),
                dbc.Col(dbc.Button('➕ Add to Basket', id='bt-add-basket-btn', color='info', outline=True, className='w-100'), md=6)
            ], className='g-2'),
            dbc.Row([
                dbc.Col(
                    dbc.Button(
                        '📌 Promote to Trade Tracker',
                        id='bt-promote-tracker-btn',
                        color='success',
                        size='sm',
                        className='w-100 mt-2',
                    ),
                    md=7,
                ),
                dbc.Col(
                    dbc.Button(
                        '📄 Tearsheet',
                        id='bt-export-tearsheet-btn',
                        color='outline-light',
                        size='sm',
                        className='w-100 mt-2',
                    ),
                    md=5,
                ),
            ], className='g-2'),
            html.Div(id='bt-promote-tracker-status', className='mt-2'),
        ], md=4),
        
        dbc.Col([
            dcc.Loading(html.Div(id='bt-main-content', children=_build_default_backtest_view()))
        ], md=8)
    ]),
    html.Hr(className='my-4'),
    dbc.Card([
        dbc.CardHeader(html.H5('🏦 Multi-Asset Portfolio Historical Backtester & 4-Way Taylor Attribution', className='mb-0 text-info')),
        dbc.CardBody([
            html.Div(id='bt-global-ticket-banner', className='mb-2'),
            dbc.Button('▶ Run Portfolio Backtest', id='pb-run-btn', color='primary', size='sm', className='mb-3 me-2'),
            dbc.Button('📥 Import Staged TradeTicket', id='bt-load-ticket-btn', color='outline-success', size='sm', className='mb-3'),
            dcc.Loading(html.Div(id='pb-output-container')),
        ]),
    ], className='mb-4 bg-dark border-secondary'),
    dbc.Card([
        dbc.CardHeader(html.H5('🎯 Empirical Double No-Touch (DNT) Barrier Backtester & Knockout Matrix', className='mb-0 text-warning')),
        dbc.CardBody([
            dbc.Row([
                dbc.Col([
                    _bt_lbl("dnt-pair", "FX Pair", bold=True),
                    dcc.Dropdown(
                        id='dnt-pair-select',
                        options=[{'label': p, 'value': p} for p in ['AUDNZD Curncy', 'USDCNH Curncy', 'EURUSD Curncy', 'USDJPY Curncy']],
                        value='AUDNZD Curncy',
                        clearable=False,
                        className='text-light',
                    ),
                ], md=3),
                dbc.Col([
                    _bt_lbl("dnt-tenor", "Tenor (Days)", bold=True),
                    dbc.Input(id='dnt-tenor-days', type='number', value=30, min=5, max=180, step=5),
                ], md=3),
                dbc.Col([
                    _bt_lbl("dnt-monitor", "Monitoring Mode", bold=True),
                    dcc.Dropdown(
                        id='dnt-monitor-mode',
                        options=[
                            {'label': 'Intraday High/Low', 'value': 'intraday_hl'},
                            {'label': 'Daily Close', 'value': 'close'},
                        ],
                        value='intraday_hl',
                        clearable=False,
                        className='text-light',
                    ),
                ], md=3),
                dbc.Col([
                    dbc.Button('▶ Run DNT Barrier Backtest', id='dnt-backtest-btn', color='warning', className='mt-4 w-100'),
                ], md=3),
            ], className='mb-3'),
            dcc.Loading(html.Div(id='dnt-backtest-output')),
        ]),
    ], className='mb-4 bg-dark border-secondary'),
])

def _build_backtest_layout():
    return html.Div([
        dcc.Store(id={"type": "bt-cmd-relay", "index": "main"}, storage_type="memory", data=None),
        dbc.Tabs(
            id="bt-main-tabs",
            active_tab="bt-tab-single",
            children=[
                dbc.Tab(
                    _single_portfolio_backtest_layout,
                    label="Single & Portfolio Backtest",
                    tab_id="bt-tab-single",
                ),
                dbc.Tab(
                    dcc.Loading(html.Div(id="bt-matrix-lazy-host", className="pt-2")),
                    label="Cross-Asset Matrix (1W–3M)",
                    tab_id="bt-tab-matrix",
                    id="bt-tab-matrix",
                ),
                dbc.Tab(
                    render_robustness_panel(),
                    label="Walk-Forward, Sensitivity & Bootstrap",
                    tab_id="bt-tab-robustness",
                    id="bt-tab-robustness",
                ),
            ],
        ),
    ])


from src.dash_app.components.strategy_matrix_panel import render_strategy_matrix_panel as _render_strategy_matrix_panel


@app.callback(
    Output({"type": "bt-cmd-relay", "index": ALL}, "data"),
    [Input("copilot-page-command", "data"), Input("url", "pathname")],
    State({"type": "bt-cmd-relay", "index": ALL}, "id"),
)
def _relay_copilot_command_to_backtest(command, pathname, relay_ids):
    """Forward Copilot commands only when /backtest is mounted, avoiding nonexistent-Output errors."""
    if not relay_ids:
        return []
    norm_path = str(pathname or "").strip().rstrip("/") or "/"
    if norm_path != "/backtest" or not isinstance(command, dict) or command.get("target_route") != "/backtest":
        return [no_update for _ in relay_ids]
    return [command for _ in relay_ids]


@app.callback(
    Output("bt-main-tabs", "active_tab"),
    Input({"type": "bt-cmd-relay", "index": "main"}, "data"),
    State("url", "pathname"),
    prevent_initial_call=True,
)
def apply_backtest_tab_command(command, pathname):
    """Switch /backtest sub-tab when a typed Copilot page command targets /backtest."""
    norm_path = str(pathname or "").strip().rstrip("/") or "/"
    if norm_path != "/backtest" or not isinstance(command, dict):
        return dash.no_update
    if command.get("target_route") != "/backtest":
        return dash.no_update
    subtab = command.get("subtab")
    if subtab in {"bt-tab-single", "bt-tab-matrix", "bt-tab-robustness"}:
        return subtab
    return dash.no_update


@app.callback(
    Output("bt-matrix-lazy-host", "children"),
    Input("bt-main-tabs", "active_tab"),
    State("bt-matrix-lazy-host", "children"),
    State("copilot-page-command", "data"),
)
def _lazy_mount_strategy_matrix(active_tab, existing_children, page_command=None):
    if active_tab != "bt-tab-matrix" or existing_children:
        return dash.no_update
    return _render_strategy_matrix_panel(initial_command=page_command)


@app.callback(
    [
        Output('bt-symbol', 'value', allow_duplicate=True),
        Output('bt-start', 'value'),
        Output('bt-end', 'value'),
        Output('bt-strategy', 'value', allow_duplicate=True),
        Output('bt-mode', 'value', allow_duplicate=True),
        Output('bt-capital', 'value'),
        Output('bt-comm', 'value'),
        Output('bt-roll-mode', 'value'),
        Output('bt-roll-value', 'value'),
        Output('bt-run-btn', 'n_clicks'),
        Output('bt-last-cmd-id', 'data'),
    ],
    Input({"type": "bt-cmd-relay", "index": "main"}, "data"),
    [State('url', 'pathname'), State('bt-last-cmd-id', 'data'), State('bt-run-btn', 'n_clicks')],
    prevent_initial_call="initial_duplicate",
)
def apply_single_backtest_command(command, pathname, last_cmd_id, current_clicks):
    """Hydrate Single Strategy /backtest controls from a typed Copilot command and optionally auto-run."""
    norm_path = str(pathname or "").strip().rstrip("/") or "/"
    if (
        norm_path != "/backtest"
        or not isinstance(command, dict)
        or command.get("target_route") != "/backtest"
        or command.get("subtab") != "bt-tab-single"
    ):
        return (dash.no_update,) * 11
    cmd_id = command.get("command_id")
    if cmd_id and cmd_id == last_cmd_id:
        return (dash.no_update,) * 11

    p = command.get("params") if isinstance(command.get("params"), dict) else {}
    next_clicks = (int(current_clicks or 0) + 1) if command.get("auto_run", True) else dash.no_update
    return (
        p.get("symbol") if p.get("symbol") is not None else dash.no_update,
        p.get("start_date") if p.get("start_date") is not None else dash.no_update,
        p.get("end_date") if p.get("end_date") is not None else dash.no_update,
        p.get("strategy") if p.get("strategy") is not None else dash.no_update,
        p.get("mode") if p.get("mode") is not None else dash.no_update,
        p.get("initial_capital") if p.get("initial_capital") is not None else dash.no_update,
        p.get("commission_bps") if p.get("commission_bps") is not None else dash.no_update,
        p.get("roll_mode") if p.get("roll_mode") is not None else dash.no_update,
        p.get("roll_value_bps") if "roll_value_bps" in p else dash.no_update,
        next_clicks,
        cmd_id,
    )


@app.callback(
    Output("copilot-page-context", "data", allow_duplicate=True),
    Input("bt-tearsheet-store", "data"),
    [State("bt-symbol", "value"), State("bt-strategy", "value"), State("bt-start", "value"), State("bt-end", "value")],
    prevent_initial_call=True,
)
def _publish_single_backtest_context(tearsheet, symbol, strategy, start_d, end_d):
    """Publish a compact read-only snapshot of the latest Single Backtest result to Copilot context."""
    if not isinstance(tearsheet, dict):
        return dash.no_update
    metrics = tearsheet.get("metrics") if isinstance(tearsheet.get("metrics"), dict) else {}
    sharpe = metrics.get("sharpe_ratio")
    tot_ret = metrics.get("total_return")
    summary = f"{strategy} on {symbol} ({start_d} to {end_d}) Sharpe={sharpe} TotalRet={tot_ret}"
    return {
        "route": "/backtest",
        "subtab": "bt-tab-single",
        "summary": summary,
        "params": {"symbol": symbol, "strategy": strategy, "start_date": start_d, "end_date": end_d},
    }

layout = _build_backtest_layout()

@app.callback(
    Output('bt-prefill-context', 'children'),
    Input('url', 'search')
)
def update_backtest_prefill_context(search):
    return render_backtest_prefill_context(search)

@app.callback(
    [Output('bt-symbol', 'value'), Output('bt-strategy', 'value'), Output('bt-mode', 'value')],
    Input('url', 'search')
)
def apply_backtest_prefill(search):
    values = parse_backtest_prefill(search)
    if not values:
        return (dash.no_update, dash.no_update, dash.no_update)
    return (
        values.get('symbol') or dash.no_update,
        values.get('strategy') or dash.no_update,
        values.get('mode') or dash.no_update
    )


@app.callback(
    Output('bt-roll-value', 'disabled'),
    Input('bt-roll-mode', 'value'),
)
def toggle_backtest_manual_roll_value(mode):
    return mode not in {'manual_annualized_bps', 'manual_daily_bps'}

@app.callback(
    Output('bt-dynamic-params', 'children'),
    Input('bt-strategy', 'value'),
    Input('url', 'search'),
    State('copilot-page-command', 'data'),
)
def render_params(strategy, search=None, page_command=None):
    prefill = parse_backtest_prefill(search)
    prefill_params = dict(prefill.get('params', {})) if prefill.get('strategy') in {strategy, ''} else {}
    if (
        isinstance(page_command, dict)
        and page_command.get("target_route") == "/backtest"
        and page_command.get("subtab") == "bt-tab-single"
    ):
        cmd_p = page_command.get("params") or {}
        if cmd_p.get("strategy") in {strategy, "", None} and isinstance(cmd_p.get("strategy_params"), dict):
            prefill_params.update(cmd_p["strategy_params"])

    def param_value(name, default, display_scale=1.0):
        value = prefill_params.get(name, default)
        try:
            return float(value) * display_scale
        except (TypeError, ValueError):
            return default

    def param_text(name, default):
        value = prefill_params.get(name, default)
        return value if value not in (None, '') else default

    if strategy == 'fx_opt_straddle':
        return html.Div([
            dbc.Alert('FX Gamma Template: Simulates Option Straddles with Theta harvest & Delta-Hedging at configurable frequencies.', color='secondary', className='py-2 px-3 small mb-2'),
            html.Label('Option Tenor (1W, 2W, 1M, 3M, 6M, 1Y, or N Days)'),
            dcc.Dropdown(
                id={'type': 'bt-param-str', 'name': 'tenor'},
                options=[{'label': x, 'value': x} for x in ['1W', '2W', '1M', '3M', '6M', '1Y', '10D', '45D']],
                value=param_text('tenor', '1W'),
                clearable=False,
                className='text-light mb-2'
            ),
            html.Label('Delta Target'),
            dcc.Dropdown(
                id={'type': 'bt-param-str', 'name': 'target_delta'},
                options=[
                    {'label': '25 Delta (0.25)', 'value': '0.25'},
                    {'label': 'ATM 50 Delta (0.50)', 'value': '0.50'},
                    {'label': '10 Delta (0.10)', 'value': '0.10'},
                    {'label': '35 Delta (0.35)', 'value': '0.35'}
                ],
                value=param_text('target_delta', '0.25'),
                clearable=False,
                className='text-light mb-2'
            ),
            html.Label('Delta Hedging Frequency / Policy'),
            dcc.Dropdown(
                id={'type': 'bt-param-str', 'name': 'hedge_freq'},
                options=[
                    {'label': 'Daily at Tokyo Fix (09:55 JST / 14:00 KST)', 'value': 'daily_tokyo_fix'},
                    {'label': '4-Hourly Intraday Slice (6x Daily)', 'value': '4h_intraday'},
                    {'label': '2-Hourly Intraday Slice (12x Daily)', 'value': '2h_intraday'},
                    {'label': '1-Hourly Intraday Slice (24x Daily)', 'value': '1h_intraday'},
                    {'label': 'Daily at London Fix (16:00 LDN)', 'value': 'daily_london_fix'},
                    {'label': 'Daily at NY Close (17:00 NY)', 'value': 'daily_ny_close'},
                    {'label': 'No Delta Hedge (Unhedged Short Gamma)', 'value': 'no_hedge'}
                ],
                value=param_text('hedge_freq', 'daily_tokyo_fix'),
                clearable=False,
                className='text-light mb-2'
            ),
            html.Label('Roll Assumption / Frequency'),
            dcc.Dropdown(
                id={'type': 'bt-param-str', 'name': 'roll_policy'},
                options=[
                    {'label': 'Weekly on Friday (Roll Every Friday)', 'value': 'weekly_friday'},
                    {'label': 'Hold to Expiration (Roll on Expiry Day)', 'value': 'hold_to_expiry'},
                    {'label': 'Constant Maturity (Daily Rebalance)', 'value': 'constant_maturity'}
                ],
                value=param_text('roll_policy', 'weekly_friday'),
                clearable=False,
                className='text-light mb-2'
            ),
            html.Label('Position Direction (Gamma Profile)'),
            dcc.RadioItems(
                id={'type': 'bt-param-str', 'name': 'direction'},
                options=[
                    {'label': ' Short Straddle (Sell Vol / Harvest Theta)', 'value': 'short'},
                    {'label': ' Long Straddle (Buy Vol / Long Gamma)', 'value': 'long'}
                ],
                value=param_text('direction', 'short'),
                className='mb-2',
                inputStyle={'margin-right': '5px'}
            ),
            html.Label('Delta Hedge Instrument / Futures Lot Sizing'),
            dcc.Dropdown(
                id={'type': 'bt-param-str', 'name': 'hedge_lot_mode'},
                options=[
                    {'label': '⚡ OTC Broken Amount / Spot (Continuous Exact Delta)', 'value': 'otc_exact'},
                    {'label': '🏛️ CME Standard FX Futures ($100,000 Notional Lot)', 'value': 'cme_std_100k'},
                    {'label': '🔬 CME Micro FX Futures ($10,000 Notional Lot)', 'value': 'cme_micro_10k'},
                    {'label': '🇰🇷 CME KRW/USD Futures (25,000,000 KRW Lot)', 'value': 'cme_krw_25m'}
                ],
                value=param_text('hedge_lot_mode', 'otc_exact'),
                clearable=False,
                className='text-light mb-2'
            )
        ])
    elif strategy == 'sma_crossover':
        return html.Div([
            _bt_lbl("fast-period", "Fast SMA Period"),
            dbc.Input(id={'type': 'bt-param', 'name': 'fast_period'}, type='number', value=param_value('fast_period', 10), size='sm'),
            _bt_lbl("slow-period", "Slow SMA Period", extra_class='mt-2'),
            dbc.Input(id={'type': 'bt-param', 'name': 'slow_period'}, type='number', value=param_value('slow_period', 20), size='sm')
        ])
    elif strategy == 'rsi_oscillator':
        return html.Div([
            _bt_lbl("rsi-period", "RSI Lookback Period"),
            dbc.Input(id={'type': 'bt-param', 'name': 'rsi_period'}, type='number', value=param_value('rsi_period', 14), size='sm'),
            _bt_lbl("upper-bound", "Overbought Threshold", extra_class='mt-2'),
            dbc.Input(id={'type': 'bt-param', 'name': 'upper_bound'}, type='number', value=param_value('upper_bound', 70), size='sm'),
            _bt_lbl("lower-bound", "Oversold Threshold", extra_class='mt-2'),
            dbc.Input(id={'type': 'bt-param', 'name': 'lower_bound'}, type='number', value=param_value('lower_bound', 30), size='sm')
        ])
    elif strategy == 'momentum':
        return html.Div([
            _bt_lbl("mom-period", "Momentum Lookback Period"),
            dbc.Input(id={'type': 'bt-param', 'name': 'mom_period'}, type='number', value=param_value('mom_period', 10), size='sm'),
            _bt_lbl("mom-threshold", "Momentum Threshold (%)", extra_class='mt-2'),
            dbc.Input(id={'type': 'bt-param', 'name': 'threshold'}, type='number', value=param_value('threshold', 0.2, display_scale=100.0), step=0.1, size='sm')
        ])
    elif strategy == 'mean_reversion':
        return html.Div([
            _bt_lbl("bb-period", "Bollinger Band Period"),
            dbc.Input(id={'type': 'bt-param', 'name': 'bb_period'}, type='number', value=param_value('bb_period', 20), size='sm'),
            _bt_lbl("bb-std", "Band Width (Std Dev)", extra_class='mt-2'),
            dbc.Input(id={'type': 'bt-param', 'name': 'bb_std'}, type='number', value=param_value('bb_std', 2.0), step=0.1, size='sm')
        ])
    elif strategy == 'breakout':
        return html.Div([
            _bt_lbl("brk-lookback", "Channel Lookback Period"),
            dbc.Input(id={'type': 'bt-param', 'name': 'lookback'}, type='number', value=param_value('lookback', 20), size='sm')
        ])
    elif strategy == 'krw_flow':
        return html.Div([
            _bt_lbl("krw-method", "Residual Engine"),
            dcc.Dropdown(id={'type': 'bt-param-str', 'name': 'method'}, options=[{'label': x, 'value': x} for x in ['ridge', 'pca', 'kalman']], value=param_text('method', 'ridge'), className='text-light mb-2'),
            _bt_lbl("rolling-window", "Beta Rolling Window"),
            dbc.Input(id={'type': 'bt-param', 'name': 'rolling_window'}, type='number', value=param_value('rolling_window', 60), size='sm'),
            _bt_lbl("z-window", "Z-Score Window", extra_class='mt-2'),
            dbc.Input(id={'type': 'bt-param', 'name': 'z_window'}, type='number', value=param_value('z_window', 21), size='sm')
        ])
    elif strategy == 'vol_risk':
        return html.Div([
            _bt_lbl("rv-window", "Realized Vol Window"),
            dbc.Input(id={'type': 'bt-param', 'name': 'rv_window'}, type='number', value=param_value('rv_window', 20), size='sm'),
            _bt_lbl("z-threshold", "Z-Score Entry Threshold", extra_class='mt-2'),
            dbc.Input(id={'type': 'bt-param', 'name': 'z_threshold'}, type='number', value=param_value('z_threshold', 1.5), step=0.1, size='sm')
        ])
    elif strategy == 'global_rates_pca':
        return html.Div([
            _bt_lbl("rolling-window", "Rolling Window"),
            dbc.Input(id={'type': 'bt-param', 'name': 'rolling_window'}, type='number', value=param_value('rolling_window', 120), size='sm'),
            _bt_lbl("var-threshold", "Variance Threshold", extra_class='mt-2'),
            dbc.Input(id={'type': 'bt-param', 'name': 'variance_threshold'}, type='number', value=param_value('variance_threshold', 0.95), step=0.01, size='sm'),
            _bt_lbl("z-window", "Z-Score Window", extra_class='mt-2'),
            dbc.Input(id={'type': 'bt-param', 'name': 'z_window'}, type='number', value=param_value('z_window', 60), size='sm'),
            _bt_lbl("dv01-ratio", "DV01 Neutral Ratio (Leg 1 : Leg 2)", extra_class='mt-2'),
            dbc.Input(id={'type': 'bt-param', 'name': 'dv01_ratio'}, type='number', value=param_value('dv01_ratio', 4.2), step=0.1, size='sm'),
        ])
    elif strategy == 'cross_fx_vecm':
        return html.Div([
            _bt_lbl("vecm-window", "Cointegration Lookback Window"),
            dbc.Input(id={'type': 'bt-param', 'name': 'window'}, type='number', value=param_value('window', 90), size='sm'),
            _bt_lbl("z-threshold", "Z-Score Threshold", extra_class='mt-2'),
            dbc.Input(id={'type': 'bt-param', 'name': 'z_threshold'}, type='number', value=param_value('z_threshold', 2.0), step=0.1, size='sm'),
            _bt_lbl("leg-weight", "Primary Leg Weight (%)", extra_class='mt-2'),
            dbc.Input(id={'type': 'bt-param', 'name': 'leg1_weight'}, type='number', value=param_value('leg1_weight', 50), min=0, max=100, size='sm'),
            _bt_lbl("leg2", "Hedge Leg (Leg 2)", extra_class='mt-2'),
            dcc.Dropdown(
                id={'type': 'bt-param-str', 'name': 'leg2'},
                options=[{'label': s, 'value': s} for s in available_symbols],
                value=param_text('leg2', 'USDJPY Curncy' if 'USDJPY Curncy' in available_symbols else ('USDTWD Curncy' if 'USDTWD Curncy' in available_symbols else available_symbols[0])),
                className='text-light mb-2'
            ),
            param_label("Hedge Leg Weight (%)", _BT_HINTS["leg-weight"], "bt-tip-leg2-weight", extra_class='mt-2'),
            dbc.Input(id={'type': 'bt-param', 'name': 'leg2_weight'}, type='number', value=param_value('leg2_weight', 50), min=0, max=100, size='sm'),
        ])
    return html.Div()

# Basket Management Callbacks
@app.callback(
    [Output('bt-comparison-basket', 'data'), Output('bt-basket-display', 'children')],
    [Input('bt-add-basket-btn', 'n_clicks'), Input('bt-quick-freq-compare-btn', 'n_clicks'), Input('bt-clear-basket-btn', 'n_clicks')],
    [State('bt-comparison-basket', 'data'),
     State('bt-symbol', 'value'), State('bt-start', 'value'), State('bt-end', 'value'),
     State('bt-strategy', 'value'), State('bt-mode', 'value'), State('bt-capital', 'value'), State('bt-comm', 'value'),
     State('bt-roll-mode', 'value'), State('bt-roll-value', 'value'),
     State({'type': 'bt-param', 'name': ALL}, 'value'), State({'type': 'bt-param', 'name': ALL}, 'id'),
     State({'type': 'bt-param-str', 'name': ALL}, 'value'), State({'type': 'bt-param-str', 'name': ALL}, 'id')],
    prevent_initial_call=False
)
def manage_basket(add_clicks, quick_freq_clicks, clear_clicks, basket_data, symbol, start_d, end_d, strat, mode, cap, comm, roll_mode, roll_value, p_vals, p_ids, ps_vals, ps_ids):
    ctx = dash.callback_context
    trigger = ctx.triggered[0]['prop_id'].split('.')[0] if ctx.triggered else ''
    basket = list(basket_data or [])
    
    if trigger == 'bt-clear-basket-btn':
        basket = []
    elif trigger == 'bt-quick-freq-compare-btn' and quick_freq_clicks:
        # Pre-populate basket with full matrix of hedging frequencies for current tenor/delta
        params_base = {}
        if p_vals and p_ids:
            for val, id_dict in zip(p_vals, p_ids):
                v = float(val) if val is not None else 0.0
                params_base[id_dict['name']] = int(v) if v.is_integer() else v
        if ps_vals and ps_ids:
            for val, id_dict in zip(ps_vals, ps_ids):
                params_base[id_dict['name']] = val
                
        tenor = params_base.get('tenor', '1W')
        delta_val = float(params_base.get('target_delta', 0.25))
        roll = params_base.get('roll_policy', 'weekly_friday')
        dir_val = params_base.get('direction', 'short')
        
        freq_list = [
            ('daily_tokyo_fix', 'Tokyo Fix (Daily)'),
            ('4h_intraday', '4-Hourly Intraday'),
            ('2h_intraday', '2-Hourly Intraday'),
            ('1h_intraday', '1-Hourly Intraday'),
            ('daily_london_fix', 'London Fix (Daily)'),
            ('daily_ny_close', 'NY Close (Daily)'),
            ('no_hedge', 'Unhedged (Pure Vol)')
        ]
        
        basket = []
        for f_key, f_name in freq_list:
            p = dict(params_base)
            p['tenor'] = tenor
            p['target_delta'] = str(delta_val)
            p['roll_policy'] = roll
            p['direction'] = dir_val
            p['hedge_freq'] = f_key
            label = f"{tenor} {delta_val*100:.0f}D Straddle ({f_name})"
            basket.append({
            'id': f"strat_{len(basket)+1}",
                'label': label,
                'symbol': symbol,
                'start_date': start_d,
                'end_date': end_d,
                'strategy_name': 'fx_opt_straddle',
                'mode': mode,
                'capital': float(cap or 100000),
                'comm_bps': float(comm or 2.0),
                'roll_mode': roll_mode or 'none',
                'roll_value_bps': roll_value,
                'params': p
            })
            
    elif trigger == 'bt-add-basket-btn' and add_clicks:
        params = {}
        if p_vals and p_ids:
            for val, id_dict in zip(p_vals, p_ids):
                v = float(val) if val is not None else 0.0
                params[id_dict['name']] = int(v) if v.is_integer() else v
        if ps_vals and ps_ids:
            for val, id_dict in zip(ps_vals, ps_ids):
                params[id_dict['name']] = val
                
        # Create readable strategy label
        if strat == 'fx_opt_straddle':
            label = f"Strat {len(basket)+1}: {params.get('tenor', '1W')} {float(params.get('target_delta', 0.25))*100:.0f}D Straddle ({params.get('hedge_freq', 'tokyo_fix')}, {params.get('roll_policy', 'weekly')})"
        else:
            label = f"Strat {len(basket)+1}: {strat} ({symbol})"
            
        basket.append({
            'id': f"strat_{len(basket)+1}",
            'label': label,
            'symbol': symbol,
            'start_date': start_d,
            'end_date': end_d,
            'strategy_name': strat,
            'mode': mode,
            'capital': float(cap or 100000),
            'comm_bps': float(comm or 2.0),
            'roll_mode': roll_mode or 'none',
            'roll_value_bps': roll_value,
            'params': params
        })
        
    if not basket:
        display = html.P('No strategies in comparison basket. Configure a strategy below and click ➕ Add Strategy to Basket or ⚡ Compare All Frequencies.', className='text-muted small mb-0')
    else:
        badges = []
        for s in basket:
            badges.append(
                dbc.Badge(
                    f"{s['label']}",
                    color="info",
                    className="me-2 mb-1 p-2",
                    style={"fontSize": "0.9rem"}
                )
            )
        display = html.Div([
            html.Div(badges, className="mb-2"),
            html.Small(f"Total: {len(basket)} strategies queued for comparison. Click '🚀 Run Multi-Strategy Comparison' to execute.", className="text-light")
        ])
        
    return basket, display


def build_option_multi_leg_views(strat_inst):
    """Build multi-leg roll cycles blotter and daily delta-hedge position log for option straddles."""
    views = []
    if not hasattr(strat_inst, 'roll_ledger') or strat_inst.roll_ledger is None:
        return views

    if not strat_inst.roll_ledger.empty:
        roll_df = strat_inst.roll_ledger.copy()
        roll_table = create_ag_grid(
            roll_df,
            title='Option Straddle Roll Cycles',
            height=340,
            page_size=8,
            floating_filter=True,
            pnl_cols=tuple(c for c in ('Net Cycle PnL ($)', 'Return (%)') if c in roll_df.columns),
            csv_filename='straddle_roll_ledger.csv',
        )
        views.append(dbc.Card([
            dbc.CardHeader(html.H5('⚡ Option Straddle Roll Cycles & Multi-Leg Blotter', className='mb-0 text-info')),
            dbc.CardBody([
                html.P('Discrete option roll cycles with locked strikes, entry/exit spot, option premium PnL, and delta-hedge PnL.', className='small text-muted mb-2'),
                roll_table
            ])
        ], className='mb-4 bg-dark border-info shadow-sm'))

    if hasattr(strat_inst, 'daily_position_ledger') and strat_inst.daily_position_ledger is not None and not strat_inst.daily_position_ledger.empty:
        daily_df = strat_inst.daily_position_ledger.copy()
        daily_table = create_ag_grid(
            daily_df,
            title='Daily Option Delta & Hedge Position Log',
            height=360,
            page_size=10,
            floating_filter=True,
            pnl_cols=tuple(c for c in ('Total Daily PnL ($)',) if c in daily_df.columns),
            csv_filename='straddle_daily_position_ledger.csv',
        )
        views.append(dbc.Card([
            dbc.CardHeader(html.H5('📊 Daily Option Delta & Futures Hedge Position Log', className='mb-0 text-warning')),
            dbc.CardBody([
                html.P('Daily tracking of straddle delta drift, futures contracts held, unhedged residual delta, and separate option vs hedge daily PnL.', className='small text-muted mb-2'),
                daily_table
            ])
        ], className='mb-4 bg-dark border-warning shadow-sm'))

    return views

@app.callback(
    [Output('bt-main-content', 'children'), Output('bt-tearsheet-store', 'data')],
    [Input('bt-run-btn', 'n_clicks'), Input('bt-run-compare-btn', 'n_clicks')],
    [State('bt-comparison-basket', 'data'),
     State('bt-symbol', 'value'), State('bt-start', 'value'), State('bt-end', 'value'),
     State('bt-strategy', 'value'), State('bt-mode', 'value'), State('bt-capital', 'value'), State('bt-comm', 'value'),
     State('bt-roll-mode', 'value'), State('bt-roll-value', 'value'),
     State({'type': 'bt-param', 'name': ALL}, 'value'), State({'type': 'bt-param', 'name': ALL}, 'id'),
     State({'type': 'bt-param-str', 'name': ALL}, 'value'), State({'type': 'bt-param-str', 'name': ALL}, 'id'),
     State('bt-knowledge-cutoff', 'value'), State('bt-decision-clock', 'value')],
    prevent_initial_call=True
)
def run_backtest_or_comparison(single_clicks, compare_clicks, basket, symbol, start_d, end_d, strat, mode, cap, comm, roll_mode, roll_value, p_vals, p_ids, ps_vals, ps_ids, knowledge_cutoff=None, decision_clock='NY_CLOSE'):
    if not single_clicks and not compare_clicks:
        return dash.no_update, dash.no_update
    try:
        ctx = dash.callback_context
        trigger = ctx.triggered[0]['prop_id'].split('.')[0] if (ctx and ctx.triggered) else 'bt-run-btn'
    except Exception:
        trigger = 'bt-run-btn'
    
    if not HAS_BACKTEST:
        return dbc.Alert('Backtest engine unavailable.', color='danger'), dash.no_update
        
    # --- Mode 1: Multi-Strategy Comparison ---
    if trigger == 'bt-run-compare-btn':
        if not basket:
            return dbc.Alert('Comparison basket is empty! Add strategies to the basket first.', color='warning'), dash.no_update
            
        t_start = time.time()
        results_list = []
        comparison_errors = []
        
        for item in basket:
            try:
                sym = item['symbol']
                bt_data = BacktestData()
                bt_data.load_from_sql(_collect_backtest_symbols(sym, item.get('params')), item['start_date'], item['end_date'])
                strat_inst = create_strategy_with_adapters(item['strategy_name'], item['params'], bt_data=bt_data, symbol=sym)
                item_roll_spec = resolve_roll_spec(
                    item.get('roll_mode', 'none'),
                    item.get('roll_value_bps'),
                    sym,
                    item['start_date'],
                )
                res = run_backtest(
                    data=bt_data,
                    strategy=strat_inst,
                    initial_capital=item['capital'],
                    commission_rate=item['comm_bps'] / 10000.0,
                    slippage=0.0,
                    mode=item['mode'],
                    roll_spec=item_roll_spec,
                    verbose=False,
                )
                if res and res.performance_metrics:
                    results_list.append((item['label'], res, item))
            except Exception as e:
                comparison_errors.append(f"{item.get('label', 'Strategy')}: {e}")
                
        t_ms = int((time.time() - t_start) * 1000)
        if not results_list:
            detail = comparison_errors[0] if comparison_errors else 'No usable result was returned.'
            return dbc.Alert(f'Comparison execution failed for all queued strategies. {detail}', color='danger'), dash.no_update
            
        # Overlaid Multi-Strategy Performance Figure
        fig_compare = go.Figure()
        fig_dd = go.Figure()
        
        colors = ['#00d2ff', '#00ff88', '#ffaa00', '#ff007f', '#aa00ff', '#ffffff', '#ffff00', '#00e5ff']
        
        scorecard_rows = []
        
        for idx, (lbl, res, item) in enumerate(results_list):
            color = colors[idx % len(colors)]
            eq = res.equity_curve
            pm = res.performance_metrics
            
            # Cumulative return %
            cum_ret = ((eq / item['capital']) - 1.0) * 100.0
            fig_compare.add_trace(go.Scatter(
                x=cum_ret.index,
                y=cum_ret.values,
                mode='lines',
                name=lbl,
                line=dict(color=color, width=2.5)
            ))
            
            # Drawdown
            rolling_max = eq.cummax()
            dd = (eq - rolling_max) / rolling_max * 100.0
            fig_dd.add_trace(go.Scatter(
                x=dd.index,
                y=dd.values,
                mode='lines',
                name=lbl,
                line=dict(color=color, width=1.8)
            ))
            
            slip_res = compute_slippage_adjusted_pnl(res.pnl_vector, slippage_bps=2.5, borrow_rate_bps=150.0, initial_capital=item['capital'], slippage_already_applied=True)
            scorecard_rows.append({
                'Strategy / Variant': lbl,
                'Symbol': item['symbol'],
                'Total Return': f"{pm.total_return:+.2%}",
                'Ann. Return': f"{pm.annualized_return:+.2%}",
                'Gross Sharpe': f"{pm.sharpe_ratio:.2f}",
                'Slippage-Adjusted Net Sharpe': f"{slip_res['net_sharpe']:.2f}",
                'Annualized Turnover (%)': f"{slip_res['annualized_turnover_pct']:.1f}%",
                'Estimated Strategy Capacity ($M)': f"${slip_res['max_capacity_m']:.1f}M",
                'Max Drawdown': f"{pm.max_drawdown:.2%}",
                'Win Rate': f"{pm.win_rate:.1%}",
                'Trades': pm.total_trades,
                'Roll': item.get('roll_mode', 'none'),
            })
            
        fig_compare.update_layout(
            title=dict(text="Comparative Cumulative Return (%) across Frequency Variants", y=0.97, yanchor="top"),
            template="plotly_dark",
            plot_bgcolor="rgba(0,0,0,0)",
            paper_bgcolor="rgba(0,0,0,0)",
            xaxis_title="Date",
            yaxis_title="Return (%)",
            height=460,
            margin=dict(l=48, r=24, t=88, b=40),
            legend=dict(orientation="h", yanchor="bottom", y=1.06, xanchor="right", x=1)
        )
        
        fig_dd.update_layout(
            title=dict(text="Comparative Drawdowns (%) across Frequency Variants", y=0.96, yanchor="top"),
            template="plotly_dark",
            plot_bgcolor="rgba(0,0,0,0)",
            paper_bgcolor="rgba(0,0,0,0)",
            xaxis_title="Date",
            yaxis_title="Drawdown (%)",
            height=330,
            margin=dict(l=48, r=24, t=80, b=40),
            legend=dict(orientation="h", yanchor="bottom", y=1.06, xanchor="right", x=1)
        )
        
        score_df = pd.DataFrame(scorecard_rows)
        score_table = create_ag_grid(
            score_df,
            title='Strategy Comparison Scorecard',
            auto_height=len(score_df) <= 12,
            height=380,
            page_size=15,
            floating_filter=False,
            pin_left=('Strategy / Variant',) if 'Strategy / Variant' in score_df.columns else (),
            pnl_cols=tuple(c for c in score_df.columns if any(k in str(c).lower() for k in ('return', 'sharpe', 'pnl'))),
            csv_filename='strategy_comparison_scorecard.csv',
        )

        best_lbl, best_res, _ = max(
            results_list,
            key=lambda tup: float(getattr(tup[1].performance_metrics, 'sharpe_ratio', 0.0) or 0.0),
        )
        ret_cols = {
            f"s_{idx}": r.returns for idx, (_, r, _) in enumerate(results_list)
            if getattr(r, 'returns', None) is not None and len(r.returns) > 0
        }
        ret_panel = pd.DataFrame(ret_cols).dropna(how='all').fillna(0.0) if ret_cols else pd.DataFrame()
        comp_dsr = deflated_sharpe_ratio(best_res.returns, n_trials=max(1, len(results_list)))
        comp_pbo = (
            probability_of_backtest_overfitting(ret_panel)
            if len(ret_panel.columns) >= 2 and len(ret_panel) >= 8
            else None
        )
        validation_card = build_institutional_validation_card(comp_dsr, comp_pbo)
        tearsheet_payload = serialize_tearsheet_payload(
            returns=best_res.returns,
            equity_curve=best_res.equity_curve,
            metrics=best_res.performance_metrics.to_dict(),
            dsr_result=comp_dsr,
            pbo_result=comp_pbo,
            title=f"Multi-Strategy Comparison — Top: {best_lbl}",
        )
        
        return html.Div([
            dbc.Alert(f"✅ Multi-Strategy Comparison completed across {len(results_list)} strategies in {t_ms}ms.", color="success"),
            dbc.Alert(
                f"{len(comparison_errors)} basket item(s) were skipped. {comparison_errors[0]}",
                color='warning',
            ) if comparison_errors else html.Div(),
            validation_card,
            html.H4("📋 Comparative Performance Scorecard"),
            score_table,
            html.Hr(),
            dcc.Graph(figure=fig_compare),
            dcc.Graph(figure=fig_dd)
        ]), tearsheet_payload

    # --- Mode 2: Single Strategy Execution ---
    if isinstance(symbol, (list, tuple)) and symbol:
        symbol = symbol[0]
    symbol = str(symbol or 'USDKRW Curncy').strip()

    params = {}
    if p_vals and p_ids:
        for val, id_dict in zip(p_vals, p_ids):
            v = float(val) if val is not None else 0.0
            params[id_dict['name']] = int(v) if v.is_integer() else v
    if ps_vals and ps_ids:
        for val, id_dict in zip(ps_vals, ps_ids):
            params[id_dict['name']] = val
            
    try:
        t_start = time.time()
        kc_dt, dc_obj = _resolve_pit_args(knowledge_cutoff, decision_clock)
        bt_data = BacktestData()
        bt_data.load_from_sql(_collect_backtest_symbols(symbol, params), start_d, end_d, knowledge_cutoff=kc_dt, decision_clock=dc_obj)
        strat_inst = create_strategy_with_adapters(strat, params, bt_data=bt_data, symbol=symbol)
        selected_roll_spec = resolve_roll_spec(roll_mode, roll_value, symbol, start_d)
        res = run_backtest(
            data=bt_data,
            strategy=strat_inst,
            initial_capital=float(cap or 100000),
            commission_rate=float(comm or 2.0) / 10000.0,
            slippage=2.5 / 10000.0,
            mode=mode,
            roll_spec=selected_roll_spec,
            verbose=False,
        )
        t_ms = int((time.time() - t_start) * 1000)
        
        if res is None or res.performance_metrics is None:
            # Auto-Diagnostic on Failure
            diag_msg = "Engine failed. Check if roll/price data is available for the date range."
            return dbc.Alert(f'Backtest failure: {diag_msg}', color='danger'), dash.no_update
            
        pm = res.performance_metrics
        max_dd_dur = getattr(pm, 'max_drawdown_duration', 0) or 0
        slip_metrics = compute_slippage_adjusted_pnl(
            res.pnl_vector, slippage_bps=2.5, borrow_rate_bps=150.0,
            initial_capital=float(cap or 100000), slippage_already_applied=True,
        )
        gross_sharpe_val = slip_metrics['gross_sharpe'] if slip_metrics['gross_sharpe'] != 0.0 else (getattr(pm, 'sharpe_ratio', 0.0) or 0.0)
        sortino_val = getattr(pm, 'sortino_ratio', 0.0) or 0.0
        net_sharpe_val = float(getattr(pm, 'sharpe_ratio', 0.0) or 0.0)
        turnover_pct = slip_metrics['annualized_turnover_pct']
        capacity_m = slip_metrics['max_capacity_m']
        factor_attribution = compute_factor_attribution(res.returns)
        factor_attribution_card = _build_factor_attribution_card(factor_attribution)

        # Compute Rank IC (Spearman correlation between lagged position and next-day spot return)
        rank_ic = 0.0
        pv = res.pnl_vector if isinstance(res.pnl_vector, pd.DataFrame) else pd.DataFrame()
        if not pv.empty and {'position', 'mark'}.issubset(pv.columns):
            fwd_ret = pd.to_numeric(pv['mark'], errors='coerce').pct_change()
            lag_pos = pd.to_numeric(pv['position'], errors='coerce').shift(1)
            valid_ic = pd.DataFrame({'p': lag_pos, 'r': fwd_ret}).dropna()
            if len(valid_ic) >= 5 and valid_ic['p'].nunique() > 1 and valid_ic['r'].nunique() > 1:
                ic_val = valid_ic['p'].corr(valid_ic['r'], method='spearman')
                rank_ic = float(ic_val) if pd.notna(ic_val) else 0.0

        # Build 4-Way P&L Attribution Summary from real pnl_vector
        spot_sum = float(pv['daily_spot_pnl'].sum()) if 'daily_spot_pnl' in pv else 0.0
        roll_sum = float(pv['daily_roll_pnl'].sum()) if 'daily_roll_pnl' in pv else 0.0
        cost_sum = float(pv['daily_transaction_cost'].sum()) if 'daily_transaction_cost' in pv else 0.0
        resid_sum = float(pv['daily_residual_pnl'].sum()) if 'daily_residual_pnl' in pv else 0.0
        tot_sum = float(pv['daily_total_pnl'].sum()) if 'daily_total_pnl' in pv else (spot_sum + roll_sum + cost_sum + resid_sum)
        denom_pnl = abs(tot_sum) if abs(tot_sum) > 1e-6 else max(1.0, float(cap or 100000))
        attr_rows = [
            {'Component': 'Spot / Strategy Alpha', 'P&L ($)': f"${spot_sum:+,.2f}", 'Share of |Net|': f"{spot_sum / denom_pnl:+.1%}"},
            {'Component': 'Carry / Roll', 'P&L ($)': f"${roll_sum:+,.2f}", 'Share of |Net|': f"{roll_sum / denom_pnl:+.1%}"},
            {'Component': 'Transaction Costs & Slippage', 'P&L ($)': f"${cost_sum:+,.2f}", 'Share of |Net|': f"{cost_sum / denom_pnl:+.1%}"},
            {'Component': 'Residual / Convexity', 'P&L ($)': f"${resid_sum:+,.2f}", 'Share of |Net|': f"{resid_sum / denom_pnl:+.1%}"},
            {'Component': 'Net Total Realized P&L', 'P&L ($)': f"${tot_sum:+,.2f}", 'Share of |Net|': f"{tot_sum / denom_pnl:+.1%}"},
        ]
        attr_card = dbc.Card([
            dbc.CardHeader(html.H5('📊 Multi-Leg Realized P&L Attribution Breakdown', className='mb-0 text-info')),
            dbc.CardBody([
                build_multileg_attribution_waterfall(pv),
                create_ag_grid(
                    attr_rows,
                    title='4-Way Realized P&L Attribution',
                    auto_height=True,
                    pagination=False,
                    floating_filter=False,
                    pnl_cols=('P&L ($)', 'Share of |Net|'),
                    csv_filename='pnl_attribution_4way.csv',
                ),
            ]),
        ], className='mb-4 bg-dark border-info shadow-sm')

        dsr_res = deflated_sharpe_ratio(res.returns, n_trials=1)
        boot_res = bootstrap_performance_ci(res.returns, method='stationary', n_bootstrap=250, seed=42)
        promo_dec = evaluate_strategy_promotion(
            data_status=getattr(res, 'data_status', 'VALID'),
            grading=int(getattr(res, 'data_grading', 1) or 1),
            n_obs=len(res.returns.dropna()) if res.returns is not None else 0,
            sharpe=float(pm.sharpe_ratio),
            dsr=float(dsr_res.get('dsr', 0.0)),
            bootstrap_p_value=float(boot_res['p_value']) if boot_res.get('data_status') == 'VALID' else None,
        ).model_dump()
        validation_card = build_institutional_validation_card(
            dsr_res, bootstrap_result=boot_res,
            data_grading=int(getattr(res, 'data_grading', 1) or 1),
            data_status=str(getattr(res, 'data_status', 'VALID') or 'VALID'),
            knowledge_cutoff=knowledge_cutoff,
            decision_clock=decision_clock,
            snapshot_ids=list(getattr(res, 'data_snapshot_ids', []) or []),
            pit_warnings=list(getattr(res, 'pit_warnings', []) or []),
            promotion_decision=promo_dec,
        )
        tearsheet_payload = serialize_tearsheet_payload(
            returns=res.returns,
            equity_curve=res.equity_curve,
            metrics=pm.to_dict(),
            dsr_result=dsr_res,
            title=f"{symbol} — {strat} Institutional Tearsheet",
            bootstrap_result=boot_res,
            data_snapshot_ids=list(getattr(res, 'data_snapshot_ids', []) or []),
            data_grading=int(getattr(res, 'data_grading', 1) or 1),
            pit_warnings=list(getattr(res, 'pit_warnings', []) or []),
            promotion_decision=promo_dec,
            manifest=getattr(res, 'manifest', None),
        )

        metrics_row1 = dbc.Row([
            dbc.Col(dbc.Card(dbc.CardBody([html.H6('Total Return', className='card-subtitle text-muted'), html.H4(f'{pm.total_return:+.2%}', className='mb-0')]), className='h-100')),
            dbc.Col(dbc.Card(dbc.CardBody([html.H6('Ann. Return', className='card-subtitle text-muted'), html.H4(f'{pm.annualized_return:+.2%}', className='mb-0')]), className='h-100')),
            dbc.Col(dbc.Card(dbc.CardBody([html.H6('Gross Sharpe', className='card-subtitle text-muted'), html.H4(f'{gross_sharpe_val:.2f}', className='mb-0')]), className='h-100')),
            dbc.Col(dbc.Card(dbc.CardBody([html.H6('Sortino Ratio', className='card-subtitle text-muted'), html.H4(f'{sortino_val:.2f}', className='mb-0')]), className='h-100')),
            dbc.Col(dbc.Card(dbc.CardBody([html.H6('Net Sharpe (Slip.)', className='card-subtitle text-muted', title='Slippage-Adjusted Net Sharpe'), html.H4(f'{net_sharpe_val:.2f}', className='text-info mb-0')]), className='h-100')),
            dbc.Col(dbc.Card(dbc.CardBody([html.H6('Max Drawdown', className='card-subtitle text-muted'), html.H4(f'{pm.max_drawdown:.2%}', className='mb-0')]), className='h-100'))
        ], className='g-2 mb-3 align-items-stretch')
        
        metrics_row2 = dbc.Row([
            dbc.Col(dbc.Card(dbc.CardBody([html.H6('Win Rate', className='card-subtitle text-muted'), html.H4(f'{pm.win_rate:.1%}', className='mb-0')]), className='h-100')),
            dbc.Col(dbc.Card(dbc.CardBody([html.H6('Max DD Duration', className='card-subtitle text-muted'), html.H4(f'{max_dd_dur} days', className='mb-0')]), className='h-100')),
            dbc.Col(dbc.Card(dbc.CardBody([html.H6('Ann. Turnover', className='card-subtitle text-muted', title='Annualized Turnover (%)'), html.H4(f'{turnover_pct:.1f}%', className='mb-0')]), className='h-100')),
            dbc.Col(dbc.Card(dbc.CardBody([html.H6('Signal Rank IC', className='card-subtitle text-muted'), html.H4(f'{rank_ic:+.3f}', className='mb-0')]), className='h-100')),
            dbc.Col(dbc.Card(dbc.CardBody([html.H6('Est. Capacity', className='card-subtitle text-muted', title='Estimated Strategy Capacity ($M)'), html.H4(f'${capacity_m:.1f}M', className='text-success mb-0')]), className='h-100')),
            dbc.Col(dbc.Card(dbc.CardBody([html.H6('Status', className='card-subtitle text-muted'), html.H4('Success', className='text-success mb-0')]), className='h-100'))
        ], className='g-2 mb-3 align-items-stretch')
        
        visualizer = BacktestVisualizer(res)
        fig = visualizer.create_interactive_chart(title=f'{symbol} - Performance')
        if fig:
            fig.update_layout(
                template='plotly_dark',
                plot_bgcolor='rgba(0,0,0,0)',
                paper_bgcolor='rgba(0,0,0,0)',
                height=520,
                margin=dict(l=48, r=24, t=92, b=36),
                legend=dict(orientation='h', yanchor='bottom', y=1.08, xanchor='right', x=1),
            )
            plotly_chart_div = dcc.Graph(figure=fig)
        else:
            plotly_chart_div = dbc.Alert('Chart generation failed.', color='warning')

        tv_eq = _build_backtest_equity_tv_chart(res, symbol=str(symbol), strat=str(strat), initial_capital=float(cap or 100000))
        if tv_eq is not None:
            chart_div = dbc.Tabs(
                [
                    dbc.Tab(html.Div(tv_eq, className='pt-2'), label='TradingView Equity Curve (Canvas)', tab_id='bt-viz-tv'),
                    dbc.Tab(html.Div(plotly_chart_div, className='pt-2'), label='Plotly Multi-Panel Diagnostics', tab_id='bt-viz-plotly'),
                ],
                id='bt-viz-tabs',
                active_tab='bt-viz-tv',
                className='mb-3',
            )
        else:
            chart_div = plotly_chart_div
            
        ledger_table = build_trade_ledger_table(res, symbol=symbol, initial_capital=float(cap or 100000))
        pnl_vector_view = build_pnl_vector_view(res)
        option_views = build_option_multi_leg_views(strat_inst)
        return html.Div([
            dbc.Alert(f'Backtest completed in {t_ms}ms.', color='success'),
            metrics_row1,
            metrics_row2,
            validation_card,
            chart_div,
            attr_card,
            *option_views,
            factor_attribution_card,
            html.Hr(),
            html.H4('Daily P&L Vector & Attribution', className='mt-4 mb-2'),
            html.P('Daily marked P&L split into spot, roll, execution costs, and residual with explicit data status.', className='text-muted small'),
            pnl_vector_view,
            html.Hr(),
            html.H4('Trade Execution & Realized PnL Ledger', className='mt-4 mb-2'),
            html.P('Discrete round-trip trade executions, position sizing, entry/exit timestamps, and realized PnL breakdown.', className='text-muted small'),
            ledger_table
        ]), tearsheet_payload
    except Exception as e:
        logger.warning('Backtest execution failed on unified DAO inputs: %s', e)
        return dbc.Alert(f'Backtest execution failed on unified DAO inputs: {e}', color='danger'), dash.no_update


run_backtest_callback = run_backtest_or_comparison


@app.callback(
    Output('bt-tearsheet-download', 'data'),
    Input('bt-export-tearsheet-btn', 'n_clicks'),
    State('bt-tearsheet-store', 'data'),
    prevent_initial_call=True,
)
def export_backtest_html_tearsheet(n_clicks, tearsheet_payload):
    """Export the session-stored backtest run as a standalone institutional HTML tearsheet."""
    if not n_clicks or not isinstance(tearsheet_payload, dict):
        return dash.no_update
    returns = _deserialize_series(tearsheet_payload.get('returns'))
    if returns is None or returns.empty:
        return dash.no_update
    equity_curve = _deserialize_series(tearsheet_payload.get('equity_curve'))
    title = str(tearsheet_payload.get('title') or 'Pikachu Institutional Backtest Tearsheet')
    html_doc = export_html_tearsheet(
        returns=returns,
        equity_curve=equity_curve,
        metrics=tearsheet_payload.get('metrics'),
        dsr_result=tearsheet_payload.get('dsr_result'),
        pbo_result=tearsheet_payload.get('pbo_result'),
        title=title,
        bootstrap_result=tearsheet_payload.get('bootstrap_result'),
        data_snapshot_ids=tearsheet_payload.get('data_snapshot_ids'),
        data_grading=tearsheet_payload.get('data_grading'),
        promotion_decision=tearsheet_payload.get('promotion_decision'),
        pit_warnings=tearsheet_payload.get('pit_warnings'),
        manifest=tearsheet_payload.get('manifest'),
    )
    slug = re.sub(r'[^A-Za-z0-9_-]+', '_', title).strip('_')[:60] or 'pikachu_tearsheet'
    return dcc.send_string(html_doc, filename=f"{slug}.html")


_TEMPLATE_TO_STRATEGY = {
    'short_gamma_tokyo': 'vol_risk',
    'momentum': 'momentum',
    'tail_hedge': 'vol_risk',
    'fx_carry_canon': 'krw_flow',
    'seasonality_calendar': 'seasonality_calendar',
    'cross_fx_vecm': 'cross_fx_vecm',
    'global_rates_pca': 'global_rates_pca',
}


@app.callback(
    Output('bt-strategy', 'value', allow_duplicate=True),
    Input('bt-template', 'value'),
    prevent_initial_call=True,
)
def update_strategy_from_template(template_key):
    """Map institutional baseline template selection to canonical strategy key."""
    if not template_key:
        return no_update
    return _TEMPLATE_TO_STRATEGY.get(str(template_key), str(template_key))


def _build_pit_carry_frame(
    cdf: pd.DataFrame, dates: pd.DatetimeIndex, cutoff_date: date
) -> pd.DataFrame:
    """Build strictly causal daily FX carry panel (analysis_date <= cutoff_date, bounded ffill)."""
    if cdf is None or cdf.empty or not {'pair', 'analysis_date', 'carry_bps'}.issubset(cdf.columns):
        return pd.DataFrame(index=dates)
    work = cdf.copy()
    work['analysis_date'] = pd.to_datetime(work['analysis_date'], errors='coerce')
    work = work.dropna(subset=['analysis_date'])
    work = work[work['analysis_date'] <= pd.Timestamp(cutoff_date)]
    if work.empty:
        return pd.DataFrame(index=dates)
    work['pair'] = work['pair'].astype(str).str.upper().str.replace('/', '', regex=False)
    work['carry_bps'] = pd.to_numeric(work['carry_bps'], errors='coerce')
    piv = work.pivot_table(index='analysis_date', columns='pair', values='carry_bps', aggfunc='last').sort_index()
    return piv.reindex(dates).ffill(limit=5).fillna(0.0)


def _collect_backtest_symbols(symbol: str, params: dict | None = None) -> list[str]:
    """Return canonical symbol list for backtest data loading (including optional leg2)."""
    symbols = [str(symbol).strip()] if symbol else []
    leg2 = str((params or {}).get('leg2') or '').strip()
    if leg2 and leg2 not in symbols:
        symbols.append(leg2)
    return symbols


def _fetch_pit_sofr_series(
    dates: pd.DatetimeIndex, start_d: date, end_d: date, cutoff_utc: datetime
) -> pd.Series | None:
    """Fetch strictly PIT floating-leg benchmark rate (SOFRRATE Index, fallback FEDL01 Index)."""
    from src.data.access.types import AccessPolicy

    try:
        res = unified_dao.market.history(
            symbols=('SOFRRATE Index', 'FEDL01 Index'),
            start=start_d,
            end=end_d,
            fields=('close_price',),
            policy=AccessPolicy.BACKTEST,
            knowledge_cutoff=cutoff_utc,
        )
        df = getattr(res, 'data', None)
    except Exception:
        return None
    if df is None or df.empty:
        return None
    sofr = pd.to_numeric(df['SOFRRATE Index'], errors='coerce') if 'SOFRRATE Index' in df.columns else pd.Series(index=df.index, dtype=float)
    fedl = pd.to_numeric(df['FEDL01 Index'], errors='coerce') if 'FEDL01 Index' in df.columns else pd.Series(index=df.index, dtype=float)
    combined = sofr.combine_first(fedl).sort_index().dropna()
    if combined.empty:
        return None
    return combined.reindex(dates).ffill(limit=5).bfill(limit=5)


def _parse_iso_date_safe(val) -> date | None:
    """Parse an optional ISO date string/object safely without raising."""
    if not val:
        return None
    try:
        ts = pd.to_datetime(val, errors='coerce')
        return ts.date() if pd.notna(ts) else None
    except Exception:
        return None


def render_portfolio_backtest_output(
    trades=None, knowledge_cutoff=None, start_date=None, end_date=None, initial_capital=None
):
    """Render Multi-Asset Portfolio Backtest KPIs, real market-driven Taylor attribution, and monthly heatmap."""
    from datetime import timezone
    from src.data.access.types import AccessPolicy
    from src.analytics.engines.fx_carry_engine import FXCarryEngine

    active_trades = trades if isinstance(trades, list) and trades else DEFAULT_PB_TRADES
    symbols = tuple({str(t.get('symbol') or 'SPX Index') for t in active_trades if t.get('symbol')})
    end_req = _parse_iso_date_safe(end_date)
    kc_req = _parse_iso_date_safe(knowledge_cutoff)
    if end_req and kc_req:
        end_d = min(end_req, kc_req)
    else:
        end_d = end_req or kc_req or date.today()
    start_req = _parse_iso_date_safe(start_date)
    start_d = start_req if (start_req and start_req < end_d) else (end_d - timedelta(days=120))
    cutoff_utc = datetime(end_d.year, end_d.month, end_d.day, 23, 59, 59, tzinfo=timezone.utc)

    px_df = pd.DataFrame()
    try:
        res = unified_dao.market.history(
            symbols=symbols,
            start=start_d,
            end=end_d,
            fields=('close_price',),
            policy=AccessPolicy.BACKTEST,
            knowledge_cutoff=cutoff_utc,
        )
        if res is not None and res.data is not None and not res.data.empty:
            px_df = res.data.sort_index()
            if start_req is None:
                px_df = px_df.tail(65)
    except Exception:
        px_df = pd.DataFrame()

    raw_cdf = pd.DataFrame()
    try:
        raw_cdf = FXCarryEngine.fetch_fx_carry_data()
    except Exception:
        raw_cdf = pd.DataFrame()

    if px_df.empty:
        dates = pd.bdate_range(end=end_d, periods=2)
        n_obs = len(dates)
        spot_s = np.zeros(n_obs)
        carry_s = np.zeros(n_obs)
        shift_s = np.zeros(n_obs)
        roll_s = np.zeros(n_obs)
        slip_s = np.zeros(n_obs)
        resid_s = np.zeros(n_obs)
    else:
        dates = pd.to_datetime(px_df.index)
        n_obs = len(dates)
        carry_frame = _build_pit_carry_frame(raw_cdf, dates, end_d)
        has_swap = any(str(t.get('trade_type') or '').lower() in ('swap', 'irs') for t in active_trades)
        sofr_series = _fetch_pit_sofr_series(dates, start_d, end_d, cutoff_utc) if has_swap else None
        spot_s = np.zeros(n_obs)
        carry_s = np.zeros(n_obs)
        shift_s = np.zeros(n_obs)
        roll_s = np.zeros(n_obs)
        slip_s = np.zeros(n_obs)
        resid_s = np.zeros(n_obs)

        for t in active_trades:
            sym = str(t.get('symbol') or '')
            if sym not in px_df.columns:
                continue
            s = pd.to_numeric(px_df[sym], errors='coerce').ffill(limit=5)
            if s.dropna().shape[0] < 2:
                continue
            ret = s.pct_change(fill_method=None).fillna(0.0).to_numpy(dtype=float)
            diff_s = s.diff().fillna(0.0).to_numpy(dtype=float)
            first_valid = float(s.dropna().iloc[0])
            ttype = str(t.get('trade_type') or '').lower()
            direction = str(t.get('direction') or 'Long').lower()
            sign = -1.0 if ('short' in direction or 'rec' in direction) else 1.0
            notional = float(t.get('notional') or 10_000_000.0)

            if ttype == 'fx':
                pair = sym.replace(' Curncy', '').replace('/', '')[:6].upper()
                cbps_vec = carry_frame[pair].to_numpy(dtype=float) if pair in carry_frame.columns else np.zeros(n_obs)
                spot_s += sign * notional * ret
                carry_s += sign * notional * (cbps_vec / 10_000.0) / 252.0
                slip_s[0] -= abs(notional) * 0.00025
                slip_s[1:] -= abs(notional * ret[1:]) * 0.0001
            elif ttype in ('swap', 'irs'):
                tenor = float(t.get('tenor') or 10.0)
                mod_dur = min(9.5, tenor * 0.85)
                fixed_r = float(t.get('fixed_rate') or first_valid)
                s_vals = s.ffill(limit=5).fillna(first_valid).to_numpy(dtype=float)
                float_vals = sofr_series.to_numpy(dtype=float) if sofr_series is not None else s_vals
                shift_s += sign * notional * mod_dur * (diff_s / 100.0)
                carry_s += (fixed_r - float_vals) / 100.0 * (notional * (-sign)) / 252.0
                if sofr_series is not None:
                    annual_roll_ret = ((s_vals - float_vals) / max(tenor, 1.0)) * mod_dur / 100.0
                    roll_s += (-sign) * annual_roll_ret * notional / 252.0
                else:
                    roll_s += (-sign) * (s_vals * 0.025 / 100.0) * notional / 252.0
                slip_s[0] -= abs(notional) * 0.00015
            else:
                strike = float(t.get('strike') or first_valid)
                mult = float(t.get('multiplier') or 100.0)
                opt_notional = strike * mult
                delta = 0.55 * sign
                spot_s += delta * opt_notional * ret
                resid_s += 0.5 * opt_notional * 4.0 * (ret ** 2) - (opt_notional * 0.08 / 252.0) * sign
                slip_s[0] -= abs(opt_notional) * 0.0003

    daily_tot = spot_s + carry_s + shift_s + roll_s + slip_s + resid_s
    tot_pnl = float(np.sum(daily_tot))
    try:
        cap_val = float(initial_capital) if initial_capital is not None else 0.0
    except (TypeError, ValueError):
        cap_val = 0.0
    capital_base = cap_val if cap_val > 0 else 10_000_000.0
    daily_ret = daily_tot / capital_base
    ann_ret = (tot_pnl / capital_base) * (252.0 / max(1, n_obs)) * 100.0
    ret_std = float(np.std(daily_ret, ddof=1)) if n_obs > 1 else 0.0
    sharpe = float(np.mean(daily_ret) / ret_std * np.sqrt(252.0)) if ret_std > 1e-12 else 0.0
    cum_eq = capital_base + np.cumsum(daily_tot)
    peak_eq = np.maximum.accumulate(np.insert(cum_eq, 0, capital_base))[1:]
    max_dd_pct = float(np.min((cum_eq - peak_eq) / peak_eq) * 100.0) if n_obs > 0 else 0.0

    fig_attr = go.Figure()
    for name, vals, color in [
        ('Spot', spot_s, '#00d2ff'),
        ('Carry', carry_s, '#00e676'),
        ('Curve Shift', shift_s, '#ffd166'),
        ('Roll', roll_s, '#ff9f1c'),
        ('Slippage', slip_s, '#ff6b6b'),
        ('Residual', resid_s, '#b388ff'),
    ]:
        fig_attr.add_trace(go.Bar(x=dates, y=vals, name=name, marker_color=color))
    fig_attr.update_layout(
        barmode='relative',
        title=dict(text=f'Multi-Asset Realized P&L Attribution ({len(active_trades)} Positions on Canonical History)', y=0.97, yanchor='top'),
        template='plotly_dark',
        height=400,
        margin=dict(l=44, r=20, t=88, b=35),
        legend=dict(orientation='h', yanchor='bottom', y=1.06, xanchor='right', x=1),
    )

    # Monthly portfolio return heatmap (%) from real realized daily P&L
    m_df = pd.DataFrame({'ret': daily_ret * 100.0}, index=dates)
    m_df['ym'] = m_df.index.strftime('%Y-%m')
    monthly = m_df.groupby('ym')['ret'].sum().round(2)
    fig_heat = go.Figure(
        data=go.Heatmap(
            z=[monthly.to_numpy(dtype=float).tolist()],
            x=monthly.index.tolist(),
            y=['Portfolio'],
            colorscale='RdYlGn',
            text=[[f"{v:+.2f}%" for v in monthly.to_numpy(dtype=float)]],
            texttemplate="%{text}",
        )
    )
    fig_heat.update_layout(title='Monthly Portfolio Return Heatmap (%)', template='plotly_dark', height=240, margin=dict(l=60, r=20, t=45, b=30))

    kpis = dbc.Row([
        dbc.Col(dbc.Card(dbc.CardBody([html.Small('TOTAL PNL ($)', className='text-muted'), html.H5(f'${tot_pnl:+,.0f}', id='pb-kpi-total-pnl', className='mb-0')]), className='h-100'), md=3),
        dbc.Col(dbc.Card(dbc.CardBody([html.Small('ANN RETURN (%)', className='text-muted'), html.H5(f'{ann_ret:+.2f}%', id='pb-kpi-ann-ret', className='mb-0')]), className='h-100'), md=3),
        dbc.Col(dbc.Card(dbc.CardBody([html.Small('SHARPE RATIO', className='text-muted'), html.H5(f'{sharpe:.2f}', id='pb-kpi-sharpe', className='mb-0')]), className='h-100'), md=3),
        dbc.Col(dbc.Card(dbc.CardBody([html.Small('MAX DRAWDOWN', className='text-muted'), html.H5(f'{max_dd_pct:.2f}%', id='pb-kpi-max-dd', className='mb-0')]), className='h-100'), md=3),
    ], className='g-2 mb-3 align-items-stretch')

    return html.Div([
        kpis,
        dcc.Graph(id='pb-attribution-graph', figure=fig_attr),
        dcc.Graph(id='pb-heatmap-graph', figure=fig_heat),
    ])


@app.callback(
    Output('pb-output-container', 'children'),
    Input('pb-run-btn', 'n_clicks'),
    [
        State('pb-trades-store', 'data'),
        State('bt-start', 'value'),
        State('bt-end', 'value'),
        State('bt-capital', 'value'),
        State('bt-knowledge-cutoff', 'value'),
    ],
    prevent_initial_call=True,
)
def update_portfolio_backtest(n_clicks, trades, start_date=None, end_date=None, capital=None, knowledge_cutoff=None):
    return render_portfolio_backtest_output(
        trades=trades,
        knowledge_cutoff=knowledge_cutoff,
        start_date=start_date,
        end_date=end_date,
        initial_capital=capital,
    )


def _build_dnt_status_banner(res: dict, pair: str) -> dbc.Alert:
    status_str = str(res.get('status', 'VALID')).upper()
    vol_src = str(res.get('vol_source', 'causal_realized_vol'))
    engine_lbl = str(res.get('pricing_engine', 'Layer 2 FX/Exotics DNT'))
    ann_vol = res.get('annualized_vol')
    manifest = res.get('manifest')
    cfg_short = (getattr(manifest, 'config_hash', '') or '')[:12]
    pit_w = res.get('pit_warnings') or []
    color = 'danger' if status_str == 'UNAVAILABLE' else ('warning' if status_str == 'DEGRADED' or pit_w else 'info')
    vol_txt = f"{ann_vol:.2f}%" if isinstance(ann_vol, (int, float)) else "N/A"
    return dbc.Alert(
        [
            html.Strong(f"Layer 2 DNT Engine: {engine_lbl} "),
            dbc.Badge(status_str, color='success' if status_str == 'VALID' else color, className='me-2'),
            html.Span(f"Vol Source: {vol_src} ({vol_txt})"),
            html.Span(f" | Manifest: {cfg_short}", className='text-muted small ms-2') if cfg_short else html.Span(),
            html.Div(
                [
                    html.Small('For multi-structure FX exotics & smile Greek attribution, open ', className='text-muted'),
                    dcc.Link('FX Vol Lab -> Backtest', href='/fxvol?tab=tab-vol-backtest', className='small text-info'),
                ],
                className='mt-1',
            ),
        ],
        color=color,
        className='py-2 mb-3 small',
    )


def _build_dnt_figures(res: dict, pair: str) -> tuple[go.Figure, go.Figure]:
    """Build DNT knockout day histogram and corridor tunnel trajectory figures."""
    ko_dict = res.get('ko_days_by_corridor', {})
    first_ko = next((vals for vals in ko_dict.values() if vals), [])
    if first_ko:
        fig_hist = go.Figure(data=[go.Histogram(x=first_ko, nbinsx=10, name='Days to KO')])
    else:
        fig_hist = go.Figure()
        fig_hist.add_annotation(
            text='No knockouts observed across sample',
            xref='paper', yref='paper', x=0.5, y=0.5, showarrow=False,
            font=dict(color='#94a3b8', size=13),
        )
    fig_hist.update_layout(title='Knockout Day Distribution Histogram', template='plotly_dark', height=300)

    tdata = res.get('tunnel_data', {})
    fig_tunnel = go.Figure()
    if tdata:
        fig_tunnel.add_trace(go.Scatter(x=tdata.get('dates', []), y=tdata.get('spot', []), mode='lines', name='Spot'))
        fig_tunnel.add_trace(go.Scatter(x=tdata.get('dates', []), y=tdata.get('upper_barrier', []), mode='lines', name='Upper Barrier', line=dict(dash='dash', color='#ff5252')))
        fig_tunnel.add_trace(go.Scatter(x=tdata.get('dates', []), y=tdata.get('lower_barrier', []), mode='lines', name='Lower Barrier', line=dict(dash='dash', color='#00e676')))
    fig_tunnel.update_layout(title=f'{pair} DNT Corridor Tunnel Trajectory', template='plotly_dark', height=300)
    return fig_hist, fig_tunnel


def render_dnt_backtest_output(pair='AUDNZD Curncy', tenor_days=30, monitor_mode='intraday_hl'):
    """Run Layer 2 DNTBarrierBacktester and render survival matrix, KO histogram, and tunnel chart."""
    from src.backtest.dnt_barrier_backtester import DNTBarrierBacktester

    bt = DNTBarrierBacktester(
        symbol=pair or 'AUDNZD Curncy',
        tenor_days=int(tenor_days or 30),
        monitoring_mode=monitor_mode or 'intraday_hl',
    )
    res = bt.run()
    banner = _build_dnt_status_banner(res, pair or 'AUDNZD Curncy')
    mdf = res['matrix_df']
    if str(res.get('status', '')).upper() == 'UNAVAILABLE' or mdf.empty:
        return html.Div([banner, dbc.Alert(str(res.get('warning', 'DNT market data unavailable.')), color='danger')])

    table = create_ag_grid(
        mdf,
        id='dnt-matrix-datatable',
        title=f'{pair} DNT Barrier Matrix',
        auto_height=len(mdf) <= 12,
        height=380,
        pagination=False,
        floating_filter=False,
        csv_filename='dnt_barrier_matrix.csv',
    )
    fig_hist, fig_tunnel = _build_dnt_figures(res, pair or 'AUDNZD Curncy')
    return html.Div([
        banner,
        table,
        dbc.Row([
            dbc.Col(dcc.Graph(id='dnt-histogram-graph', figure=fig_hist), md=6),
            dbc.Col(dcc.Graph(id='dnt-tunnel-graph', figure=fig_tunnel), md=6),
        ], className='mt-3'),
    ])


@app.callback(
    Output('dnt-backtest-output', 'children'),
    Input('dnt-backtest-btn', 'n_clicks'),
    State('dnt-pair-select', 'value'),
    State('dnt-tenor-days', 'value'),
    State('dnt-monitor-mode', 'value'),
    prevent_initial_call=True,
)
def update_dnt_barrier_backtest(n_clicks, pair, tenor_days, monitor_mode):
    return render_dnt_backtest_output(pair=pair, tenor_days=tenor_days, monitor_mode=monitor_mode)


def _resolve_pit_args(knowledge_cutoff, decision_clock):
    from datetime import timezone
    from src.backtest.pit_clock import DecisionClock

    kc_dt = None
    if knowledge_cutoff:
        try:
            d = pd.to_datetime(knowledge_cutoff).date()
            kc_dt = datetime(d.year, d.month, d.day, 23, 59, 59, tzinfo=timezone.utc)
        except Exception:
            kc_dt = None
    dc_obj = None
    if decision_clock:
        try:
            dc_obj = DecisionClock.from_name(str(decision_clock))
        except Exception:
            dc_obj = None
    return kc_dt, dc_obj


def _load_bt_data_and_roll(
    symbol, start_d, end_d, roll_mode, roll_value, knowledge_cutoff=None, decision_clock=None
):
    sym = symbol[0] if isinstance(symbol, (list, tuple)) and symbol else symbol
    sym_str = str(sym or 'USDKRW Curncy').strip()
    kc_dt, dc_obj = _resolve_pit_args(knowledge_cutoff, decision_clock)
    bt_data = BacktestData()
    bt_data.load_from_sql([sym_str], start_d, end_d, knowledge_cutoff=kc_dt, decision_clock=dc_obj)
    roll_spec = resolve_roll_spec(roll_mode, roll_value, sym_str, start_d)
    return sym_str, bt_data, roll_spec


@app.callback(
    [
        Output('bt-sens-param-x', 'options'),
        Output('bt-sens-param-x', 'value'),
        Output('bt-sens-param-y', 'options'),
        Output('bt-sens-param-y', 'value'),
    ],
    Input('bt-strategy', 'value'),
    prevent_initial_call=True,
)
def sync_sensitivity_param_dropdowns(strategy):
    opts, px, py = get_strategy_param_options(strategy)
    y_opts = [{'label': '(None — 1D)', 'value': ''}] + opts
    return opts, px, y_opts, (py or '')


@app.callback(
    Output('bt-wf-output', 'children'),
    Input('bt-wf-run-btn', 'n_clicks'),
    [
        State('bt-wf-mode', 'value'), State('bt-wf-splits', 'value'),
        State('bt-wf-purge', 'value'), State('bt-wf-embargo', 'value'), State('bt-wf-grid', 'value'),
        State('bt-symbol', 'value'), State('bt-start', 'value'), State('bt-end', 'value'),
        State('bt-strategy', 'value'), State('bt-mode', 'value'), State('bt-capital', 'value'), State('bt-comm', 'value'),
        State('bt-roll-mode', 'value'), State('bt-roll-value', 'value'),
        State({'type': 'bt-param', 'name': ALL}, 'value'), State({'type': 'bt-param', 'name': ALL}, 'id'),
        State({'type': 'bt-param-str', 'name': ALL}, 'value'), State({'type': 'bt-param-str', 'name': ALL}, 'id'),
        State('bt-wf-nested', 'value'), State('bt-knowledge-cutoff', 'value'), State('bt-decision-clock', 'value'),
    ],
    prevent_initial_call=True,
)
def run_walk_forward_callback(
    n_clicks, wf_mode, n_splits, purge_gap, embargo_pct, grid_text,
    symbol, start_d, end_d, strat, mode, cap, comm, roll_mode, roll_value,
    p_vals, p_ids, ps_vals, ps_ids, wf_nested=None, knowledge_cutoff=None, decision_clock='NY_CLOSE',
):
    if not n_clicks:
        return dash.no_update
    if not HAS_BACKTEST:
        return render_unavailable_alert('Walk-Forward', 'Backtest engine unavailable.')
    try:
        base_params = extract_active_params(p_vals, p_ids, ps_vals, ps_ids)
        sym, bt_data, roll_spec = _load_bt_data_and_roll(symbol, start_d, end_d, roll_mode, roll_value, knowledge_cutoff, decision_clock)
        param_grid = parse_wf_grid_text(grid_text, strat, base_params)
        wf_res = run_walk_forward_backtest(
            data=bt_data, strategy_type=strat, param_grid=param_grid,
            wf_mode=wf_mode or 'expanding', n_splits=int(n_splits or 4),
            purge_gap=int(purge_gap or 5), embargo_pct=float(embargo_pct or 0.0) / 100.0,
            initial_capital=float(cap or 100000), commission_rate=float(comm or 2.0) / 10000.0,
            slippage=2.5 / 10000.0, mode=mode or 'vectorized', roll_spec=roll_spec,
            symbol=sym, base_params=base_params, nested=('nested' in (wf_nested or [])),
        )
        return render_walk_forward_view(wf_res)
    except Exception as exc:
        logger.warning('Walk-forward callback failed: %s', exc)
        return render_unavailable_alert('Walk-Forward', str(exc))


@app.callback(
    Output('bt-sens-output', 'children'),
    Input('bt-sens-run-btn', 'n_clicks'),
    [
        State('bt-sens-param-x', 'value'), State('bt-sens-x-min', 'value'), State('bt-sens-x-max', 'value'), State('bt-sens-x-steps', 'value'),
        State('bt-sens-param-y', 'value'), State('bt-sens-y-min', 'value'), State('bt-sens-y-max', 'value'), State('bt-sens-y-steps', 'value'),
        State('bt-sens-metric', 'value'),
        State('bt-symbol', 'value'), State('bt-start', 'value'), State('bt-end', 'value'),
        State('bt-strategy', 'value'), State('bt-mode', 'value'), State('bt-capital', 'value'), State('bt-comm', 'value'),
        State('bt-roll-mode', 'value'), State('bt-roll-value', 'value'),
        State({'type': 'bt-param', 'name': ALL}, 'value'), State({'type': 'bt-param', 'name': ALL}, 'id'),
        State({'type': 'bt-param-str', 'name': ALL}, 'value'), State({'type': 'bt-param-str', 'name': ALL}, 'id'),
        State('bt-sens-oos', 'value'), State('bt-knowledge-cutoff', 'value'), State('bt-decision-clock', 'value'),
    ],
    prevent_initial_call=True,
)
def run_sensitivity_callback(
    n_clicks, px, x_min, x_max, x_steps, py, y_min, y_max, y_steps, metric,
    symbol, start_d, end_d, strat, mode, cap, comm, roll_mode, roll_value,
    p_vals, p_ids, ps_vals, ps_ids, sens_oos=None, knowledge_cutoff=None, decision_clock='NY_CLOSE',
):
    if not n_clicks:
        return dash.no_update
    if not HAS_BACKTEST:
        return render_unavailable_alert('Parameter Sensitivity', 'Backtest engine unavailable.')
    try:
        base_params = extract_active_params(p_vals, p_ids, ps_vals, ps_ids)
        sym, bt_data, roll_spec = _load_bt_data_and_roll(symbol, start_d, end_d, roll_mode, roll_value, knowledge_cutoff, decision_clock)
        def_x, int_x = get_param_spec(strat, px)
        x_vals = parse_axis_range(x_min, x_max, x_steps, float(base_params.get(px, def_x)), int_x)
        py_clean = py if (py and py != px) else None
        def_y, int_y = get_param_spec(strat, py_clean)
        y_vals = parse_axis_range(y_min, y_max, y_steps, float(base_params.get(py_clean, def_y)), int_y) if py_clean else None
        sens_res = analyze_parameter_sensitivity(
            data=bt_data, strategy_type=strat, base_params=base_params,
            param_x=px, x_values=x_vals, param_y=py_clean, y_values=y_vals,
            initial_capital=float(cap or 100000), commission_rate=float(comm or 2.0) / 10000.0,
            slippage=2.5 / 10000.0, mode=mode or 'vectorized', roll_spec=roll_spec, symbol=sym,
            oos_splits=(3 if 'oos' in (sens_oos or []) else None),
        )
        return render_sensitivity_view(sens_res, metric=metric or 'sharpe_ratio')
    except Exception as exc:
        logger.warning('Parameter sensitivity callback failed: %s', exc)
        return render_unavailable_alert('Parameter Sensitivity', str(exc))


@app.callback(
    [Output('bt-boot-output', 'children'), Output('bt-tearsheet-store', 'data', allow_duplicate=True)],
    Input('bt-boot-run-btn', 'n_clicks'),
    [
        State('bt-boot-method', 'value'), State('bt-boot-iters', 'value'), State('bt-boot-block', 'value'),
        State('bt-tearsheet-store', 'data'),
        State('bt-symbol', 'value'), State('bt-start', 'value'), State('bt-end', 'value'),
        State('bt-strategy', 'value'), State('bt-mode', 'value'), State('bt-capital', 'value'), State('bt-comm', 'value'),
        State('bt-roll-mode', 'value'), State('bt-roll-value', 'value'),
        State({'type': 'bt-param', 'name': ALL}, 'value'), State({'type': 'bt-param', 'name': ALL}, 'id'),
        State({'type': 'bt-param-str', 'name': ALL}, 'value'), State({'type': 'bt-param-str', 'name': ALL}, 'id'),
        State('bt-boot-scope', 'value'), State('bt-knowledge-cutoff', 'value'), State('bt-decision-clock', 'value'),
    ],
    prevent_initial_call=True,
)
def run_bootstrap_callback(
    n_clicks, method, n_iters, block_len, tearsheet_payload,
    symbol, start_d, end_d, strat, mode, cap, comm, roll_mode, roll_value,
    p_vals, p_ids, ps_vals, ps_ids, boot_scope='returns', knowledge_cutoff=None, decision_clock='NY_CLOSE',
):
    if not n_clicks:
        return dash.no_update, dash.no_update
    if not HAS_BACKTEST:
        return render_unavailable_alert('Block Bootstrap', 'Backtest engine unavailable.'), dash.no_update
    try:
        blk = int(block_len) if block_len not in (None, '') else None
        new_payload = dict(tearsheet_payload) if isinstance(tearsheet_payload, dict) else None
        if str(boot_scope or 'returns') == 'input_series':
            params = extract_active_params(p_vals, p_ids, ps_vals, ps_ids)
            sym, bt_data, roll_spec = _load_bt_data_and_roll(symbol, start_d, end_d, roll_mode, roll_value, knowledge_cutoff, decision_clock)
            boot_res = bootstrap_input_series_strategy(
                bt_data, strat, params, method=method or 'stationary', n_bootstrap=min(200, int(n_iters or 100)),
                block_size=blk, initial_capital=float(cap or 100000), commission_rate=float(comm or 2.0) / 10000.0,
                slippage=2.5 / 10000.0, mode=mode or 'vectorized', roll_spec=roll_spec, symbol=sym, seed=42,
            )
            return render_bootstrap_view(boot_res), (new_payload if new_payload is not None else dash.no_update)
        returns = _deserialize_series((tearsheet_payload or {}).get('returns'))
        if returns is None or len(returns) == 0:
            params = extract_active_params(p_vals, p_ids, ps_vals, ps_ids)
            sym, bt_data, roll_spec = _load_bt_data_and_roll(symbol, start_d, end_d, roll_mode, roll_value, knowledge_cutoff, decision_clock)
            strat_inst = create_strategy_with_adapters(strat, params, bt_data=bt_data, symbol=sym)
            res = run_backtest(data=bt_data, strategy=strat_inst, initial_capital=float(cap or 100000), commission_rate=float(comm or 2.0) / 10000.0, slippage=2.5 / 10000.0, mode=mode or 'vectorized', roll_spec=roll_spec, verbose=False)
            returns = res.returns if res is not None else pd.Series(dtype=float)
            if res is not None and res.performance_metrics is not None:
                new_payload = serialize_tearsheet_payload(res.returns, res.equity_curve, res.performance_metrics.to_dict(), deflated_sharpe_ratio(res.returns, n_trials=1), title=f"{sym} — {strat} Tearsheet")
        boot_res = bootstrap_performance_ci(returns, method=method or 'stationary', n_bootstrap=int(n_iters or 1000), block_size=blk, seed=42)
        if new_payload is not None:
            new_payload['bootstrap_result'] = compact_bootstrap_summary(boot_res)
        return render_bootstrap_view(boot_res), (new_payload if new_payload is not None else dash.no_update)
    except Exception as exc:
        logger.warning('Bootstrap callback failed: %s', exc)
        return render_unavailable_alert('Block Bootstrap', str(exc)), dash.no_update


@app.callback(
    Output('bt-rand-wf-output', 'children'),
    Input('bt-rand-wf-run-btn', 'n_clicks'),
    [
        State('bt-rand-wf-draws', 'value'), State('bt-rand-wf-min-win', 'value'),
        State('bt-symbol', 'value'), State('bt-start', 'value'), State('bt-end', 'value'),
        State('bt-strategy', 'value'), State('bt-mode', 'value'), State('bt-capital', 'value'), State('bt-comm', 'value'),
        State('bt-roll-mode', 'value'), State('bt-roll-value', 'value'),
        State({'type': 'bt-param', 'name': ALL}, 'value'), State({'type': 'bt-param', 'name': ALL}, 'id'),
        State({'type': 'bt-param-str', 'name': ALL}, 'value'), State({'type': 'bt-param-str', 'name': ALL}, 'id'),
        State('bt-knowledge-cutoff', 'value'), State('bt-decision-clock', 'value'),
    ],
    prevent_initial_call=True,
)
def run_randomized_wf_callback(
    n_clicks, n_draws, min_win, symbol, start_d, end_d, strat, mode, cap, comm, roll_mode, roll_value,
    p_vals, p_ids, ps_vals, ps_ids, knowledge_cutoff=None, decision_clock='NY_CLOSE',
):
    if not n_clicks:
        return dash.no_update
    if not HAS_BACKTEST:
        return render_unavailable_alert('Randomized WF', 'Backtest engine unavailable.')
    try:
        params = extract_active_params(p_vals, p_ids, ps_vals, ps_ids)
        _, bt_data, roll_spec = _load_bt_data_and_roll(symbol, start_d, end_d, roll_mode, roll_value, knowledge_cutoff, decision_clock)
        mw = max(20, int(min_win or 126))
        rand_res = run_multiple_randomized_backtests(
            bt_data, strat, params, n_draws=max(5, int(n_draws or 40)), min_assets=1,
            min_window_days=mw, max_window_days=max(mw, 252),
            initial_capital=float(cap or 100000), commission_rate=float(comm or 2.0) / 10000.0,
            slippage=2.5 / 10000.0, mode=mode or 'vectorized', roll_spec=roll_spec, seed=42,
        )
        return render_randomized_wf_view(rand_res)
    except Exception as exc:
        logger.warning('Randomized WF callback failed: %s', exc)
        return render_unavailable_alert('Randomized WF', str(exc))


@app.callback(
    Output('bt-stress-output', 'children'),
    Input('bt-stress-run-btn', 'n_clicks'),
    [
        State('bt-stress-multipliers', 'value'),
        State('bt-symbol', 'value'), State('bt-start', 'value'), State('bt-end', 'value'),
        State('bt-strategy', 'value'), State('bt-mode', 'value'), State('bt-capital', 'value'), State('bt-comm', 'value'),
        State('bt-roll-mode', 'value'), State('bt-roll-value', 'value'),
        State({'type': 'bt-param', 'name': ALL}, 'value'), State({'type': 'bt-param', 'name': ALL}, 'id'),
        State({'type': 'bt-param-str', 'name': ALL}, 'value'), State({'type': 'bt-param-str', 'name': ALL}, 'id'),
        State('bt-knowledge-cutoff', 'value'), State('bt-decision-clock', 'value'),
    ],
    prevent_initial_call=True,
)
def run_stress_and_crisis_callback(
    n_clicks, mult_str, symbol, start_d, end_d, strat, mode, cap, comm, roll_mode, roll_value,
    p_vals, p_ids, ps_vals, ps_ids, knowledge_cutoff=None, decision_clock='NY_CLOSE',
):
    if not n_clicks:
        return dash.no_update
    if not HAS_BACKTEST:
        return render_unavailable_alert('Crisis & Cost Stress', 'Backtest engine unavailable.')
    try:
        params = extract_active_params(p_vals, p_ids, ps_vals, ps_ids)
        sym, bt_data, roll_spec = _load_bt_data_and_roll(symbol, start_d, end_d, roll_mode, roll_value, knowledge_cutoff, decision_clock)
        mults = tuple(float(t.strip()) for t in str(mult_str or '1,2,3,5').split(',') if t.strip()) or (1.0, 2.0, 3.0, 5.0)
        strat_inst = create_strategy_with_adapters(strat, params, bt_data=bt_data, symbol=sym)
        res = run_backtest(
            data=bt_data, strategy=strat_inst, initial_capital=float(cap or 100000),
            commission_rate=float(comm or 2.0) / 10000.0, slippage=2.5 / 10000.0,
            mode=mode or 'vectorized', roll_spec=roll_spec, verbose=False,
        )
        crisis_res = run_crisis_and_regime_stress(res.returns if res is not None else pd.Series(dtype=float))
        cost_res = run_cost_stress_sweep(
            bt_data, strat, params, base_commission_rate=float(comm or 2.0) / 10000.0,
            base_slippage=2.5 / 10000.0, multipliers=mults, initial_capital=float(cap or 100000),
            mode=mode or 'vectorized', roll_spec=roll_spec, symbol=sym,
        )
        return render_stress_and_crisis_view(crisis_res, cost_res)
    except Exception as exc:
        logger.warning('Stress & crisis callback failed: %s', exc)
        return render_unavailable_alert('Crisis & Cost Stress', str(exc))


@app.callback(
    Output('bt-global-ticket-banner', 'children'),
    Input('global-state', 'data'),
    prevent_initial_call=False,
)
def render_backtest_global_ticket_banner(global_state):
    """Display active TradeTicket staged via dcc.Store('global-state')."""
    ticket = extract_active_ticket(global_state)
    if ticket is None:
        return html.Div()
    return dbc.Alert(
        f"Active TradeTicket [{ticket.ticket_id}] ({ticket.source_tab}): {ticket.direction} {ticket.symbol} "
        f"(${ticket.notional / 1e6:.2f}M, {ticket.horizon_days}D). Click 'Import Staged TradeTicket' to add to portfolio basket.",
        color='info',
        className='py-1 small mb-2',
    )


@app.callback(
    Output('pb-trades-store', 'data', allow_duplicate=True),
    Output('bt-global-ticket-banner', 'children', allow_duplicate=True),
    Input('bt-load-ticket-btn', 'n_clicks'),
    State('pb-trades-store', 'data'),
    State('global-state', 'data'),
    prevent_initial_call=True,
)
def import_staged_ticket_to_backtest(n_clicks, current_trades, global_state):
    """Append canonical TradeTicket from global-state into pb-trades-store."""
    if not n_clicks:
        return dash.no_update, dash.no_update
    ticket = extract_active_ticket(global_state)
    if ticket is None:
        return dash.no_update, dbc.Alert('No staged TradeTicket in Global State yet.', color='warning', className='py-1 small mb-2')
    trades = list(current_trades or [])
    bt_row = ticket.to_backtest_trade_dict()
    if not any(isinstance(t, dict) and t.get('trade_id') == bt_row['trade_id'] for t in trades):
        trades.append(bt_row)
    return trades, dbc.Alert(
        f"Imported TradeTicket [{ticket.ticket_id}] ({ticket.symbol}) into portfolio backtest basket ({len(trades)} legs).",
        color='success',
        className='py-1 small mb-2',
    )


@app.callback(
    [
        Output('bt-symbol', 'options', allow_duplicate=True),
        Output('bt-symbol', 'value', allow_duplicate=True),
        Output('bt-strategy', 'value', allow_duplicate=True),
        Output('bt-start', 'value', allow_duplicate=True),
        Output('bt-end', 'value', allow_duplicate=True),
        Output('bt-prefill-context', 'children', allow_duplicate=True),
    ],
    Input('global-state', 'data'),
    [State('bt-symbol', 'options'), State('bt-strategy', 'options')],
    prevent_initial_call='initial_duplicate',
)
def hydrate_single_backtester_from_global_ticket(global_state, current_sym_opts, current_strat_opts):
    """Auto-populate Single-Asset Backtester controls when a scanner stages a TradeTicket."""
    ticket = extract_active_ticket(global_state)
    if ticket is None or ticket.backtest_target != 'strategy':
        return (dash.no_update,) * 6
    pf = ticket.to_strategy_backtest_prefill()
    sym = pf['symbol']
    opts = list(current_sym_opts or [])
    existing_vals = {o.get('value') for o in opts if isinstance(o, dict)}
    if sym and sym not in existing_vals:
        opts.insert(0, {'label': sym, 'value': sym})

    strat_vals = {o.get('value') for o in (current_strat_opts or []) if isinstance(o, dict)}
    strat_choice = pf['strategy'] if pf['strategy'] in strat_vals else dash.no_update

    end_d = date.today()
    start_d = end_d - timedelta(days=int(pf.get('lookback_days') or 365))
    banner = dbc.Alert(
        [
            html.Strong(f"Loaded from {ticket.source_tab}: "),
            html.Span(f"{ticket.direction} {sym} ({ticket.strategy}) · Click 'Run Single Backtest' to validate."),
        ],
        color='info',
        dismissable=True,
        className='py-1 px-2 small mb-2',
    )
    return opts, sym, strat_choice, start_d.isoformat(), end_d.isoformat(), banner


@app.callback(
    [
        Output('global-state', 'data', allow_duplicate=True),
        Output('bt-promote-tracker-status', 'children'),
    ],
    Input('bt-promote-tracker-btn', 'n_clicks'),
    [
        State('bt-symbol', 'value'),
        State('bt-strategy', 'value'),
        State('bt-capital', 'value'),
        State('bt-tearsheet-store', 'data'),
        State('global-state', 'data'),
    ],
    prevent_initial_call=True,
)
def promote_single_backtest_to_tracker(n_clicks, symbol, strategy, capital, tearsheet, global_state):
    """Promote current backtest configuration + attached KPIs into MariaDB Trade Tracker."""
    if not n_clicks or not symbol:
        return dash.no_update, dash.no_update
    from src.core.trade_ticket import TradeTicket, merge_ticket_into_global_state
    active = extract_active_ticket(global_state)
    ts = tearsheet if isinstance(tearsheet, dict) else {}
    metrics = ts.get('metrics') if isinstance(ts.get('metrics'), dict) else ts

    def _m_float(*keys):
        for k in keys:
            v = metrics.get(k)
            if v is not None:
                try:
                    f = float(v)
                    if np.isfinite(f):
                        return f
                except (TypeError, ValueError):
                    pass
        return None

    bt_summary = {
        'sharpe': _m_float('sharpe_ratio', 'sharpe'),
        'hit_rate_pct': _m_float('win_rate_pct', 'win_rate', 'hit_rate_pct'),
        'max_dd_pct': _m_float('max_drawdown_pct', 'max_dd_pct', 'max_drawdown'),
        'total_return_pct': _m_float('total_return_pct', 'total_return'),
    }
    bt_summary = {k: v for k, v in bt_summary.items() if v is not None}

    if active is not None and active.canonical_ticker().upper() == str(symbol).strip().upper():
        tk = TradeTicket.from_dict({
            **active.to_dict(),
            'strategy': str(strategy or active.strategy),
            'backtest_summary': bt_summary,
            'tracker_status': 'Backtested',
        })
    else:
        tk = TradeTicket(
            symbol=str(symbol),
            direction='LONG',
            notional=float(capital or 100_000.0),
            strategy=str(strategy or 'backtest'),
            source_tab='backtest_tab',
            backtest_target='strategy',
            backtest_summary=bt_summary,
            tracker_status='Backtested',
            rationale=f"Backtested {symbol} ({strategy})",
        )
    try:
        unified_dao.trading.upsert_tracked_idea(tk, status='Backtested')
        msg = dbc.Alert(
            [
                html.Span(f"Promoted [{tk.ticket_id}] {tk.symbol} to Trade Tracker (Backtested). "),
                dcc.Link("Open Trade Tracker →", href="/funnel", className="alert-link fw-bold"),
            ],
            color='success',
            dismissable=True,
            className='py-1 px-2 small mb-0',
        )
    except Exception as exc:
        msg = dbc.Alert(f"Trade Tracker promotion failed: {exc}", color='danger', className='py-1 px-2 small mb-0')
    return merge_ticket_into_global_state(global_state, tk), msg


