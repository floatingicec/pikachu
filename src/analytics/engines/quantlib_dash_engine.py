
def _safe_data(res):
    import pandas as pd
    if hasattr(res, 'require_usable'):
        return res.require_usable()
    if hasattr(res, 'data') and res.data is not None:
        return res.data
    return pd.DataFrame()

import datetime as dt
import pandas as pd
from src.analytics.dao_views import close_history

class _QlOptProxy:

    def __getattr__(self, name):
        from src.pricing.ql_opt import ql_opt as real_ql_opt
        return getattr(real_ql_opt, name)
ql_opt = _QlOptProxy()

def parse_dash_date(value, default_offset_days=90):
    if not value:
        return dt.date.today() + dt.timedelta(days=default_offset_days)
    return dt.datetime.strptime(str(value).split('T')[0], '%Y-%m-%d').date()

def normalise_df(value):
    if value is None:
        return pd.DataFrame()
    if hasattr(value, 'data'):
        value = value.data
    if isinstance(value, pd.DataFrame):
        df = value.copy()
    else:
        df = pd.DataFrame(value)
    if df.index.name or not isinstance(df.index, pd.RangeIndex):
        df = df.reset_index()
    return df

def get_latest_spot(pair):
    try:
        end = dt.date.today()
        start = end - dt.timedelta(days=5)
        target = pair if pair else 'USDCNH'
        df = _safe_data(close_history((target,), start=start, end=end))
        return float(df[target].dropna().iloc[-1])
    except Exception:
        return None

def build_curve(ccy, interp_label, data_source, manual_rows):
    from src.analytics.engines.rates_curve_engine import RatesCurveEngine
    engine = RatesCurveEngine()
    if data_source == 'Manual Input':
        res = engine.build_manual_curve(ccy, interp_label, manual_rows or [])
        if not res.get('success'):
            return {'success': False, 'msg': res.get('msg')}
        return {'success': True, 'status': f'{ccy} curve built from manual input.', 'status_kind': 'success', 'curve_df': normalise_df(res.get('df')), 'forward_df': pd.DataFrame(), 'fig_primary': res.get('fig_z'), 'fig_secondary': res.get('fig_d'), 'secondary_note': None}
    res = engine.build_auto_curve(ccy, interp_label, data_source)
    if not res.get('success'):
        return {'success': False, 'msg': res.get('msg')}
    return {'success': True, 'status': res.get('fallback_msg') or f'{ccy} curve built from {data_source}.', 'status_kind': 'info', 'curve_df': normalise_df(res.get('df_curve')), 'forward_df': normalise_df(res.get('df_fwd')), 'fig_primary': res.get('fig_c'), 'fig_secondary': None, 'secondary_note': 'Discount factor chart is only available for manual curves.'}

def run_forward_scan(pair, imply, turns, spot_shock, rate_shock):
    from src.analytics.engines.fx_points_engine import FXPointsEngine
    engine = FXPointsEngine()
    res = engine.get_forward_scanner_analysis(pair, spot_shock, rate_shock, imply_leg=imply, turn_types=turns if turns else None)
    if not res.get('success'):
        return {'success': False, 'msg': res.get('msg', 'Forward scan failed.')}
    return {'success': True, 'spot': res['spot'], 'base_info': res['base_info'], 'quote_info': res['quote_info'], 'best_carry': res['best_carry'], 'turn_banner': res.get('turn_banner'), 'table_df': normalise_df(res.get('df_styled')), 'sn_caption': res.get('sn_caption', ''), 'fig_comp': res.get('fig_comp'), 'fig_yld': res.get('fig_yld')}

def _build_vol_surface_from_store(surface_data, expiry, spot, rf, div):
    if not surface_data or not surface_data.get('available'):
        return None
    return ql_opt.create_vol_surface_from_market(pair=surface_data['pair'], tenor=surface_data['tenor'], spot=spot, expiry=expiry, val_date=dt.date.today(), rf_rate=rf / 100.0, div_yield=div / 100.0, include_10d=surface_data.get('include_10d', False))

