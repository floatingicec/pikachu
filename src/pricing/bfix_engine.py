from typing import Optional, Any
import pandas as pd
import numpy as np
from datetime import datetime, time
import logging

logger = logging.getLogger(__name__)


def _statsmodels_api():
    """Load the optional heavy regression dependency only when fitting models."""
    import statsmodels.api as sm

    return sm

# CFETS Basket Weights (Latest PBOC CFETS RMB Currency Basket - Bloomberg CIX Formula)
# Scale factor: 110.1252646566
BASKET_WEIGHTS = {
    "USD": 0.18306791,
    "EUR": 0.178618846,
    "KRW": 0.084557506,
    "JPY": 0.081182352,
    "AUD": 0.054093213,
    "MYR": 0.051466544,
    "RUB": 0.05040076,
    "HKD": 0.040565282,
    "THB": 0.03640688,
    "SGD": 0.029977835,
    "SAR": 0.028508432,
    "MXN": 0.02782767,
    "GBP": 0.027365948,
    "AED": 0.026117158,
    "CAD": 0.024332619,
    "CHF": 0.01467956,
    "ZAR": 0.013956757,
    "PLN": 0.011876612,
    "TRY": 0.011499902,
    "NZD": 0.005432313,
    "SEK": 0.005070452,
    "HUF": 0.004648021,
    "DKK": 0.004456066,
    "NOK": 0.002792264,
    "MOP": 0.001099096,
}

NDF_FALLBACK_MAPPING = {
    'KRW': 'KWN+1M Curncy',
    'MYR': 'MRN+1M Curncy',
    'PHP': 'PPN+1M Curncy',
    'IDR': 'IHN+1M Curncy',
    'INR': 'IRN+1M Curncy',
}

_CCY_USD_QUOTES = frozenset({"EUR", "GBP", "AUD", "NZD"})


def get_bfix_tickers() -> dict:
    """Return dictionary of F043 and F193 tickers for all non-USD basket currencies + RMB."""
    tickers = {}

    # Handle RMB exception
    tickers['CNY'] = {'base': 'CNY F043 Curncy', 'curr': 'CNH F193 Curncy'}

    # Handle standard CFETS basket currencies (USD is base numeraire 1.0)
    for ccy in BASKET_WEIGHTS.keys():
        if ccy == "USD":
            continue
        tickers[ccy] = {'base': f'{ccy} F043 Curncy', 'curr': f'{ccy} F193 Curncy'}

    return tickers

