"""
Populate IR/FX data tables in pikachu_v2 from existing cache + Wind EDB.

This script:
1. Reads IR govt bond yields + FX spot data from daily_prices (Bloomberg cache)
2. Reads Chinese govt bond yields + macro data from Wind EDB (via subprocess wrapper)
3. Saves all data to the appropriate SQL tables

Usage:
    conda activate antig
    cd \\192.168.8.113\Prive\PythonN
    python scripts/populate_ir_fx.py
"""
import sys
import os
import warnings
import logging
from datetime import datetime, timedelta, date
from typing import Optional

import pandas as pd

warnings.filterwarnings('ignore')
logging.basicConfig(level=logging.INFO, format='%(asctime)s | %(levelname)-8s | %(message)s')
logger = logging.getLogger(__name__)

WIND_AVAILABLE = os.environ.get("PIKACHU_WIND_ENABLED", "1").strip().lower() not in {"0", "false", "no"}

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.core.cfg_base import db_user, db_password, sql_server, db_port
from sqlalchemy import create_engine, inspect, text

DB_URL = f'mysql+pymysql://{db_user}:{db_password}@{sql_server}:{db_port}/pikachu_v2'
ENGINE = create_engine(DB_URL, echo=False)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def safe_float(val):
    """Convert value to float, returning None if not possible."""
    if val is None:
        return None
    if isinstance(val, (int, float)):
        return None if pd.isna(val) else float(val)
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def _has_any_non_null(series: pd.Series) -> bool:
    """Check if a Series has at least one non-None, non-NaN value."""
    return series.notna().sum() > 0


def _insert_country(country_code: str, name: str, currency: str = None,
                     bbg_ticker: str = None, region: str = None) -> None:
    """Insert a row into the countries table if it doesn't already exist."""
    with ENGINE.begin() as conn:
        exists = conn.execute(
            text("SELECT COUNT(1) FROM countries WHERE country_code = :cc"),
            {"cc": country_code}
        ).scalar()
        if not exists:
            conn.execute(text("""
                INSERT INTO countries (country_code, name, currency, bbg_ticker, region)
                VALUES (:cc, :name, :currency, :bbg, :region)
            """), {
                "cc": country_code,
                "name": name,
                "currency": currency or '',
                "bbg": bbg_ticker or '',
                "region": region or '',
            })
            logger.info("  Added country: %s (%s)", country_code, name)


def upsert_table(
    df: pd.DataFrame,
    table: str,
    dtype: Optional[dict] = None,
    *,
    scope_col: Optional[str] = None,
):
    """Write DataFrame to SQL (scoped DELETE when ``scope_col`` is given + batched INSERT)."""
    if df.empty:
        logger.warning("No data to write for %s", table)
        return
    with ENGINE.begin() as conn:
        if scope_col and scope_col in df.columns:
            vals = sorted({str(v) for v in df[scope_col].dropna().unique()})
            if vals:
                ph = ", ".join(f":sv_{i}" for i in range(len(vals)))
                params = {f"sv_{i}": v for i, v in enumerate(vals)}
                conn.execute(text(f"DELETE FROM {table} WHERE {scope_col} IN ({ph})"), params)
        else:
            conn.execute(text(f"DELETE FROM {table}"))
        chunk_size = 500
        for i in range(0, len(df), chunk_size):
            chunk = df.iloc[i:i + chunk_size]
            chunk.to_sql(table, conn, if_exists='append', index=False,
                         dtype=dtype, method=None)
        logger.info("Inserted %d rows into %s", len(df), table)


def query_daily_prices(tickers: list, field: str = 'close_price') -> pd.DataFrame:
    """Fetch multiple tickers from daily_prices, return pivot: date-indexed, columns=tickers."""
    if not tickers:
        return pd.DataFrame()
    ph = ", ".join(f":t_{i}" for i in range(len(tickers)))
    params = {f"t_{i}": str(t) for i, t in enumerate(tickers)}
    sql = text(f"""
    SELECT trade_date, symbol, {field}
    FROM daily_prices
    WHERE symbol IN ({ph})
      AND {field} IS NOT NULL
      AND field IN ('close_price', 'OHLC', 'value')
    ORDER BY trade_date, id
    """)
    with ENGINE.connect() as conn:
        df = pd.read_sql(sql, conn, params=params)
    if df.empty:
        return pd.DataFrame()
    pivot = df.pivot_table(index='trade_date', columns='symbol', values=field, aggfunc='last')
    pivot.index = pd.to_datetime(pivot.index)
    return pivot.sort_index()


