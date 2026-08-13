from __future__ import annotations

def _safe_data(res):
    import pandas as pd
    if hasattr(res, 'require_usable'):
        return res.require_usable()
    if hasattr(res, 'data') and res.data is not None:
        return res.data
    return pd.DataFrame()


import pandas as pd
from src.data import dao

class FXCarryEngine:
    PAIRS: list[str] = ['EURUSD', 'GBPUSD', 'USDJPY', 'AUDUSD', 'NZDUSD', 'USDCAD', 'USDCHF', 'USDCNH', 'USDSGD', 'USDKRW', 'USDINR']

    @classmethod
    def fetch_fx_carry_data(cls) -> pd.DataFrame:
        """Load all fx_carry_analysis data from the database."""
        df = _safe_data(dao.datasets.load('analytics.fx_carry.history')).copy()
        df['analysis_date'] = pd.to_datetime(df['analysis_date'], errors='coerce')
        for col in ['carry_bps', 'carry_zscore', 'fwd_zscore', 'basis_zscore']:
            if col in df.columns:
                df[col] = pd.to_numeric(df[col], errors='coerce')
        return df

    @classmethod
    def compute_basket_pnl(cls, df: pd.DataFrame, top_n: int=3, bottom_n: int=3) -> pd.Series:
        """Compute cumulative basket P&L: long top-N / short bottom-N by carry_zscore.

        Each day, go long the *top_n* pairs with highest carry_zscore and short
        the *bottom_n* with lowest. Equal-weight, daily rebalance.
        Uses z-score level as a proxy for pair ranking signal strength.
        """
        pivot = df.pivot_table(index='analysis_date', columns='pair', values='carry_zscore')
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
        running_max = pnl.expanding().max()
        drawdown = pnl - running_max
        return pd.DataFrame({'cumulative_pnl': pnl, 'running_max': running_max, 'drawdown': drawdown})