def update_bfix_db(target_date: Optional[Any] = None, *, data_access=None):
    """
    Refresh F043/F193 inputs through the DAO and publish a complete snapshot.
    """
    from src.data import dao
    from src.data.access import BfixPriceRecord, BfixSnapshotPublishRequest

    access = data_access or dao
    
    if target_date is None:
        target_date = datetime.now().date()
    else:
        target_date = pd.Timestamp(target_date).date()
        
    tickers_map = get_bfix_tickers()
    
    # Collect all required tickers
    all_tickers = set()
    for ccy, ts in tickers_map.items():
        all_tickers.add(ts['base'])
        all_tickers.add(ts['curr'])
        
    # Also collect fallback NDF tickers just in case
    for ndf_t in NDF_FALLBACK_MAPPING.values():
        all_tickers.add(ndf_t)
        
    tickers_list = list(all_tickers)
    
    start_d = target_date - pd.Timedelta(days=5)
    frame = access.market.history(
        symbols=tuple(sorted(tickers_list)),
        start=start_d,
        end=target_date,
        fields=("close_price",),
    ).require_usable()
        # DAO returns pivoted (wide) format; normalise to long/tidy
    if not {"trade_date", "symbol", "close_price"}.issubset(frame.columns):
        from src.data.access import pivoted_to_long
        frame = pivoted_to_long(frame)
    required = {"trade_date", "symbol", "close_price"}
    required_market_tickers = {
        ticker for ticker_pair in tickers_map.values() for ticker in ticker_pair.values()
    }
    if required.issubset(frame.columns):
        clean = frame.loc[:, list(required)].copy()
    elif required_market_tickers.issubset(frame.columns):
        # The current public market-history contract is wide (date index,
        # ticker columns).  Convert it at this boundary so BFix keeps its
        # natural-key processing without depending on a retired long frame.
        clean = (
            frame.loc[:, sorted(required_market_tickers)]
            .rename_axis("trade_date")
            .stack(future_stack=True)
            .rename("close_price")
            .rename_axis(index=["trade_date", "symbol"])
            .reset_index()
        )
    else:
        missing_columns = sorted(required.difference(frame.columns))
        raise RuntimeError(
            "Canonical BFix history is missing columns: "
            + ", ".join(missing_columns)
        )
    clean["trade_date"] = pd.to_datetime(clean["trade_date"])
    clean["close_price"] = pd.to_numeric(clean["close_price"], errors="coerce")
    clean = clean.dropna(subset=["trade_date", "symbol", "close_price"])
    latest_prices = (
        clean.sort_values("trade_date")
        .drop_duplicates("symbol", keep="last")
        .set_index("symbol")["close_price"]
        .to_dict()
    )

    records = []
    incomplete = []
    for ccy, tickers in tickers_map.items():
        base = latest_prices.get(tickers["base"])
        current = latest_prices.get(tickers["curr"])
        used_ndf = False
        if (
            (base is None or current is None)
            and ccy in NDF_FALLBACK_MAPPING
        ):
            ndf = latest_prices.get(NDF_FALLBACK_MAPPING[ccy])
            if ndf is not None:
                base = ndf if base is None else base
                current = ndf if current is None else current
                used_ndf = True
        if base is None or current is None:
            incomplete.append(ccy)
            continue
        records.append(
            BfixPriceRecord(
                currency=ccy,
                f043_base_price=float(base),
                f193_curr_price=float(current),
                is_ndf_fallback=used_ndf,
            )
        )
    if incomplete:
        raise RuntimeError(
            "Canonical BFix basket is incomplete for: " + ", ".join(incomplete)
        )
    return access.datasets.publish_bfix_snapshot(
        BfixSnapshotPublishRequest(
            target_date=target_date,
            records=tuple(records),
        )
    )

def load_bfix_from_db(
    target_date: Optional[Any] = None,
    *,
    data_access=None,
) -> Optional[dict]:
    """
    Load F043 and F193 prices from the CFETS SQL DB for the given date.
    Returns: dict { 'EUR': {'base': X, 'curr': Y, 'ndf': bool}, ... }
    """
    from src.data import dao

    access = data_access or dao
    
    if target_date is None:
        target_date = datetime.now().date()
    else:
        target_date = pd.Timestamp(target_date).date()
        
    df = access.datasets.load(
        "fx.bfix.snapshot",
        filters={"target_date": target_date},
    ).require_usable()
    required = {
        "currency",
        "f043_base_price",
        "f193_curr_price",
        "is_ndf_fallback",
    }
    missing = sorted(required.difference(df.columns))
    if missing:
        raise RuntimeError(
            "Canonical BFix snapshot is missing columns: " + ", ".join(missing)
        )

    result = {
        row['currency']: {
            'base': float(row['f043_base_price']),
            'curr': float(row['f193_curr_price']),
            'ndf': bool(row['is_ndf_fallback'])
        }
        for _, row in df.iterrows()
    }
    return result


def get_latest_bfix_date(*, data_access=None) -> Optional[str]:
    """Return latest canonical bfix_date (YYYY-MM-DD) stored in bfix_prices."""
    from sqlalchemy import text
    from src.data import dao

    access = data_access or dao
    try:
        with access.canonical_connection() as conn:
            val = conn.execute(text("SELECT MAX(bfix_date) FROM bfix_prices")).scalar()
        if val is not None:
            return pd.Timestamp(val).strftime("%Y-%m-%d")
    except Exception as exc:
        logger.debug("Could not query latest bfix_date: %s", exc)
    return None