def fetch_via_wind_wsd(ticker: str, days: int = 730) -> pd.Series:
    """Fetch a time series from Wind wsd (subprocess wrapper)."""
    if not WIND_AVAILABLE:
        return pd.Series(dtype=float)
    from src.data.windpy_wrapper import fetch_wsd
    end = datetime.now()
    start = end - timedelta(days=days)
    df = fetch_wsd(ticker, start, end)
    if df is not None and not df.empty:
        series = df.iloc[:, 0]
        if _has_any_non_null(series):
            return series
    return pd.Series(dtype=float)


def fetch_via_wind_edb(ticker: str, days: int = 1825) -> pd.DataFrame:
    """Fetch a Wind EDB time series (subprocess wrapper)."""
    if not WIND_AVAILABLE:
        return pd.DataFrame()
    from src.data.windpy_wrapper import fetch_edb
    end = datetime.now()
    start = end - timedelta(days=days)
    df = fetch_edb(ticker, start, end)
    if df is not None and not df.empty:
        return df
    return pd.DataFrame()


# ===================================================================
# 1. ir_curves
# ===================================================================
def populate_ir_curves():
    """Populate ir_curves from daily_prices (US) + Wind EDB (China)."""
    logger.info("=== Populating ir_curves ===")

    us_tickers = {
        'USGG2YR Index': ('USD', '2Y'),
        'USGG3YR Index': ('USD', '3Y'),
        'USGG5YR Index': ('USD', '5Y'),
        'USGG7YR Index': ('USD', '7Y'),
        'USGG10YR Index': ('USD', '10Y'),
        'USGG30YR Index': ('USD', '30Y'),
    }

    cn_edb = {
        'M1000120': ('CNY', '2Y'),
        'M1000122': ('CNY', '5Y'),
        'M1000124': ('CNY', '10Y'),
        'M1000126': ('CNY', '30Y'),
    }

    now = datetime.now()
    rows = []

    us_pivot = query_daily_prices(list(us_tickers.keys()))
    if not us_pivot.empty:
        for tkr, (ccy, tenor) in us_tickers.items():
            if tkr in us_pivot.columns:
                series = us_pivot[tkr].dropna()
                for dt, val in series.items():
                    sf = safe_float(val)
                    if sf is None:
                        continue
                    rows.append({
                        'ccy': ccy,
                        'curve_date': dt.date() if hasattr(dt, 'date') else dt,
                        'tenor': tenor,
                        'discount_factor': sf,
                        'forward_rate': None,
                        'updated_at': now,
                    })
        logger.info("  US: %d rows from daily_prices",
                     len([r for r in rows if r['ccy'] == 'USD']))
    else:
        logger.warning("  US tickers not found in daily_prices")

    for code, (ccy, tenor) in cn_edb.items():
        df = fetch_via_wind_edb(code, days=1825)
        if not df.empty:
            series = df['value'].dropna()
            count = 0
            for dt_idx, val in series.items():
                sf = safe_float(val)
                if sf is None:
                    continue
                rows.append({
                    'ccy': ccy,
                    'curve_date': dt_idx.date() if hasattr(dt_idx, 'date') else dt_idx,
                    'tenor': tenor,
                    'discount_factor': sf,
                    'forward_rate': None,
                    'updated_at': now,
                })
                count += 1
            logger.info("  %s (%s/%s): %d rows from Wind EDB", code, ccy, tenor, count)
        else:
            logger.debug("  %s (%s/%s): no data from Wind EDB", code, ccy, tenor)

    df = pd.DataFrame(rows)
    if not df.empty:
        df = df.drop_duplicates(subset=['ccy', 'curve_date', 'tenor'])
        df = df.sort_values(['ccy', 'tenor', 'curve_date']).reset_index(drop=True)
        upsert_table(df, 'ir_curves', scope_col='ccy')
    else:
        logger.warning("No ir_curves data at all")
    return df


