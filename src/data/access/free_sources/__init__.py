"""Governed free external data source adapters for Pikachu UnifiedDAO.

Datasets covered:
  - ``free.fred``        : Federal Reserve Economic Data (FRED)
  - ``free.ken_french``  : Kenneth R. French Data Library (FF3, FF5, Momentum, 49 Industries)
  - ``free.sec_edgar``   : SEC EDGAR filings & standardized XBRL companyfacts
  - ``free.shiller``     : Robert Shiller US equity/CAPE historical dataset (1871+)
  - ``free.us_treasury`` : US Treasury daily par yield curve rates
  - ``free.kaggle``      : Kaggle REST API v1 dataset downloader & Parquet registry
  - ``free.crypto``      : Crypto spot OHLCV (Binance public API + Coinbase Exchange fallback)
  - ``free.finra``       : FINRA bi-weekly consolidated short interest & RegSHO daily short volume
  - ``free.cftc_cot``    : CFTC Commitment of Traders (TFF, Disaggregated, Legacy)
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Sequence

from sqlalchemy.engine import Engine

from ..types import RefreshJobResult
from .cftc_cot import CFTC_CONTRACT_CATALOG, ensure_cftc_cot_tables, refresh_cftc_cot
from .crypto import CRYPTO_DEFAULT_PAIRS, ensure_crypto_tables, refresh_crypto
from .finra import FINRA_DEFAULT_SYMBOLS, ensure_finra_tables, refresh_finra
from .fred import FRED_DEFAULT_CATALOG, ensure_fred_tables, refresh_fred
from .kaggle_source import ensure_kaggle_tables, load_kaggle_table, refresh_kaggle, resolve_kaggle_credentials
from .ken_french import KEN_FRENCH_CATALOG, ensure_ken_french_tables, refresh_ken_french
from .lse_options import (
    LSE_OPTIONS_DEFAULT_UNDERLYINGS,
    build_iv_surface_from_lse_chain,
    ensure_lse_options_tables,
    normalize_option_underlying,
    refresh_lse_options_chain,
    resolve_lse_api_key,
)
from .sec_edgar import SEC_DEFAULT_TICKERS, ensure_sec_edgar_tables, refresh_sec_edgar
from .shiller import ensure_shiller_tables, refresh_shiller
from .us_treasury import ensure_us_treasury_tables, refresh_us_treasury

FREE_DATASET_IDS: tuple[str, ...] = (
    "free.fred",
    "free.ken_french",
    "free.sec_edgar",
    "free.shiller",
    "free.us_treasury",
    "free.kaggle",
    "free.crypto",
    "free.finra",
    "free.cftc_cot",
    "free.lse_options_chain",
)


def ensure_all_free_tables(engine: Engine) -> None:
    """Idempotently create all governed free-source tables on MariaDB or SQLite."""
    ensure_fred_tables(engine)
    ensure_ken_french_tables(engine)
    ensure_sec_edgar_tables(engine)
    ensure_shiller_tables(engine)
    ensure_us_treasury_tables(engine)
    ensure_kaggle_tables(engine)
    ensure_crypto_tables(engine)
    ensure_finra_tables(engine)
    ensure_cftc_cot_tables(engine)
    ensure_lse_options_tables(engine)


def dispatch_free_source_refresh(
    dataset_id: str,
    engine: Engine,
    *,
    symbols: Sequence[str] | None = None,
    start: date | None = None,
    end: date | None = None,
    raw_root: Path | str | None = None,
) -> RefreshJobResult:
    """Route a ``free.*`` refresh request to its dedicated governed adapter."""
    ds = dataset_id.strip().lower()
    if ds == "free.fred":
        return refresh_fred(engine, start=start, end=end, symbols=symbols, raw_root=raw_root)
    if ds == "free.ken_french":
        return refresh_ken_french(engine, symbols=symbols, raw_root=raw_root)
    if ds == "free.sec_edgar":
        return refresh_sec_edgar(engine, start=start, symbols=symbols, raw_root=raw_root)
    if ds == "free.shiller":
        return refresh_shiller(engine, raw_root=raw_root)
    if ds == "free.us_treasury":
        start_yr = start.year if start else 2010
        end_yr = end.year if end else None
        return refresh_us_treasury(
            engine, start_year=start_yr, end_year=end_yr, symbols=symbols, raw_root=raw_root
        )
    if ds == "free.kaggle":
        return refresh_kaggle(engine, symbols=symbols, raw_root=raw_root)
    if ds == "free.crypto":
        return refresh_crypto(engine, start=start, end=end, symbols=symbols, raw_root=raw_root)
    if ds == "free.finra":
        return refresh_finra(engine, start=start, end=end, symbols=symbols, raw_root=raw_root)
    if ds == "free.cftc_cot":
        return refresh_cftc_cot(engine, start=start, symbols=symbols, raw_root=raw_root)
    if ds == "free.lse_options_chain":
        return refresh_lse_options_chain(engine, symbols=symbols, raw_root=raw_root)
    raise ValueError(f"Unsupported free data source dataset_id: {dataset_id!r}")


__all__ = [
    "CFTC_CONTRACT_CATALOG",
    "CRYPTO_DEFAULT_PAIRS",
    "FINRA_DEFAULT_SYMBOLS",
    "FRED_DEFAULT_CATALOG",
    "FREE_DATASET_IDS",
    "KEN_FRENCH_CATALOG",
    "LSE_OPTIONS_DEFAULT_UNDERLYINGS",
    "SEC_DEFAULT_TICKERS",
    "build_iv_surface_from_lse_chain",
    "dispatch_free_source_refresh",
    "ensure_all_free_tables",
    "ensure_cftc_cot_tables",
    "ensure_crypto_tables",
    "ensure_finra_tables",
    "ensure_fred_tables",
    "ensure_kaggle_tables",
    "ensure_ken_french_tables",
    "ensure_lse_options_tables",
    "ensure_sec_edgar_tables",
    "ensure_shiller_tables",
    "ensure_us_treasury_tables",
    "load_kaggle_table",
    "normalize_option_underlying",
    "refresh_cftc_cot",
    "refresh_crypto",
    "refresh_finra",
    "refresh_fred",
    "refresh_kaggle",
    "refresh_lse_options_chain",
    "resolve_lse_api_key",
    "refresh_ken_french",
    "refresh_sec_edgar",
    "refresh_shiller",
    "refresh_us_treasury",
    "resolve_kaggle_credentials",
]