def load_bfix_with_fallback(
    target_date: Optional[Any] = None,
    *,
    data_access=None,
) -> tuple[Optional[str], Optional[dict]]:
    """Load BFIX snapshot for target_date, falling back to latest fixing <= target_date cleanly."""
    from sqlalchemy import text
    from src.data import dao

    access = data_access or dao
    req_date = datetime.now().date() if target_date is None else pd.Timestamp(target_date).date()
    try:
        exact = load_bfix_from_db(req_date, data_access=access)
        if exact:
            return req_date.strftime("%Y-%m-%d"), exact
    except Exception:
        pass

    try:
        with access.canonical_connection() as conn:
            resolved = conn.execute(
                text("SELECT MAX(bfix_date) FROM bfix_prices WHERE bfix_date <= :dt"),
                {"dt": req_date},
            ).scalar()
            if resolved is None:
                resolved = conn.execute(text("SELECT MAX(bfix_date) FROM bfix_prices")).scalar()
            if resolved is None:
                return None, None
            rows = conn.execute(
                text(
                    "SELECT currency, f043_base_price, f193_curr_price, is_ndf_fallback "
                    "FROM bfix_prices WHERE bfix_date = :dt"
                ),
                {"dt": resolved},
            ).fetchall()
        if not rows:
            return None, None
        data_dict = {
            str(r[0]): {
                "base": float(r[1]),
                "curr": float(r[2]),
                "ndf": bool(r[3]),
            }
            for r in rows
        }
        return pd.Timestamp(resolved).strftime("%Y-%m-%d"), data_dict
    except Exception as exc:
        logger.warning("Fallback BFIX query failed: %s", exc)
        return None, None


def load_bfix_history(currency: str = "CNY", limit: int = 60, *, data_access=None) -> pd.DataFrame:
    """Load historical F043/F193 fixing trajectory for a currency from bfix_prices."""
    from sqlalchemy import text
    from src.data import dao

    access = data_access or dao
    ccy = str(currency or "CNY").strip().upper()
    try:
        with access.canonical_connection() as conn:
            rows = conn.execute(
                text(
                    "SELECT bfix_date, f043_base_price, f193_curr_price "
                    "FROM bfix_prices WHERE currency = :ccy "
                    "ORDER BY bfix_date DESC LIMIT :lim"
                ),
                {"ccy": ccy, "lim": int(limit)},
            ).fetchall()
        if not rows:
            return pd.DataFrame()
        df = pd.DataFrame(rows, columns=["bfix_date", "f043_base_price", "f193_curr_price"])
        df["bfix_date"] = pd.to_datetime(df["bfix_date"])
        return df.sort_values("bfix_date").reset_index(drop=True)
    except Exception as exc:
        logger.debug("Failed loading BFIX history for %s: %s", ccy, exc)
        return pd.DataFrame()

def determine_market_status() -> str:
    """
    Determines the market status (PRE, OPEN, AFT) based on current time.
    - PRE: 03:00 to 09:30
    - OPEN: 09:30 to 16:30
    - AFT: 16:30 to 03:00 (crosses midnight)
    """
    now = datetime.now().time()
    
    if time(3, 0) <= now < time(9, 30):
        return "PRE"
    elif time(9, 30) <= now < time(16, 30):
        return "OPEN"
    else:
        # Time is from 16:30 to 23:59:59 OR 00:00 to 02:59:59
        return "AFT"

def calculate_basket_change(current_prices: dict, base_prices: dict):
    """
    Calculates the change in the basket based on the CFETS components.
    Prices should be in a dictionary with the currency code as key (e.g. 'EUR').
    current_prices: live BDP prices.
    base_prices: BDH base prices (e.g. from previous day close).
    """
    product = 1.0
    for ccy, weight in BASKET_WEIGHTS.items():
        if ccy in current_prices and ccy in base_prices:
            curr = current_prices[ccy]
            base = base_prices[ccy]
            if base != 0:
                # The fixing model calculates component contribution as (curr / base)^weight
                # where prices are typically 1/USDCCY (except for things like EUR, GBP which are inverted)
                # Need consistent handling here - assuming inputs are properly normalized as passed
                comp_return = (curr / base) ** weight
                product *= comp_return
    
    basket_change = (product - 1) * 10000 
    return basket_change