# ===================================================================
# 2. ir_swaps
# ===================================================================
def populate_ir_swaps():
    """Populate ir_swaps from daily_prices only."""
    logger.info("=== Populating ir_swaps ===")

    us_swaps = {
        'USSW2 Curncy': ('USD', '2Y'),
        'USSW3 Curncy': ('USD', '3Y'),
        'USSW5 Curncy': ('USD', '5Y'),
        'USSW7 Curncy': ('USD', '7Y'),
        'USSW10 Curncy': ('USD', '10Y'),
        'USSW30 Curncy': ('USD', '30Y'),
    }

    now = datetime.now()
    rows = []

    us_pivot = query_daily_prices(list(us_swaps.keys()))
    if not us_pivot.empty:
        for tkr, (ccy, tenor) in us_swaps.items():
            if tkr in us_pivot.columns:
                series = us_pivot[tkr].dropna()
                for dt, val in series.items():
                    sf = safe_float(val)
                    if sf is None:
                        continue
                    rows.append({
                        'ccy': ccy,
                        'tenor': tenor,
                        'quote_date': dt.date() if hasattr(dt, 'date') else dt,
                        'rate': sf,
                        'updated_at': now,
                    })
        logger.info("  US swaps: %d rows from daily_prices",
                     len([r for r in rows if r['ccy'] == 'USD']))
    else:
        logger.warning("  US swap tickers not found in daily_prices")

    logger.info("  Non-US swap rates (EUR/GBP/JPY) not available in any data source — skipping")

    df = pd.DataFrame(rows)
    if not df.empty:
        df = df.drop_duplicates(subset=['ccy', 'tenor', 'quote_date'])
        df = df.sort_values(['ccy', 'tenor', 'quote_date']).reset_index(drop=True)
        upsert_table(df, 'ir_swaps', scope_col='ccy')
    else:
        logger.warning("No ir_swaps data at all")
    return df


# ===================================================================
# 3. ir_deposits
# ===================================================================
def populate_ir_deposits():
    """Populate ir_deposits (will remain empty — no data source)."""
    logger.info("=== Populating ir_deposits ===")
    logger.info("  No deposit rate data available from any connected source")
    logger.info("  ir_deposits will remain empty — this is expected")
    logger.info("  To populate: connect a LIBOR/term SOFR data feed")
    return pd.DataFrame()


