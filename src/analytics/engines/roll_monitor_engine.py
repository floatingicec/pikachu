import pandas as pd
from datetime import datetime
import logging
from typing import List, Dict, Any, Tuple

logger = logging.getLogger(__name__)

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
            
    def get_single_roll_analysis(self, pair: str, target_tenor: str, roll_tenor: str, lookback_days: int) -> Dict[str, Any]:
        if not self.ScannerClass:
            return {'success': False, 'msg': 'ForwardScanner not available'}
            
        try:
            scanner = self.ScannerClass(ccy_pair=pair)
            df_roll = scanner.compute_roll_monitor(
                roll_tenor=roll_tenor, 
                target_tenor=target_tenor, 
                lookback_days=lookback_days
            )
            
            if df_roll.empty:
                return {'success': False, 'msg': f'No data for {pair} {target_tenor}'}
                
            df_complete = df_roll[df_roll['Maturity Date'] <= datetime.now()]
            df_latest = df_complete.tail(20) if len(df_complete) > 20 else df_complete
            
            period_days = {'SN':2, '1W':7, '2W':14, '1M':30, '3M':92, '6M':186, '12M':365}.get(target_tenor, 30)
            
            result = {
                'success': True,
                'df_complete': df_complete,
                'df_latest': df_latest,
                'spot': scanner.spot,
                'quote_ccy': scanner.quote_ccy,
                'period_days': period_days,
                'last_metrics': None
            }
            
            if not df_complete.empty:
                last = df_complete.iloc[-1]
                result['last_metrics'] = {
                    'quoted_pts': last.get('Quoted Pts', 0),
                    'realized_pts': last.get('Realized Pts', 0),
                    'diff_bps': last.get('Diff (bps)', 0),
                    'roll_adv': last.get('Roll Adv (pts)', 0)
                }
                
            return result
        except Exception as e:
            return {'success': False, 'msg': str(e)}
            
    def get_multi_tenor_analysis(self, pair: str, roll_tenor: str, lookback_days: int, tenors: List[str] = ["1W", "2W", "1M", "2M", "3M"]) -> Dict[str, Any]:
        if not self.ScannerClass:
            return {'success': False, 'msg': 'ForwardScanner not available'}
            
        try:
            scanner = self.ScannerClass(ccy_pair=pair)
            mt_rows = []
            
            for mt in tenors:
                df_mt = scanner.compute_roll_monitor(roll_tenor=roll_tenor, target_tenor=mt, lookback_days=lookback_days)
                if df_mt is not None and not df_mt.empty:
                    dc = df_mt[df_mt['Maturity Date'] <= datetime.now()]
                    if not dc.empty:
                        r = dc.iloc[-1]
                        mt_rows.append({
                            'Tenor': mt,
                            'Days': r['Days'],
                            'Rolls': r['N Roll Obs'],
                            'Quoted Prem (%)': r['Quoted Prem (%)'],
                            'Realized Prem (%)': r['Realized Prem (%)'],
                            'Diff (bps)': r['Diff (bps)'],
                        })
                        
            if mt_rows:
                df_multi = pd.DataFrame(mt_rows).set_index('Tenor')
                return {'success': True, 'df_multi': df_multi}
            else:
                return {'success': False, 'msg': 'No completed periods found.'}
        except Exception as e:
            return {'success': False, 'msg': str(e)}