def fit_regression_models(historical_data: pd.DataFrame):
    """
    historical_data expects a DataFrame with columns:
    'Fixing_Change', 'Basket_Change', 'Dummy_Variables' (seasonality).
    
    Returns standard parameters for models (alpha, betas).
    """
    sm = _statsmodels_api()
    results = {}
    
    # 1M WO I (no intercept) window=21 days typically
    y_1m = historical_data['Fixing_Change'][-21:]
    x_1m = historical_data[['Basket_Change', 'Seasonality']][-21:]
    model_wo_i = sm.OLS(y_1m, x_1m).fit()
    results['1M_WO_I'] = {
        'beta_basket': model_wo_i.params.get('Basket_Change', 0)
    }
    
    # With Intercept (1M)
    x_1m_with_i = sm.add_constant(x_1m)
    model_with_i = sm.OLS(y_1m, x_1m_with_i).fit()
    results['With_Intercept'] = {
        'alpha': model_with_i.params.get('const', 0),
        'beta_basket': model_with_i.params.get('Basket_Change', 0)
    }
    
    # 5D with intercept
    y_5d = historical_data['Fixing_Change'][-5:]
    x_5d = historical_data[['Basket_Change', 'Seasonality']][-5:]
    x_5d_with_i = sm.add_constant(x_5d)
    model_5d = sm.OLS(y_5d, x_5d_with_i).fit()
    results['5D_With_Intercept'] = {
        'alpha': model_5d.params.get('const', 0),
        'beta_basket': model_5d.params.get('Basket_Change', 0)
    }
    
    return results

def compute_fixing_predictions(live_basket_change: float, coefficients: dict, previous_close: float):
    """
    Computes fixing model predictions for the various models based on regression coefficients.
    """
    predictions = {}

    pred_1m_wo_i = live_basket_change * coefficients['1M_WO_I']['beta_basket']
    predictions['1M_WO_I'] = previous_close + (pred_1m_wo_i / 10000)

    pred_with_i = coefficients['With_Intercept']['alpha'] + (live_basket_change * coefficients['With_Intercept']['beta_basket'])
    predictions['With_Intercept'] = previous_close + (pred_with_i / 10000)

    pred_5d_with_i = coefficients['5D_With_Intercept']['alpha'] + (live_basket_change * coefficients['5D_With_Intercept']['beta_basket'])
    predictions['5D_With_Intercept'] = previous_close + (pred_5d_with_i / 10000)

    return predictions


def compute_cfets_parity(prev_close: float, prev_mid: float, cfets_stable: float,
                          weight_a: float, weight_b: float, beta: float,
                          target_parity: float = None) -> dict:
    """
    Compute CFETS parity using the 3-component model (all internal calculations in basis points).

    Formula:
        Î”Parity (bps) = Market_Factor + Basket_Factor + CCF

    Where:
        Market_Factor (bps) = (Close_t-1 - Parity_t-1) Ã— weight_a Ã— 10000
        Basket_Factor (bps) = (CFETS_stable - Parity_t-1) Ã— weight_b Ã— beta
        Predicted_Parity    = Parity_t-1 + (Market_Factor + Basket_Factor) / 10000
        CCF (bps)           = (target_parity - Predicted_Parity) Ã— 10000 (if target provided)

    Args:
        prev_close: Previous day close price
        prev_mid: Previous day mid/central parity
        cfets_stable: CFETS stable reference rate
        weight_a: Market factor weight
        weight_b: Basket factor weight
        beta: Basket adjustment coefficient
        target_parity: The actual fixing to back-calculate the implied CCF residual

    Returns:
        dict with predicted_parity, market_bps, basket_bps, ccf_bps, etc.
    """
    if prev_close <= 0 or prev_mid <= 0 or cfets_stable <= 0:
        raise ValueError(f"All FX input rates must be strictly positive: prev_close={prev_close}, prev_mid={prev_mid}, cfets_stable={cfets_stable}")

    # 1. Market Factor in bps
    market_bps = (prev_close - prev_mid) * weight_a * 10000.0

    # 2. Basket Factor in bps
    basket_bps = (cfets_stable - prev_mid) * 10000.0 * weight_b * beta

    # 3. Model-Predicted Parity (decoupled from actual target_parity)
    predicted_parity = prev_mid + (market_bps + basket_bps) / 10000.0

    # 4. Implied Counter-Cyclical Factor (Residual: Actual Target - Model Predicted)
    ccf_bps = 0.0
    if target_parity is not None:
        ccf_bps = (float(target_parity) - predicted_parity) * 10000.0

    return {
        "predicted_parity": predicted_parity,
        "target_parity": float(target_parity) if target_parity is not None else None,
        "market_bps": market_bps,
        "basket_bps": basket_bps,
        "ccf_bps": ccf_bps,
        "market_yuan": market_bps / 10000.0,
        "basket_yuan": basket_bps / 10000.0,
        "ccf_yuan": ccf_bps / 10000.0,
    }