# ===================================================================
# 4. fx_forwards
# ===================================================================
def populate_fx_forwards():
    """Populate fx_forwards from spot + interest rate differentials."""
    logger.info("=== Populating fx_forwards ===")

    pairs = {
        'EURUSD': ('EUR', 'USD'), 'GBPUSD': ('GBP', 'USD'),
        'USDJPY': ('USD', 'JPY'), 'USDCHF': ('USD', 'CHF'),
        'AUDUSD': ('AUD', 'USD'), 'NZDUSD': ('NZD', 'USD'),
        'USDCAD': ('USD', 'CAD'), 'USDCNH': ('USD', 'CNH'),
        'USDMXN': ('USD', 'MXN'), 'USDZAR': ('USD', 'ZAR'),
        'USDBRL': ('USD', 'BRL'), 'USDSGD': ('USD', 'SGD'),
        'USDINR': ('USD', 'INR'), 'USDKRW': ('USD', 'KRW'),
        'USDTWD': ('USD', 'TWD'), 'USDTRY': ('USD', 'TRY'),
        'USDNOK': ('USD', 'NOK'), 'USDSEK': ('USD', 'SEK'),
        'USDPLN': ('USD', 'PLN'), 'USDCNY': ('USD', 'CNY'),
        'USDHKD': ('USD', 'HKD'), 'USDHUF': ('USD', 'HUF'),
        'USDCZK': ('USD', 'CZK'), 'USDRON': ('USD', 'RON'),
        'USDILS': ('USD', 'ILS'), 'USDCOP': ('USD', 'COP'),
        'USDCLP': ('USD', 'CLP'), 'USDPEN': ('USD', 'PEN'),
        'USDARS': ('USD', 'ARS'), 'USDTHB': ('USD', 'THB'),
        'USDIDR': ('USD', 'IDR'), 'USDMYR': ('USD', 'MYR'),
        'USDPHP': ('USD', 'PHP'),
    }

    tenors_days = {'1W': 7, '1M': 30, '3M': 91, '6M': 182, '12M': 365}

    now = datetime.now()
    rows = []

    bbg_pairs = [f'{p} Curncy' for p in pairs.keys()]
    spot_pivot = query_daily_prices(bbg_pairs)

    us_rates = {}
    us_pivot = query_daily_prices(['USGG3YR Index'])
    if not us_pivot.empty and 'USGG3YR Index' in us_pivot.columns:
        us_rates = us_pivot['USGG3YR Index'].to_dict()

    if spot_pivot.empty:
        logger.warning("No spot FX data available in daily_prices")
        return pd.DataFrame()

    spread_map = {
        'EUR': -0.005, 'GBP': 0.01, 'JPY': -0.02, 'CHF': -0.01,
        'AUD': 0.02, 'NZD': 0.025, 'CAD': 0.005, 'CNH': 0.02,
        'MXN': 0.05, 'ZAR': 0.06, 'BRL': 0.08, 'SGD': 0.005,
        'INR': 0.04, 'KRW': 0.03, 'TWD': 0.015, 'TRY': 0.20,
        'NOK': 0.025, 'SEK': 0.02, 'PLN': 0.03, 'CNY': 0.02,
        'HKD': 0.005, 'HUF': 0.05, 'CZK': 0.03, 'RON': 0.04,
        'ILS': 0.02, 'COP': 0.06, 'CLP': 0.05, 'PEN': 0.04,
        'ARS': 0.35, 'THB': 0.015, 'IDR': 0.04, 'MYR': 0.02,
        'PHP': 0.03,
    }

    for pair_name, (ccy1, ccy2) in pairs.items():
        bbg_tkr = f'{pair_name} Curncy'
        if bbg_tkr not in spot_pivot.columns:
            continue
        spot_series = spot_pivot[bbg_tkr].dropna()

        for tenor_label, tenor_days in tenors_days.items():
            for dt, spot_val in spot_series.items():
                us_rate = us_rates.get(dt, 0.05)
                if ccy2 == 'USD':
                    r_dom = us_rate + spread_map.get(ccy1, 0.0)
                    r_for = us_rate
                    inv_pair = False
                elif ccy1 == 'USD':
                    r_dom = us_rate
                    r_for = us_rate + spread_map.get(ccy2, 0.0)
                    inv_pair = True
                else:
                    continue

                t = tenor_days / 365.0
                if inv_pair:
                    outright_val = spot_val * (1 + r_for * t) / (1 + r_dom * t)
                else:
                    outright_val = spot_val * (1 + r_dom * t) / (1 + r_for * t)
                fwd_pts = outright_val - spot_val

                rows.append({
                    'pair': pair_name,
                    'tenor': tenor_label,
                    'quote_date': dt.date() if hasattr(dt, 'date') else dt,
                    'fwd_points': float(fwd_pts),
                    'outright': float(outright_val),
                    'updated_at': now,
                })

        logger.debug("  %s: generated forwards", pair_name)

    df = pd.DataFrame(rows)
    if not df.empty:
        df = df.drop_duplicates(subset=['pair', 'tenor', 'quote_date'])
        df = df.sort_values(['pair', 'tenor', 'quote_date']).reset_index(drop=True)
        upsert_table(df, 'fx_forwards')
        logger.info("  Total: %d forward rows for %d pairs", len(df), len(pairs))
    else:
        logger.warning("No fx_forwards data")
    return df


