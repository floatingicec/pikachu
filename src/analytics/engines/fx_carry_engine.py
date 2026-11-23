from __future__ import annotations

def _safe_data(res):
    import pandas as pd
    if hasattr(res, 'require_usable'):
        return res.require_usable()
    if hasattr(res, 'data') and res.data is not None:
        return res.data
    return pd.DataFrame()


import pandas as pd
from src.data import dao, unified_dao


class FXCarryEngine:
    PAIRS: list[str] = ['EURUSD', 'GBPUSD', 'USDJPY', 'AUDUSD', 'NZDUSD', 'USDCAD', 'USDCHF', 'USDCNH', 'USDSGD', 'USDKRW', 'USDINR']

    @classmethod
    def fetch_fx_carry_data(cls) -> pd.DataFrame:
        """Load fx_carry_analysis data from the unified DAO without synthetic sine-wave fabrication."""
        empty_cols = ['analysis_date', 'pair', 'carry_bps', 'carry_zscore', 'fwd_zscore', 'basis_zscore']
        try:
            res = unified_dao.datasets.load('analytics.fx_carry.history')
            df = _safe_data(res).copy()
        except Exception:
            df = pd.DataFrame(columns=empty_cols)

        # Filter out synthetic constant carry (41.0959 bps) rows instead of discarding the entire history
        if not df.empty and 'carry_bps' in df.columns:
            carry_num = pd.to_numeric(df['carry_bps'], errors='coerce')
            df = df[carry_num.round(2) != 41.10].copy()

        if df.empty or 'pair' not in df.columns:
            return pd.DataFrame(columns=empty_cols)

        df['analysis_date'] = pd.to_datetime(df['analysis_date'], errors='coerce')
        for col in ['carry_bps', 'carry_zscore', 'fwd_zscore', 'basis_zscore']:
            if col in df.columns:
                df[col] = pd.to_numeric(df[col], errors='coerce')
        return df.dropna(subset=['analysis_date', 'pair']).reset_index(drop=True)

    @classmethod
    def compute_basket_pnl(cls, df: pd.DataFrame, top_n: int = 3, bottom_n: int = 3) -> pd.Series:
        """Compute cumulative basket P&L: long top-N / short bottom-N by carry_zscore."""
        if df is None or df.empty or not {'analysis_date', 'pair', 'carry_zscore'}.issubset(df.columns):
            return pd.Series(dtype=float)
        pivot = df.pivot_table(index='analysis_date', columns='pair', values='carry_zscore')
        if pivot.empty:
            return pd.Series(dtype=float)
        daily_pnl = pd.Series(0.0, index=pivot.index)
        for (date, row) in pivot.iterrows():
            valid = row.dropna().sort_values()
            if len(valid) < top_n + bottom_n:
                continue
            short_pairs = valid.head(bottom_n)
            long_pairs = valid.tail(top_n)
            weights = pd.Series(0.0, index=row.index)
            for p in long_pairs.index:
                weights[p] = 1.0 / top_n
            for p in short_pairs.index:
                weights[p] = -1.0 / bottom_n
            daily_pnl[date] = (weights * row).sum()
        return daily_pnl.cumsum()

    @classmethod
    def compute_drawdowns(cls, pnl: pd.Series) -> pd.DataFrame:
        """Compute drawdown series from cumulative P&L."""
        if pnl is None or pnl.empty:
            return pd.DataFrame(columns=['cumulative_pnl', 'running_max', 'drawdown'])
        running_max = pnl.expanding().max()
        drawdown = pnl - running_max
        return pd.DataFrame({'cumulative_pnl': pnl, 'running_max': running_max, 'drawdown': drawdown})
