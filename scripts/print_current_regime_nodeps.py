"""
Print current macro regime using only stdlib + pymysql (pure Python).
Run:  python scripts/print_current_regime_nodeps.py
"""
import sys
import math
from datetime import date, timedelta
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pymysql
from src.core.cfg_base import sql_string, DB_USER, DB_PASSWORD, DB_SERVER, DB_PORT

DB = "pikachu_v2"


def _connect():
    return pymysql.connect(
        host=DB_SERVER, port=int(DB_PORT), user=DB_USER, password=DB_PASSWORD,
        database=DB, charset="utf8mb4",
    )


def _fetch_onecol(conn, symbols, min_date):
    """Fetch close_price timeseries for symbols from daily_prices."""
    if not symbols:
        return {}
    placeholders = ",".join(["%s"] * len(symbols))
    sql = f"""
        SELECT symbol, trade_date, CAST(close_price AS DOUBLE)
        FROM daily_prices
        WHERE symbol IN ({placeholders})
          AND field LIKE '%%OHLC%%'
          AND trade_date >= %s
        ORDER BY symbol, trade_date
    """
    params = list(symbols) + [min_date]
    with conn.cursor() as cur:
        cur.execute(sql, params)
        rows = cur.fetchall()
    result = {s: {} for s in symbols}
    for sym, d, val in rows:
        if sym in result and val is not None:
            result[sym][d] = float(val)
    return result


def _pct_change_1m(series):
    """21-trading-day return."""
    dates = sorted(series.keys())
    if len(dates) < 22:
        return 0.0
    return (series[dates[-1]] - series[dates[-22]]) / series[dates[-22]] * 100


def _pct_change_n(series, n):
    dates = sorted(series.keys())
    if len(dates) < n + 1:
        return 0.0
    return (series[dates[-1]] - series[dates[-(n+1)]]) / series[dates[-(n+1)]] * 100


def _diff_1m(series):
    """21-day absolute difference."""
    dates = sorted(series.keys())
    if len(dates) < 22:
        return 0.0
    return series[dates[-1]] - series[dates[-22]]


def _zscore(values):
    """Compute z-score of latest value against history."""
    n = len(values)
    if n < 5:
        return 0.0
    mu = sum(values) / n
    var = sum((v - mu) ** 2 for v in values) / (n - 1)
    std = math.sqrt(var) if var > 0 else 1.0
    return (values[-1] - mu) / std


def _label(z):
    if z > 1.5: return "Strong Positive"
    if z > 0.5: return "Positive"
    if z < -1.5: return "Strong Negative"
    if z < -0.5: return "Negative"
    return "Neutral"


PILLARS = []


def pillar(name, sub, z):
    PILLARS.append({"component": name, "sub_component": sub, "z_score": z})