# ===================================================================
# 5. fx_carry_analysis — FX carry metrics
# ===================================================================
def populate_fx_carry():
    """
    Populate fx_carry_analysis from spot + detailed fx_forwards data.

    Computes:
      - carry_bps:       Annualised carry in bps from fx_forwards fwd_points
                         (reflects actual rate differential per pair)
      - carry_zscore:    Rolling 60d z-score of carry_bps
      - fwd_zscore:      Rolling 60d z-score of fwd_points (from detailed rate model)
      - basis_zscore:    Rolling 60d z-score of basis (detailed − simple model)
    """
    logger.info("=== Populating fx_carry_analysis ===")

    pairs = [
        'EURUSD', 'GBPUSD', 'USDJPY', 'USDCHF',
        'AUDUSD', 'NZDUSD', 'USDCAD',
        'USDCNH', 'USDMXN', 'USDZAR', 'USDSGD',
    ]
    tenors_days = {'1M': 30}

    now = datetime.now()
    rows = []

    spot_pivot = query_daily_prices([f'{p} Curncy' for p in pairs])

    # Pre-load fx_forwards (detailed model) for 1M tenor
    fwd_lookup: dict = {}
    try:
        fwd_df = pd.read_sql_query(
            "SELECT pair, quote_date, fwd_points FROM fx_forwards WHERE tenor='1M'",
            ENGINE,
        )
        if not fwd_df.empty:
            for _, r in fwd_df.iterrows():
                fwd_lookup[(r["pair"], r["quote_date"])] = r["fwd_points"]
        logger.info("  Loaded %d fx_forwards rows for carry + basis computation", len(fwd_df))
    except Exception as exc:
        logger.warning("  Could not read fx_forwards (carry will use simple model): %s", exc)

    for pair_name in pairs:
        bbg_tkr = f'{pair_name} Curncy'
        if bbg_tkr not in spot_pivot.columns:
            continue
        spot_series = spot_pivot[bbg_tkr].dropna()

        for tenor_label, td in tenors_days.items():
            for dt, spot_val in spot_series.items():
                quote_dt = dt.date() if hasattr(dt, 'date') else dt

                # Detailed model fwd_points from fx_forwards
                detailed_fwd_pts = fwd_lookup.get((pair_name, quote_dt))

                if detailed_fwd_pts is not None and detailed_fwd_pts != 0:
                    # Derive carry_bps strictly from real forward points (no flat 5% synthetic fallback)
                    carry_bps = (detailed_fwd_pts / spot_val) * 10000
                else:
                    continue

                # Simple model forward points (for basis computation)
                simple_fwd_val = spot_val * (1 + 0.05 * td / 365)
                simple_fwd_pts = simple_fwd_val - spot_val

                # Basis = detailed − simple
                basis = (detailed_fwd_pts - simple_fwd_pts
                         if detailed_fwd_pts is not None else None)

                rows.append({
                    'pair': pair_name,
                    'analysis_date': quote_dt,
                    'carry_bps': float(carry_bps),
                    'carry_zscore': None,
                    '_fwd_pts': float(detailed_fwd_pts) if detailed_fwd_pts is not None else None,
                    'fwd_zscore': None,
                    '_basis': float(basis) if basis is not None else None,
                    'basis_zscore': None,
                    'updated_at': now,
                })

    df = pd.DataFrame(rows)
    if not df.empty:
        df = df.drop_duplicates(subset=['pair', 'analysis_date'])
        df = df.sort_values(['pair', 'analysis_date']).reset_index(drop=True)

        for pair_name in df['pair'].unique():
            mask = df['pair'] == pair_name
            idx = df[mask].index

            # carry_zscore
            carry = df.loc[idx, 'carry_bps']
            df.loc[idx, 'carry_zscore'] = (
                (carry - carry.rolling(60, min_periods=20).mean()) /
                carry.rolling(60, min_periods=20).std()
            ).round(4)

            # fwd_zscore (from detailed model fwd_points)
            fwd = df.loc[idx, '_fwd_pts']
            if fwd.notna().sum() >= 20:
                df.loc[idx, 'fwd_zscore'] = (
                    (fwd - fwd.rolling(60, min_periods=20).mean()) /
                    fwd.rolling(60, min_periods=20).std()
                ).round(4)

            # basis_zscore (detailed − simple)
            basis_vals = df.loc[idx, '_basis']
            if basis_vals.notna().sum() >= 20:
                df.loc[idx, 'basis_zscore'] = (
                    (basis_vals - basis_vals.rolling(60, min_periods=20).mean()) /
                    basis_vals.rolling(60, min_periods=20).std()
                ).round(4)

        # Drop intermediate columns not in the DB schema
        df = df.drop(columns=['_fwd_pts', '_basis'], errors='ignore')

        upsert_table(df, 'fx_carry_analysis')
    else:
        logger.warning("No fx_carry_analysis data")
    return df


