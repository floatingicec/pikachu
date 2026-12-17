from datetime import datetime
import inspect
import logging
from typing import Any, Dict, Sequence

import pandas as pd

logger = logging.getLogger(__name__)


def _invoke_roll_monitor(
    scanner: Any,
    *,
    roll_tenor: str,
    target_tenor: str,
    lookback_days: int,
    bfix_cut: str | None = None,
    use_asia_tn_window: bool = False,
    window_agg: str = "median",
    strict_bfix: bool = False,
) -> pd.DataFrame:
    """Call scanner.compute_roll_monitor while remaining compatible with minimal scanner stubs."""
    fn = scanner.compute_roll_monitor
    kwargs: Dict[str, Any] = {
        "roll_tenor": roll_tenor,
        "target_tenor": target_tenor,
        "lookback_days": lookback_days,
    }
    try:
        sig = inspect.signature(fn)
        params = sig.parameters
        has_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
    except (TypeError, ValueError):
        params = {}
        has_var_kw = False

    optional_kwargs = {
        "bfix_cut": bfix_cut,
        "use_asia_tn_window": use_asia_tn_window,
        "window_agg": window_agg,
        "strict_bfix": strict_bfix,
    }
    for key, val in optional_kwargs.items():
        if has_var_kw or key in params:
            kwargs[key] = val
    return fn(**kwargs)


def _extract_bfix_provenance(scanner: Any, df_roll: pd.DataFrame | None, window_agg: str) -> Dict[str, Any]:
    """Normalize BFIX provenance fields exposed by ForwardScanner / df_roll.attrs."""
    raw: Dict[str, Any] = {}
    if df_roll is not None and isinstance(getattr(df_roll, "attrs", None), dict):
        attr_prov = df_roll.attrs.get("bfix_provenance")
        if isinstance(attr_prov, dict):
            raw = dict(attr_prov)
    if not raw:
        scanner_prov = getattr(scanner, "last_roll_provenance", None)
        if isinstance(scanner_prov, dict):
            raw = dict(scanner_prov)
    return {
        "bfix_provenance": raw,
        "bfix_hub": raw.get("bfix_hub"),
        "local_window": raw.get("local_window"),
        "bfix_cuts_requested": tuple(raw.get("bfix_cuts_requested") or ()),
        "bfix_cuts_loaded": tuple(raw.get("bfix_cuts_loaded") or ()),
        "active_cut_used": raw.get("active_cut_used"),
        "timestamp_matched": raw.get("timestamp_matched"),
        "window_agg": raw.get("window_agg", window_agg),
        "window_dispersion_pts": raw.get("window_dispersion_pts"),
        "target_dispersion_pts": raw.get("target_dispersion_pts"),
        "close_cut_source": raw.get("close_cut_source", "daily_close_proxy"),
        "data_status": raw.get("data_status", "UNAVAILABLE" if (df_roll is None or df_roll.empty) else "VALID"),
        "roll_is_onshore_basis": bool(raw.get("roll_is_onshore_basis", False)),
        "bfix_warning": raw.get("warning"),
    }