def price_vanilla_option(spot, strike, opt_type, exercise, expiry, vol, rf, div, vol_source, surface_data):
    expiry_date = parse_dash_date(expiry)
    vol_structure = (vol or 0) / 100.0
    if vol_source == 'surface':
        vol_structure = _build_vol_surface_from_store(surface_data, expiry_date, spot, rf, div)
        if vol_structure is None:
            return {'success': False, 'msg': 'No stored vol surface available. Fetch one in the Vol Surface tab or switch to Flat Vol.', 'kind': 'warning'}
    result = ql_opt.van_opt(spot=spot, strike=strike, expiry=expiry_date, val_date=dt.date.today(), option_type=opt_type, rf_rate=(rf or 0) / 100.0, vol_structure=vol_structure, div_yield=(div or 0) / 100.0, exercise=exercise)
    return {'success': True, 'result': result}

def fetch_vol_surface(pair, tenor, spot, expiry, rf, div, include_10d):
    expiry_date = parse_dash_date(expiry)
    use_10d = 'include_10d' in (include_10d or [])
    ql_opt.create_vol_surface_from_market(pair=pair, tenor=tenor, spot=spot, expiry=expiry_date, val_date=dt.date.today(), rf_rate=(rf or 0) / 100.0, div_yield=(div or 0) / 100.0, include_10d=use_10d)
    return {'available': True, 'pair': pair, 'tenor': tenor, 'spot': spot, 'expiry': str(expiry_date), 'rf': rf, 'div': div, 'include_10d': use_10d, 'built_at': dt.datetime.now().isoformat(timespec='seconds')}

def solve_implied_vol(market_price, spot, strike, expiry, opt_type, rf):
    if not hasattr(ql_opt, 'calc_iv'):
        return {'success': False, 'msg': 'QuantLib implied-vol solver is unavailable in the pricing backend.', 'kind': 'warning'}
    iv = ql_opt.calc_iv(target_price=market_price, spot=spot, strike=strike, expiry=parse_dash_date(expiry), val_date=dt.date.today(), option_type=opt_type, rf_rate=(rf or 0) / 100.0)
    return {'success': True, 'iv': iv}

def run_cross_pair_scan_backend(pairs_text):
    from src.strategies.fwdscanner import run_cross_pair_scan
    pairs = [p.strip().upper() for p in str(pairs_text or '').split(',') if p.strip()]
    if not pairs:
        return {'success': False, 'msg': 'Enter at least one FX pair.'}
    df = normalise_df(run_cross_pair_scan(pairs))
    if df.empty:
        return {'success': False, 'msg': 'No cross-pair results returned.'}
    buy_count = int(df.get('BUY Signals', pd.Series(dtype=str)).astype(str).str.len().gt(0).sum())
    best_carry_pair = ''
    best_carry_value = None
    if 'Best Carry (%)' in df.columns and df['Best Carry (%)'].notna().any():
        idx = df['Best Carry (%)'].apply(pd.to_numeric, errors='coerce').idxmax()
        best_carry_pair = str(df.loc[idx, 'Pair'])
        best_carry_value = float(df.loc[idx, 'Best Carry (%)'])
    return {'success': True, 'df': df, 'pairs_scanned': len(df), 'buy_count': buy_count, 'best_carry_pair': best_carry_pair, 'best_carry_value': best_carry_value}