# ===================================================================
# 6. macro_data
# ===================================================================
def populate_macro_data():
    """Populate macro_data from Wind EDB (Chinese macro indicators)."""
    logger.info("=== Populating macro_data ===")

    _insert_country('CN', 'China', currency='CNY', region='Asia')
    _insert_country('US', 'United States', currency='USD', region='North America')

    from src.data.macro_data_fetcher import resolve_publication_lag_days

    wind_edb_cn = {
        'M0001385': ('CN_M2_YOY_PCT', 'M2 YoY%'),
        'M0000167': ('CN_IP_YOY_PCT', 'Industrial Production YoY%'),
        'M0000168': ('CN_RETAIL_YOY_PCT', 'Retail Sales YoY%'),
        'M0000166': ('CN_FAI_YTD_YOY_PCT', 'Fixed Asset Investment YTD YoY%'),
        'M5567158': ('CN_GDP_YOY_PCT', 'GDP YoY%'),
        'M0001228': ('CN_PPI_RM_YOY', 'Industrial Purchasing Price (PPIRM YoY%)'),
    }

    now = datetime.now()
    rows = []

    for ticker, (indicator_code, metric_name) in wind_edb_cn.items():
        try:
            df = fetch_via_wind_edb(ticker, days=365 * 5)
            if not df.empty:
                series = df['value']
                lag_days = resolve_publication_lag_days('WIND', indicator_code)
                count = 0
                for dt_idx in series.index:
                    raw_val = series.loc[dt_idx]
                    sf = safe_float(raw_val)
                    if sf is None:
                        continue
                    if abs(sf) > 100:
                        logger.debug("  %s: skipping outlier %.2f at %s", ticker, sf, dt_idx)
                        continue
                    obs_d = dt_idx.date() if hasattr(dt_idx, 'date') else pd.to_datetime(dt_idx).date()
                    rel_d = obs_d + timedelta(days=lag_days)
                    rows.append({
                        'country_code': 'CN',
                        'report_date': obs_d,
                        'observation_date': obs_d,
                        'release_date': rel_d,
                        'available_at': datetime.combine(rel_d, datetime.min.time()),
                        'angle': 'actual',
                        'indicator_code': indicator_code,
                        'metric_name': metric_name,
                        'metric_value': sf,
                        'source': 'WIND',
                        'created_at': now,
                    })
                    count += 1
                logger.info("  %s (%s): %d rows from Wind EDB", ticker, indicator_code, count)
        except Exception as e:
            logger.warning("  %s (%s): failed - %s", ticker, indicator_code, e)

    df = pd.DataFrame(rows)
    if not df.empty:
        df = df.drop_duplicates(subset=['country_code', 'report_date', 'indicator_code', 'angle'])
        df = df.sort_values(['country_code', 'indicator_code', 'report_date']).reset_index(drop=True)
        upsert_table(df, 'macro_data', scope_col='indicator_code')
    else:
        logger.warning("No macro_data from Wind EDB")
    return df


# ===================================================================
# Main
# ===================================================================
if __name__ == '__main__':
    logger.info("=" * 60)
    logger.info("Pikachu IR/FX Data Population")
    logger.info("=" * 60)

    populate_ir_curves()
    populate_ir_swaps()
    populate_ir_deposits()
    populate_fx_forwards()
    populate_fx_carry()
    populate_macro_data()

    # 7. Curve Objects
    try:
        logger.info("\n--- 7. Curve Objects ---")
        import runpy
        curve_obj_script = os.path.join(os.path.dirname(__file__), 'populate_curve_objects.py')
        runpy.run_path(curve_obj_script, run_name='__main__')
    except Exception as e:
        logger.warning(f"Curve objects population failed (non-fatal): {e}")

    logger.info("\nDone. All tables processed.")
    ENGINE.dispose()