class RollMonitorEngine:
    """MVC Engine for FX Roll Monitor logic."""

    def __init__(self):
        try:
            from src.strategies.fwdscanner import ForwardScanner
            self.ScannerClass = ForwardScanner
        except ImportError:
            try:
                from src.pricing.fwdscanner import ForwardScanner
                self.ScannerClass = ForwardScanner
            except ImportError:
                self.ScannerClass = None

    def get_single_roll_analysis(
        self,
        pair: str,
        target_tenor: str,
        roll_tenor: str,
        lookback_days: int,
        bfix_cut: str | None = None,
        use_asia_tn_window: bool = False,
        window_agg: str = "median",
        strict_bfix: bool = False,
    ) -> Dict[str, Any]:
        if not self.ScannerClass:
            return {'success': False, 'data_status': 'UNAVAILABLE', 'msg': 'ForwardScanner not available'}

        try:
            scanner = self.ScannerClass(ccy_pair=pair)
            df_roll = _invoke_roll_monitor(
                scanner,
                roll_tenor=roll_tenor,
                target_tenor=target_tenor,
                lookback_days=lookback_days,
                bfix_cut=bfix_cut,
                use_asia_tn_window=use_asia_tn_window,
                window_agg=window_agg,
                strict_bfix=strict_bfix,
            )
            prov = _extract_bfix_provenance(scanner, df_roll, window_agg)

            if df_roll is None or df_roll.empty:
                reason = prov.get("bfix_warning") or f'No data for {pair} {target_tenor}'
                return {
                    'success': False,
                    'msg': reason,
                    **prov,
                    'data_status': prov.get('data_status') or 'UNAVAILABLE',
                }

            if 'Is Complete' in df_roll.columns:
                df_complete = df_roll[df_roll['Is Complete']].copy()
            else:
                df_complete = df_roll[df_roll['Maturity Date'] <= datetime.now()]
            df_latest = df_complete.tail(20) if len(df_complete) > 20 else df_complete

            period_days = {'SN': 2, '1W': 7, '2W': 14, '1M': 30, '2M': 61, '3M': 92, '6M': 186, '12M': 365}.get(target_tenor, 30)

            result = {
                'success': True,
                'df_complete': df_complete,
                'df_latest': df_latest,
                'spot': scanner.spot,
                'quote_ccy': scanner.quote_ccy,
                'period_days': period_days,
                'last_roll_date': getattr(scanner, '_last_roll_date', None),
                'last_metrics': None,
                **prov,
            }

            if not df_complete.empty:
                last = df_complete.iloc[-1]
                result['last_metrics'] = {
                    'quoted_pts': last.get('Quoted Pts', 0),
                    'realized_pts': last.get('Realized Pts', 0),
                    'diff_bps': last.get('Diff (bps)', 0),
                    'roll_adv': last.get('Roll Adv (pts)', 0),
                }

            return result
        except Exception as e:
            return {'success': False, 'data_status': 'UNAVAILABLE', 'msg': str(e)}

    def get_multi_tenor_analysis(
        self,
        pair: str,
        roll_tenor: str,
        lookback_days: int,
        tenors: Sequence[str] | None = None,
        bfix_cut: str | None = None,
        use_asia_tn_window: bool = False,
        window_agg: str = "median",
        strict_bfix: bool = False,
    ) -> Dict[str, Any]:
        if not self.ScannerClass:
            return {'success': False, 'data_status': 'UNAVAILABLE', 'msg': 'ForwardScanner not available'}

        tenor_list = list(tenors) if tenors is not None else ["1W", "2W", "1M", "2M", "3M"]
        bfix_requested = bool(use_asia_tn_window) or (
            bfix_cut is not None and str(bfix_cut).strip().upper() not in ("", "BGN", "DAILY_CLOSE", "GENERIC")
        )
        try:
            scanner = self.ScannerClass(ccy_pair=pair)
            mt_rows = []
            tenor_provenance: Dict[str, Dict[str, Any]] = {}
            last_prov: Dict[str, Any] | None = None

            for mt in tenor_list:
                df_mt = _invoke_roll_monitor(
                    scanner,
                    roll_tenor=roll_tenor,
                    target_tenor=mt,
                    lookback_days=lookback_days,
                    bfix_cut=bfix_cut,
                    use_asia_tn_window=use_asia_tn_window,
                    window_agg=window_agg,
                    strict_bfix=strict_bfix,
                )
                prov = _extract_bfix_provenance(scanner, df_mt, window_agg)
                tenor_provenance[mt] = prov["bfix_provenance"]
                last_prov = prov

                if df_mt is not None and not df_mt.empty:
                    if 'Is Complete' in df_mt.columns:
                        dc = df_mt[df_mt['Is Complete']]
                    else:
                        dc = df_mt[df_mt['Maturity Date'] <= datetime.now()]
                    if not dc.empty:
                        r = dc.iloc[-1]
                        row = {
                            'Tenor': mt,
                            'Days': r['Days'],
                            'Rolls': r['N Roll Obs'],
                            'Quoted Prem (%)': r['Quoted Prem (%)'],
                            'Realized Prem (%)': r['Realized Prem (%)'],
                            'Diff (bps)': r['Diff (bps)'],
                        }
                        if bfix_requested:
                            row['BFIX Cut'] = prov.get('active_cut_used') or 'MIXED_FALLBACK'
                            row['Timestamp Matched'] = bool(prov.get('timestamp_matched', False))
                            row['Window Disp (pts)'] = prov.get('window_dispersion_pts')
                        mt_rows.append(row)

            summary_prov = last_prov or _extract_bfix_provenance(scanner, None, window_agg)
            if mt_rows:
                df_multi = pd.DataFrame(mt_rows).set_index('Tenor')
                return {
                    'success': True,
                    'df_multi': df_multi,
                    'tenor_provenance': tenor_provenance,
                    **summary_prov,
                }
            reason = summary_prov.get('bfix_warning') or 'No completed periods found.'
            return {
                'success': False,
                'msg': reason,
                'tenor_provenance': tenor_provenance,
                **summary_prov,
                'data_status': summary_prov.get('data_status') or 'UNAVAILABLE',
            }
        except Exception as e:
            return {'success': False, 'data_status': 'UNAVAILABLE', 'msg': str(e)}