def run_roll_monitor_backend(
    pair,
    target,
    roll,
    lookback,
    bfix_cut=None,
    use_asia_tn_window=False,
    window_agg='median',
    strict_bfix=False,
):
    from src.analytics.engines.roll_monitor_engine import RollMonitorEngine
    from src.data.fx_bfix_windows import format_bfix_ref_cut_label, resolve_ui_bfix_cut

    eff_cut, eff_win_flag = resolve_ui_bfix_cut(pair or 'USDCNH', bfix_cut)
    eff_win = bool(use_asia_tn_window or eff_win_flag)
    engine = RollMonitorEngine()
    res = engine.get_single_roll_analysis(
        pair, target, roll, lookback,
        bfix_cut=eff_cut, use_asia_tn_window=eff_win, window_agg=window_agg, strict_bfix=strict_bfix,
    )
    if not res.get('success'):
        return {'success': False, 'msg': res.get('msg', 'Roll monitor failed.')}
    multi = engine.get_multi_tenor_analysis(
        pair, roll, lookback,
        bfix_cut=eff_cut, use_asia_tn_window=eff_win, window_agg=window_agg, strict_bfix=strict_bfix,
    )
    prov = dict(res.get('bfix_provenance') or {})
    ref_cut_label = format_bfix_ref_cut_label(
        prov,
        requested_cut=eff_cut or (str(bfix_cut).strip().upper() if bfix_cut else None),
        use_asia_tn_window=eff_win,
        window_agg=window_agg,
    )
    return {
        'success': True,
        'spot': res['spot'],
        'quote_ccy': res['quote_ccy'],
        'period_days': res['period_days'],
        'df_complete': normalise_df(res.get('df_complete')),
        'df_latest': normalise_df(res.get('df_latest')),
        'last_metrics': res.get('last_metrics') or {},
        'ref_cut_label': ref_cut_label,
        'tn_source_ticker': prov.get('roll_ticker_used'),
        'active_cut_used': res.get('active_cut_used'),
        'timestamp_matched': res.get('timestamp_matched'),
        'window_dispersion_pts': res.get('window_dispersion_pts'),
        'close_cut_source': res.get('close_cut_source', 'daily_close_proxy'),
        'bfix_warning': res.get('bfix_warning'),
        'bfix_provenance': prov,
        'multi': {'success': bool(multi.get('success')), 'df_multi': normalise_df(multi.get('df_multi'))},
    }


def run_turn_analyzer_backend(
    pair,
    lookahead_days=180,
    schedule_mode='calendar',
    broken_date=None,
    turn_overrides=None,
    bfix_cut=None,
    use_asia_tn_window=False,
    window_agg='median',
    strict_bfix=False,
    allow_ingest=False,
):
    from src.analytics.engines.fx_points_engine import FXPointsEngine
    from src.data.fx_bfix_windows import resolve_ui_bfix_cut

    target_pair = pair or 'USDJPY'
    eff_cut, eff_win_flag = resolve_ui_bfix_cut(target_pair, bfix_cut)
    eff_win = bool(use_asia_tn_window or eff_win_flag)
    engine = FXPointsEngine()
    b_dt = parse_dash_date(broken_date, default_offset_days=30) if broken_date else None
    res = engine.get_turn_analysis(
        pair=target_pair,
        days_lookahead=int(lookahead_days or 180),
        broken_date=b_dt,
        schedule_mode=schedule_mode or 'calendar',
        turn_overrides=turn_overrides,
        bfix_cut=eff_cut if eff_cut is not None else bfix_cut,
        use_asia_tn_window=eff_win,
        window_agg=window_agg,
        strict_bfix=strict_bfix,
        allow_ingest=allow_ingest,
    )
    if not res.get('success'):
        return {'success': False, 'msg': res.get('msg', 'Turn analysis failed.')}
    return {
        'success': True,
        'pair': res['pair'],
        'spot': res['spot'],
        'val_date': res['val_date'],
        'df_turns': normalise_df(res.get('df_turns')),
        'df_analogs': normalise_df(res.get('df_analogs')),
        'df_ladder': normalise_df(res.get('df_ladder')),
        'turn_trade_ideas': res.get('turn_trade_ideas') or [],
        'high_conviction_turn_count': int(res.get('high_conviction_turn_count') or 0),
        'fig_ladder': res.get('fig_ladder'),
        'fig_turns': res.get('fig_turns'),
        'broken_res': res.get('broken_res') or {},
        'ref_cut_label': res.get('ref_cut_label', 'BGN (NY EOD)'),
        'tn_source_ticker': res.get('tn_source_ticker'),
        'bfix_cut_used': res.get('bfix_cut_used'),
        'active_cut_used': res.get('active_cut_used'),
        'timestamp_matched': res.get('timestamp_matched'),
        'window_dispersion_pts': res.get('window_dispersion_pts'),
        'close_cut_source': res.get('close_cut_source', 'daily_close_proxy'),
        'bfix_hub': res.get('bfix_hub'),
        'local_window': res.get('local_window'),
        'bfix_cuts_loaded': res.get('bfix_cuts_loaded', ()),
        'bfix_warning': res.get('bfix_warning'),
        'bfix_provenance': res.get('bfix_provenance') or {},
    }