def _normalize_market_wide(frame: Optional[pd.DataFrame]) -> pd.DataFrame:
    """Convert either wide or long DAO market.history frames to date-indexed wide float DataFrame."""
    if frame is None or frame.empty:
        return pd.DataFrame()
    if {"trade_date", "symbol", "close_price"}.issubset(frame.columns):
        work = frame.copy()
        work["trade_date"] = pd.to_datetime(work["trade_date"], errors="coerce")
        work["close_price"] = pd.to_numeric(work["close_price"], errors="coerce")
        work = work.dropna(subset=["trade_date", "symbol", "close_price"])
        if work.empty:
            return pd.DataFrame()
        piv = work.pivot_table(
            index="trade_date", columns="symbol", values="close_price", aggfunc="last"
        ).sort_index()
        piv.index = pd.to_datetime(piv.index).normalize()
        return piv
    work = frame.apply(pd.to_numeric, errors="coerce")
    work.index = pd.to_datetime(work.index, errors="coerce")
    work = work.loc[work.index.notna()].sort_index()
    work.index = work.index.normalize()
    return work


def _read_dao_history(
    access: Any,
    symbols: tuple[str, ...],
    start_d: Any,
    end_d: Any,
    *,
    allow_ingest: bool = False,
    force_refresh: bool = False,
) -> pd.DataFrame:
    """Read market history via ``ensure_history`` (canonical-only when ``allow_ingest=False``)."""
    ensure_fn = getattr(access.market, "ensure_history", None)
    if callable(ensure_fn):
        res = ensure_fn(
            symbols,
            start=start_d,
            end=end_d,
            fields=("close_price",),
            allow_ingest=allow_ingest,
            force_refresh=force_refresh,
        )
    else:
        res = access.market.history(
            symbols=symbols,
            start=start_d,
            end=end_d,
            fields=("close_price",),
        )
    frame = getattr(res, "data", None) if not isinstance(res, pd.DataFrame) else res
    return _normalize_market_wide(frame)


# Backward-compatible alias for any callers importing the previous helper name.
_read_dao_history_readonly = _read_dao_history