def analyze():
    conn = _connect()
    min_date = (date.today() - timedelta(days=730)).isoformat()
    
    # ── 1. Chinese Macro ──
    try:
        sql = """
            SELECT indicator_code, report_date, CAST(metric_value AS DOUBLE)
            FROM macro_data
            WHERE country_code = 'CN' AND angle = 'actual'
              AND report_date >= %s
            ORDER BY indicator_code, report_date
        """
        with conn.cursor() as cur:
            cur.execute(sql, (min_date,))
            rows = cur.fetchall()
        ind_data = {}
        for code, d, val in rows:
            if val is None: continue
            ind_data.setdefault(code, []).append((d, float(val)))
        indicators = ["CN_CORE_CPI_YOY", "CN_PPI_RM_YOY", "CN_M2_YOY_PCT",
                      "CN_IP_YOY_PCT", "CN_RETAIL_YOY_PCT",
                      "CN_FAI_YTD_YOY_PCT", "CN_GDP_YOY_PCT"]
        labels_map = {"CN_CORE_CPI_YOY": "Core CPI",
                      "CN_PPI_RM_YOY": "PPIRM",
                      "CN_M2_YOY_PCT": "M2", "CN_IP_YOY_PCT": "IP",
                      "CN_RETAIL_YOY_PCT": "Retail", "CN_FAI_YTD_YOY_PCT": "FAI",
                      "CN_GDP_YOY_PCT": "GDP"}
        for code in indicators:
            pts = ind_data.get(code, [])
            if len(pts) < 3: continue
            vals = [v for _, v in pts]
            mom = [vals[i] - vals[i-1] for i in range(1, len(vals))]
            z = _zscore(mom) if len(mom) >= 5 else 0.0
            pillar("Chinese Macro", labels_map.get(code, code), round(z, 2))
    except Exception as e:
        print(f"  Chinese Macro ERROR: {e}")

    # ── 2. Breakeven Inflation ──
    be_tickers = ["USGGBE02 Index", "USGGBE05 Index", "USGGBE10 Index", "USGGBE30 Index"]
    be_labels = {"USGGBE02 Index": "2Y BE", "USGGBE05 Index": "5Y BE",
                 "USGGBE10 Index": "10Y BE", "USGGBE30 Index": "30Y BE"}
    raw = _fetch_onecol(conn, be_tickers, (date.today() - timedelta(days=365)).isoformat())
    for t in be_tickers:
        s = raw.get(t, {})
        if len(s) < 22: continue
        chg = _pct_change_1m(s)
        dates_s = sorted(s.keys())
        vals = [s[d] for d in dates_s]
        chgs = [(s[dates_s[i]] - s[dates_s[i-21]]) / s[dates_s[i-21]] * 100
                for i in range(21, len(dates_s))]
        z = _zscore(chgs) if len(chgs) >= 5 else 0.0
        pillar("Breakeven Inflation", be_labels[t], round(z, 2))

    # ── 3. Yield Curve ──
    yc_raw = _fetch_onecol(conn, ["USGG2YR Index", "USGG10YR Index"],
                           (date.today() - timedelta(days=365)).isoformat())
    s2 = yc_raw.get("USGG2YR Index", {})
    s10 = yc_raw.get("USGG10YR Index", {})
    common = sorted(set(s2.keys()) & set(s10.keys()))
    if len(common) >= 22:
        slopes = [s10[d] - s2[d] for d in common]
        z_slope = _zscore(slopes)
        pillar("Yield Curve", "US 2s10s Slope", round(z_slope, 2))
        y10_vals = [s10[d] for d in common]
        z_y10 = _zscore(y10_vals)
        pillar("Yield Curve", "US 10Y Yield", round(-z_y10, 2))  # inverted

    # ── 4. FX Sentiment ──
    fx_raw = _fetch_onecol(conn, ["DXY Curncy", "ASIADOLR Index"],
                           (date.today() - timedelta(days=365)).isoformat())
    for t, label in [("DXY Curncy", "DXY (USD)"), ("ASIADOLR Index", "Asia USD")]:
        s = fx_raw.get(t, {})
        if len(s) < 22: continue
        dates_s = sorted(s.keys())
        chgs = [(s[dates_s[i]] - s[dates_s[i-21]]) / s[dates_s[i-21]] * 100
                for i in range(21, len(dates_s))]
        z = -_zscore(chgs) if len(chgs) >= 5 else 0.0  # inverted
        pillar("FX Sentiment", label, round(z, 2))

    # ── 5. Credit Risk Premium ──
    cr_raw = _fetch_onecol(conn, ["LQD US Equity", "HYG US Equity", "EMB US Equity"],
                           (date.today() - timedelta(days=365)).isoformat())
    labels_cr = {"LQD US Equity": "IG (LQD)", "HYG US Equity": "HY (HYG)", "EMB US Equity": "EM (EMB)"}
    for t, label in labels_cr.items():
        s = cr_raw.get(t, {})
        if len(s) < 22: continue
        dates_s = sorted(s.keys())
        chgs = [(s[dates_s[i]] - s[dates_s[i-21]]) / s[dates_s[i-21]] * 100
                for i in range(21, len(dates_s))]
        z = _zscore(chgs) if len(chgs) >= 5 else 0.0
        pillar("Credit Risk Premium", label, round(z, 2))

    # HY-IG spread
    hyg = cr_raw.get("HYG US Equity", {})
    lqd = cr_raw.get("LQD US Equity", {})
    common_cr = sorted(set(hyg.keys()) & set(lqd.keys()))
    if len(common_cr) >= 22:
        hyg_ret = [(hyg[common_cr[i]] - hyg[common_cr[i-21]]) / hyg[common_cr[i-21]] * 100
                   for i in range(21, len(common_cr))]
        lqd_ret = [(lqd[common_cr[i]] - lqd[common_cr[i-21]]) / lqd[common_cr[i-21]] * 100
                   for i in range(21, len(common_cr))]
        spread = [h - l for h, l in zip(hyg_ret, lqd_ret)]
        z = _zscore(spread) if len(spread) >= 5 else 0.0
        pillar("Credit Risk Premium", "HY-IG Spread", round(z, 2))

    # ── 6. Financial Conditions ──
    fc_raw = _fetch_onecol(conn, ["USGG2YR Index", "USGG10YR Index", "USGGBE10 Index",
                                   "DXY Curncy", "SPX Index"],
                           (date.today() - timedelta(days=365)).isoformat())
    # Real rate inverted
    s10_fc = fc_raw.get("USGG10YR Index", {})
    be10_fc = fc_raw.get("USGGBE10 Index", {})
    common_fc = sorted(set(s10_fc.keys()) & set(be10_fc.keys()))
    if len(common_fc) >= 22:
        rr = [s10_fc[d] - be10_fc[d] for d in common_fc]
        pillar("Financial Conditions", "Real Rate (Inverted)", round(-_zscore(rr), 2))

    # DXY inverted
    dxy_fc = fc_raw.get("DXY Curncy", {})
    if len(dxy_fc) >= 22:
        ds = sorted(dxy_fc.keys())
        chgs = [(dxy_fc[ds[i]] - dxy_fc[ds[i-21]]) / dxy_fc[ds[i-21]] * 100
                for i in range(21, len(ds))]
        pillar("Financial Conditions", "DXY 1M Chg (Inverted)", round(-_zscore(chgs), 2))

    # SPX 3M
    spx_fc = fc_raw.get("SPX Index", {})
    if len(spx_fc) >= 63:
        ds = sorted(spx_fc.keys())
        rets = [(spx_fc[ds[i]] - spx_fc[ds[i-63]]) / spx_fc[ds[i-63]] * 100
                for i in range(63, len(ds))]
        pillar("Financial Conditions", "SPX 3M Return", round(_zscore(rets), 2))

    # US 2Y inverted
    s2_fc = fc_raw.get("USGG2YR Index", {})
    if len(s2_fc) >= 22:
        ds = sorted(s2_fc.keys())
        vals = [s2_fc[d] for d in ds]
        pillar("Financial Conditions", "US 2Y Yield (Inverted)", round(-_zscore(vals), 2))

    # ── 7. Vol / Risk Aversion (inverted) ──
    vol_raw = _fetch_onecol(conn, ["VIX Index", "MOVE Index", "GVZ Index"],
                            (date.today() - timedelta(days=365)).isoformat())
    labels_vol = {"VIX Index": "Equity Vol (VIX)", "MOVE Index": "Rates Vol (MOVE)",
                  "GVZ Index": "Gold Vol (GVZ)"}
    for t, label in labels_vol.items():
        s = vol_raw.get(t, {})
        if len(s) < 22: continue
        ds = sorted(s.keys())
        vals = [s[d] for d in ds]
        pillar("Vol/Risk Aversion", label, round(-_zscore(vals), 2))

    conn.close()

    # ── Print ──
    print("=" * 72)
    print("  MACRO REGIME SNAPSHOT — 7 Pillar Breakdown")
    print("=" * 72)

    comps = {}
    for p in PILLARS:
        c = p["component"]
        if c not in comps:
            comps[c] = []
        comps[c].append(p)

    comp_zs = {}
    for c, items in comps.items():
        avg_z = sum(p["z_score"] for p in items) / len(items)
        comp_zs[c] = avg_z
        print(f"  {c:25s}  z={avg_z:+.2f}  {_label(avg_z):20s}  ({len(items)} sub-signals)")
        for p in items:
            print(f"    \u2514\u2500 {p['sub_component']:35s}  z={p['z_score']:+.2f}  {_label(p['z_score'])}")

    # Composite
    print("=" * 72)
    if comp_zs:
        all_z = list(comp_zs.values())
        composite_z = sum(all_z) / len(all_z)
        signs = [1 if z > 0 else -1 if z < 0 else 0 for z in all_z]
        composite_sign = 1 if sum(signs) > 0 else -1 if sum(signs) < 0 else 0
        agreeing = sum(1 for s in signs if s == composite_sign)
        coherence = agreeing / len(signs) if len(signs) > 0 else 0.0
        print(f"  COMPOSITE:  z={composite_z:+.2f}  ({_label(composite_z)})  \u2014  {coherence*100:.0f}% pillar coherence")
    print("=" * 72)


if __name__ == "__main__":
    analyze()