def save_turn_override_backend(pair, key, jump_rate_bps=None, jump_points=None, mode='date', note='', overrides_path=None):
    from src.pricing.turn_predictor import TurnPredictor
    if not key or not str(key).strip():
        return {'success': False, 'msg': 'Override key (Turn Start YYYY-MM-DD or Signature) is required.'}
    if jump_rate_bps is None and jump_points is None:
        return {'success': False, 'msg': 'Provide either Jump Rate (bps) or Jump Points (pips).'}
    payload = TurnPredictor.set_override(
        pair=pair or 'USDJPY',
        key=str(key).strip(),
        jump_rate_bps=float(jump_rate_bps) if jump_rate_bps is not None else None,
        jump_points=float(jump_points) if jump_points is not None else None,
        mode='signature' if mode == 'signature' else 'date',
        note=str(note or ''),
        path=overrides_path,
    )
    return {
        'success': True,
        'msg': f"Saved turn override for {pair} [{mode}: {key}].",
        'overrides': payload,
    }


def clear_turn_override_backend(pair, key, mode='date', overrides_path=None):
    from src.pricing.turn_predictor import TurnPredictor
    if not key or not str(key).strip():
        return {'success': False, 'msg': 'Override key (Turn Start YYYY-MM-DD or Signature) is required to remove.'}
    payload = TurnPredictor.remove_override(
        pair=pair or 'USDJPY',
        key=str(key).strip(),
        mode='signature' if mode == 'signature' else 'date',
        path=overrides_path,
    )
    return {
        'success': True,
        'msg': f"Removed turn override for {pair} [{mode}: {key}].",
        'overrides': payload,
    }


def _build_barrier_sweep_figure(
    spots: list[float],
    values: list[float],
    spot: float,
    lower_barrier: float | None,
    upper_barrier: float | None,
    title: str,
):
    """Build a Plotly spot-sweep PV chart for DNT and barrier options."""
    import plotly.graph_objects as go

    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=spots,
            y=values,
            mode="lines",
            name="Option PV",
            line=dict(color="#38bdf8", width=2.5),
        )
    )
    fig.add_vline(x=spot, line_dash="dash", line_color="#22c55e", annotation_text="Spot")
    if lower_barrier is not None:
        fig.add_vline(x=lower_barrier, line_dash="dot", line_color="#ef4444", annotation_text="Lower")
    if upper_barrier is not None:
        fig.add_vline(x=upper_barrier, line_dash="dot", line_color="#f59e0b", annotation_text="Upper")
    fig.update_layout(
        title=title,
        xaxis_title="Spot Price",
        yaxis_title="Unit PV",
        template="plotly_dark",
        height=340,
        margin=dict(l=40, r=20, t=45, b=35),
    )
    return fig