def load_pboc_parity_defaults(
    target_date: Optional[Any] = None,
    *,
    data_access=None,
    allow_ingest: Optional[bool] = None,
    force_refresh: bool = False,
) -> dict:
    """Load real DAO-backed defaults for the 3-component PBOC Parity Predictor.

    Strict Zero-Mock: never returns hardcoded fallback prices (e.g. 7.2000).
    For live loads (``target_date is None`` or ``>= today``), automatically
    delta-refreshes stale/missing CFETS F043/F193 and fixing tickers via
    ``ensure_history`` unless ``allow_ingest=False`` is explicitly passed.
    """
    from src.data import dao

    access = data_access or dao
    today_d = datetime.now().date()
    req_date = today_d if target_date is None else pd.Timestamp(target_date).date()
    start_d = req_date - pd.Timedelta(days=14)
    eff_ingest = (target_date is None or req_date >= today_d) if allow_ingest is None else bool(allow_ingest)

    tickers_map = get_bfix_tickers()
    cny_spot_candidates = ("CNY F043 Curncy", "USDCNY Curncy", "CNY Curncy", "CNH F193 Curncy")
    # Official CFETS/PBOC USD/CNY central parity fixing (never mix with Bloomberg survey FCCNYFIX Index)
    fixing_candidates = ("CNYMUSD Index", "CNYMUSD Curncy")
    survey_candidates = ("FCCNYFIX Index",)

    all_syms: list[str] = list(dict.fromkeys([*cny_spot_candidates, *fixing_candidates, *survey_candidates]))
    for ccy, ts in tickers_map.items():
        if ccy == "CNY":
            continue
        all_syms.extend([ts["base"], ts["curr"]])

    wide = pd.DataFrame()
    try:
        wide = _read_dao_history(
            access,
            tuple(dict.fromkeys(all_syms)),
            start_d,
            req_date,
            allow_ingest=eff_ingest,
            force_refresh=force_refresh,
        )
    except Exception as exc:
        logger.debug("DAO read failed in load_pboc_parity_defaults: %s", exc)
        wide = pd.DataFrame()

    bfix_snap_dt, bfix_snap = load_bfix_with_fallback(req_date, data_access=access)

    # Identify all dates up to req_date where CNY spot or fixing data exists
    available_dates: set[pd.Timestamp] = set()
    for sym in (*cny_spot_candidates, *fixing_candidates):
        if sym in wide.columns:
            s = wide[sym].dropna()
            s = s[s.index.date <= req_date]
            available_dates.update(s.index)

    if not available_dates:
        return {
            "prev_close": None,
            "prev_mid": None,
            "cfets_stable": None,
            "target_parity": None,
            "as_of_date": None,
            "basket_move_bps": None,
            "basket_coverage": 0.0,
            "sources": {},
            "status": "UNAVAILABLE",
            "message": "No canonical CNY or PBOC fixing observations available in Unified DAO.",
        }

    sorted_dates = sorted(available_dates)
    as_of_ts = sorted_dates[-1]
    as_of_iso = as_of_ts.strftime("%Y-%m-%d")
    prev_ts = sorted_dates[-2] if len(sorted_dates) >= 2 else as_of_ts

    def _pick_at(sym_list: tuple[str, ...], ts_target: pd.Timestamp) -> tuple[Optional[float], Optional[str]]:
        for sym in sym_list:
            if sym in wide.columns:
                s = wide[sym].dropna()
                s_le = s[s.index <= ts_target]
                if not s_le.empty and float(s_le.iloc[-1]) > 0:
                    return float(s_le.iloc[-1]), sym
        return None, None

    sources: dict[str, str] = {}

    prev_close_val, prev_close_src = _pick_at(cny_spot_candidates, prev_ts)
    if prev_close_val is None or prev_close_src is None:
        return {
            "prev_close": None,
            "prev_mid": None,
            "cfets_stable": None,
            "target_parity": None,
            "as_of_date": as_of_iso,
            "basket_move_bps": None,
            "basket_coverage": 0.0,
            "sources": {},
            "status": "UNAVAILABLE",
            "message": f"Canonical CNY close is unavailable on or before {as_of_iso}.",
        }
    prev_close = round(prev_close_val, 4)
    sources["prev_close"] = f"{prev_close_src} ({prev_ts.strftime('%Y-%m-%d')})"

    prev_mid_val, prev_mid_src = _pick_at(fixing_candidates, prev_ts)
    if prev_mid_val is None:
        prev_mid_val, prev_mid_src = _pick_at(("CNY F043 Curncy",), prev_ts)
        if prev_mid_val is None and bfix_snap and "CNY" in bfix_snap and bfix_snap["CNY"].get("base"):
            prev_mid_val = float(bfix_snap["CNY"]["base"])
            prev_mid_src = f"bfix_prices:CNY ({bfix_snap_dt})"
    if prev_mid_val is None or prev_mid_src is None:
        return {
            "prev_close": prev_close,
            "prev_mid": None,
            "cfets_stable": None,
            "target_parity": None,
            "as_of_date": as_of_iso,
            "basket_move_bps": None,
            "basket_coverage": 0.0,
            "sources": sources,
            "status": "UNAVAILABLE",
            "message": f"Canonical PBOC central parity fixing is unavailable on or before {as_of_iso}.",
        }
    prev_mid = round(prev_mid_val, 4)
    sources["prev_mid"] = (
        prev_mid_src if "bfix_prices" in prev_mid_src else f"{prev_mid_src} ({prev_ts.strftime('%Y-%m-%d')})"
    )

    # Actual published PBOC fixing on as_of_date (strictly exact date match; None if not yet published)
    target_parity: Optional[float] = None
    for f_sym in fixing_candidates:
        if f_sym in wide.columns and as_of_ts in wide.index:
            val = wide.at[as_of_ts, f_sym]
            if pd.notna(val) and float(val) > 0:
                target_parity = round(float(val), 4)
                sources["target_parity"] = f"{f_sym} ({as_of_iso})"
                break

    # Optional Bloomberg fixing survey estimate (informational only; never substituted for real mid)
    survey_mid: Optional[float] = None
    for s_sym in survey_candidates:
        if s_sym in wide.columns and as_of_ts in wide.index:
            s_val = wide.at[as_of_ts, s_sym]
            if pd.notna(s_val) and float(s_val) > 0:
                survey_mid = round(float(s_val), 4)
                sources["survey_mid"] = f"{s_sym} ({as_of_iso})"
                break

    # Compute CFETS-stable USD/CNY reference from F043 -> F193 weighted overnight move
    total_weight = float(sum(BASKET_WEIGHTS.values()))
    covered_weight = 0.0
    product = 1.0
    non_usd_covered = 0

    for ccy, weight in BASKET_WEIGHTS.items():
        if ccy == "USD":
            covered_weight += float(weight)
            continue

        base_sym = f"{ccy} F043 Curncy"
        curr_sym = f"{ccy} F193 Curncy"
        base_px: Optional[float] = None
        curr_px: Optional[float] = None

        if base_sym in wide.columns and curr_sym in wide.columns and as_of_ts in wide.index:
            b_val = wide.at[as_of_ts, base_sym]
            c_val = wide.at[as_of_ts, curr_sym]
            if pd.notna(b_val) and pd.notna(c_val) and float(b_val) > 0 and float(c_val) > 0:
                base_px = float(b_val)
                curr_px = float(c_val)

        if (base_px is None or curr_px is None) and bfix_snap and bfix_snap_dt == as_of_iso and ccy in bfix_snap:
            b_snap = float(bfix_snap[ccy].get("base", 0.0))
            c_snap = float(bfix_snap[ccy].get("curr", 0.0))
            if b_snap > 0 and c_snap > 0:
                base_px = b_snap
                curr_px = c_snap

        if base_px is None or curr_px is None:
            continue

        # Exact quote-convention sign handling:
        # CCY/USD (EUR, GBP, AUD, NZD): falling spot => stronger USD => higher USD/CNY stable ref
        # USD/CCY (all others): rising spot => stronger USD => higher USD/CNY stable ref
        usd_rel = (base_px / curr_px) if ccy in _CCY_USD_QUOTES else (curr_px / base_px)
        product *= usd_rel ** float(weight)
        covered_weight += float(weight)
        non_usd_covered += 1

    basket_coverage = round(covered_weight / total_weight, 4) if total_weight > 0 else 0.0
    basket_move_bps = round((product - 1.0) * 10000.0, 2)
    cfets_stable = round(prev_mid * product, 4)

    if non_usd_covered > 0:
        sources["cfets_stable"] = (
            f"CFETS Basket F043->F193 ({non_usd_covered}/{len(BASKET_WEIGHTS) - 1} non-USD pairs, {as_of_iso})"
        )
        status = "VALID" if basket_coverage >= 0.85 else "DEGRADED"
        msg = f"Loaded canonical DAO inputs as of {as_of_iso} ({basket_coverage * 100:.1f}% CFETS basket coverage)."
    else:
        sources["cfets_stable"] = f"prev_mid fallback (no non-USD F043/F193 pairs for {as_of_iso})"
        status = "DEGRADED"
        msg = f"Loaded CNY rates as of {as_of_iso}, but non-USD F043/F193 basket observations are absent."

    return {
        "prev_close": prev_close,
        "prev_mid": prev_mid,
        "cfets_stable": cfets_stable,
        "target_parity": target_parity,
        "survey_mid": survey_mid,
        "as_of_date": as_of_iso,
        "basket_move_bps": basket_move_bps,
        "basket_coverage": basket_coverage,
        "sources": sources,
        "status": status,
        "message": msg,
    }