class QuantLibDashEngine:
    """Dash-facing QuantLib exotic option pricing facade delegating to src.pricing.ql_opt."""

    @staticmethod
    def price_dnt_option(
        spot: float,
        lower_barrier: float,
        upper_barrier: float,
        rd: float = 4.5,
        rf: float = 2.5,
        vol: float = 6.5,
        notional: float = 10_000_000.0,
        expiry=None,
    ) -> dict:
        """Price a Double No-Touch option via QuantLib and build spot-sweep figure."""
        import numpy as np
        from src.pricing.ql_opt import price_dnt_option as _ql_price_dnt

        exp_dt = parse_dash_date(expiry, default_offset_days=90)
        tau = max((exp_dt - dt.date.today()).days / 365.0, 1.0 / 365.0)
        rd_dec = float(rd) / 100.0
        rf_dec = float(rf) / 100.0
        vol_dec = max(float(vol) / 100.0, 1e-4)
        not_val = max(float(notional), 1.0)

        res = _ql_price_dnt(
            spot=float(spot),
            lower_barrier=float(lower_barrier),
            upper_barrier=float(upper_barrier),
            rd=rd_dec,
            rf=rf_dec,
            vol=vol_dec,
            tau=tau,
            notional=not_val,
        )
        pv_usd = float(res.get("pv", res.get("price", 0.0) * not_val))
        unit_price = float(res.get("unit_price", pv_usd / not_val if not_val else 0.0))

        grid = np.linspace(float(lower_barrier) * 1.001, float(upper_barrier) * 0.999, 25)
        sweep_vals = []
        for s_val in grid:
            try:
                r_s = _ql_price_dnt(
                    spot=float(s_val),
                    lower_barrier=float(lower_barrier),
                    upper_barrier=float(upper_barrier),
                    rd=rd_dec,
                    rf=rf_dec,
                    vol=vol_dec,
                    tau=tau,
                    notional=1.0,
                )
                sweep_vals.append(float(r_s.get("price", r_s.get("pv", 0.0))))
            except Exception:
                sweep_vals.append(0.0)

        fig = _build_barrier_sweep_figure(
            [float(x) for x in grid],
            sweep_vals,
            float(spot),
            float(lower_barrier),
            float(upper_barrier),
            "Double No-Touch (DNT) Spot Sensitivity",
        )
        return {
            **res,
            "price": unit_price,
            "premium_pct": unit_price * 100.0,
            "notional_usd": pv_usd,
            "delta": float(res.get("delta", 0.0)),
            "gamma": float(res.get("gamma", 0.0)),
            "vega": float(res.get("vega", 0.0)),
            "theta": float(res.get("theta", 0.0)),
            "fig": fig,
        }

    @staticmethod
    def price_barrier_option(
        spot: float,
        strike: float,
        opt_type: str,
        expiry,
        vol: float,
        rf: float,
        div: float,
        lower_barrier: float,
        upper_barrier: float,
        notional: float = 10_000_000.0,
    ) -> dict:
        """Price a single-barrier Up-and-Out Call or Down-and-Out Put via QuantLib."""
        import numpy as np

        exp_dt = parse_dash_date(expiry, default_offset_days=90)
        val_dt = dt.date.today()
        vol_dec = max(float(vol) / 100.0, 1e-4)
        rf_dec = float(rf) / 100.0
        div_dec = float(div) / 100.0
        not_val = max(float(notional), 1.0)

        is_uo_call = str(opt_type).strip().lower() == "uo_call"
        q_opt_type = "call" if is_uo_call else "put"
        barrier_val = float(upper_barrier if is_uo_call else lower_barrier)
        barrier_type = "UpOut" if is_uo_call else "DownOut"

        res = ql_opt.barrier_opt(
            spot=float(spot),
            strike=float(strike),
            expiry=exp_dt,
            val_date=val_dt,
            option_type=q_opt_type,
            rf_rate=rf_dec,
            vol_structure=vol_dec,
            barrier=barrier_val,
            barrier_type=barrier_type,
            div_yield=div_dec,
        ) or {}
        unit_price = float(res.get("price", 0.0))
        notional_usd = (unit_price / float(spot)) * not_val if float(spot) > 0 else unit_price * not_val

        lo = float(lower_barrier) * 0.98 if not is_uo_call else min(float(spot), float(strike)) * 0.90
        hi = float(upper_barrier) * 1.02 if is_uo_call else max(float(spot), float(strike)) * 1.10
        grid = np.linspace(lo, hi, 25)
        sweep_vals = []
        for s_val in grid:
            try:
                r_s = ql_opt.barrier_opt(
                    spot=float(s_val),
                    strike=float(strike),
                    expiry=exp_dt,
                    val_date=val_dt,
                    option_type=q_opt_type,
                    rf_rate=rf_dec,
                    vol_structure=vol_dec,
                    barrier=barrier_val,
                    barrier_type=barrier_type,
                    div_yield=div_dec,
                ) or {}
                sweep_vals.append(float(r_s.get("price", 0.0)))
            except Exception:
                sweep_vals.append(0.0)

        fig = _build_barrier_sweep_figure(
            [float(x) for x in grid],
            sweep_vals,
            float(spot),
            None if is_uo_call else float(lower_barrier),
            float(upper_barrier) if is_uo_call else None,
            f"Barrier Option ({barrier_type} {q_opt_type.title()}) Spot Sensitivity",
        )
        return {
            **res,
            "price": unit_price,
            "notional_usd": notional_usd,
            "delta": float(res.get("delta", 0.0)),
            "gamma": float(res.get("gamma", 0.0)),
            "vega": float(res.get("vega", 0.0)),
            "theta": float(res.get("theta", 0.0)),
            "fig": fig,
        }