def calculate_ccf(prev_close: float, prev_mid: float, basket_change_bps: float,
                  beta: float, lambda_ccf: float) -> float:
    """
    Calculate Counter-Cyclical Factor (CCF / é€†å‘¨æœŸå› å­).

    Formula:
        CCF = (Close_t-1 - Mid_t-1 - Basket_Change Ã— beta / 10000) / lambda_ccf

    Args:
        prev_close: Previous day close
        prev_mid: Previous day mid/parity
        basket_change_bps: Basket change in basis points
        beta: Basket adjustment coefficient
        lambda_ccf: Counter-cyclical coefficient

    Returns:
        CCF value
    """
    basket_effect = basket_change_bps * beta / 10000
    ccf = (prev_close - prev_mid - basket_effect) / lambda_ccf if lambda_ccf != 0 else 0.0
    return ccf


def fit_cfets_sensitivity(historical_data: pd.DataFrame, window: int = 21) -> dict:
    """
    Fit CFETS model parameters using rolling regression.

    Estimates beta (basket sensitivity) and lambda_ccf (counter-cyclical coefficient)
    from historical fixing data.

    Args:
        historical_data: DataFrame with columns ['Fixing', 'Close', 'Basket_Change', 'Prev_Mid']
        window: Rolling window size (default 21 = 1 month)

    Returns:
        dict with rolling beta, lambda_ccf, R2 series
    """
    sm = _statsmodels_api()
    df = historical_data.sort_index().copy()

    results = {
        "beta": [],
        "lambda_ccf": [],
        "r_squared": [],
        "ccf_derived": [],
        "dates": []
    }

    if len(df) < window:
        return results

    for i in range(window, len(df)):
        window_data = df.iloc[i-window:i].copy()

        if 'Fixing' not in window_data.columns or 'Basket_Change' not in window_data.columns:
            continue

        y = window_data['Fixing'].values
        x = window_data['Basket_Change'].values

        valid_mask = ~(np.isnan(y) | np.isnan(x))
        if valid_mask.sum() < 10:
            results["beta"].append(np.nan)
            results["lambda_ccf"].append(np.nan)
            results["r_squared"].append(np.nan)
            results["ccf_derived"].append(np.nan)
            results["dates"].append(df.index[i])
            continue

        y_valid = y[valid_mask]
        x_valid = x[valid_mask]

        try:
            x_with_const = sm.add_constant(x_valid)
            model = sm.OLS(y_valid, x_with_const).fit()

            beta = model.params[1] if len(model.params) > 1 else model.params[0]
            alpha = model.params[0] if len(model.params) > 1 else 0
            r_squared = model.rsquared

            # Both x and y are in bps, so beta is dimensionless
            basket_effect_bps = x_valid[-1] * beta if len(x_valid) > 0 else 0
            # CCF is the residual component from the regression intercept
            ccf_derived_bps = alpha

            lambda_est = 1.0  # CCF is now a direct residual; lambda is only for forward models

            results["beta"].append(beta)
            results["lambda_ccf"].append(lambda_est)
            results["r_squared"].append(r_squared)
            results["ccf_derived"].append(ccf_derived_bps)
            results["dates"].append(df.index[i])

        except Exception:
            results["beta"].append(np.nan)
            results["lambda_ccf"].append(np.nan)
            results["r_squared"].append(np.nan)
            results["ccf_derived"].append(np.nan)
            results["dates"].append(df.index[i])

    return results


def detect_regime_changes(historical_data: pd.DataFrame, column: str = 'Fixing',
                          cusum_threshold: float = 2.0) -> list:
    """
    Detect regime changes using CUSUM test on fixing changes.

    Args:
        historical_data: DataFrame with fixing data
        column: Column to analyze
        cusum_threshold: Threshold for CUSUM detection (in std devs)

    Returns:
        List of regime change dates
    """
    df = historical_data.sort_index().copy()

    if column not in df.columns:
        return []

    changes = df[column].diff().dropna()

    if len(changes) < 30:
        return []

    mean_change = changes.mean()
    std_change = changes.std()

    cusum = np.cumsum((changes - mean_change) / std_change if std_change != 0 else changes - mean_change)

    regime_dates = []

    threshold_crossings = np.where(np.abs(cusum) > cusum_threshold)[0]

    if len(threshold_crossings) > 0:
        crossing_diffs = np.diff(threshold_crossings)
        large_gaps = np.where(crossing_diffs > 10)[0]

        for gap_idx in large_gaps:
            regime_dates.append(df.index[threshold_crossings[gap_idx]])

    return regime_dates

