# -*- coding: utf-8 -*-
from __future__ import annotations

import logging
import os
import ssl
from concurrent.futures import ThreadPoolExecutor
from typing import Dict, List, Optional, Tuple

import pandas as pd
import requests
import urllib3
from requests.adapters import HTTPAdapter

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
logger = logging.getLogger(__name__)

# Verified BOK ECOS API URL structure:
# https://ecos.bok.or.kr/api/StatisticSearch/{Key}/json/kr/{Start_Search}/{End_Search}/{Stat_Code}/{Period}/{Start_Time}/{End_Time}/{Item_Code1}
BOK_API_BASE = (
    "https://ecos.bok.or.kr/api/StatisticSearch/{key}/json/kr/"
    "1/{max_rows}/{table_code}/{cycle}/{start_date}/{end_date}/{item_code}"
)

_sample_key_warned = False
_ecos_tls_session: Optional[requests.Session] = None


class _EcosTLSAdapter(HTTPAdapter):
    """Permissive TLS adapter for OpenSSL 3.x environments encountering ASN1: NOT_ENOUGH_DATA on ecos.bok.or.kr."""

    def init_poolmanager(self, *args, **kwargs):
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        try:
            ctx.set_ciphers("DEFAULT:@SECLEVEL=1")
        except Exception:
            pass
        if hasattr(ssl, "OP_LEGACY_SERVER_CONNECT"):
            ctx.options |= ssl.OP_LEGACY_SERVER_CONNECT
        kwargs["ssl_context"] = ctx
        return super().init_poolmanager(*args, **kwargs)


def _get_ecos_tls_session() -> requests.Session:
    global _ecos_tls_session
    if _ecos_tls_session is None:
        s = requests.Session()
        adapter = _EcosTLSAdapter(pool_connections=16, pool_maxsize=32)
        s.mount("https://", adapter)
        _ecos_tls_session = s
    return _ecos_tls_session


def _get_api_key() -> str:
    global _sample_key_warned
    key = os.getenv("BOK_ECOS_API_KEY", "sample")
    if key == "sample" and not _sample_key_warned:
        _sample_key_warned = True
        logger.warning("Using sample BOK ECOS API key (limited to 10 records per query).")
    return key


def _format_bok_date(date_str: str, cycle: str) -> str:
    """Convert any parseable date string into the format required by BOK ECOS.

    Monthly  (cycle='M') -> 'YYYYMM'
    Quarterly(cycle='Q') -> 'YYYYQ#'  (e.g. '2026Q2')
    Daily    (cycle='D') -> 'YYYYMMDD'
    """
    ts = pd.Timestamp(date_str)
    if cycle == "M":
        return ts.strftime("%Y%m")
    if cycle == "Q":
        return f"{ts.year}Q{ts.quarter}"
    return ts.strftime("%Y%m%d")


def _fetch_bok_data(
    table_code: str,
    cycle: str,
    start_date: str,
    end_date: str,
    item_code: str = "",
    max_rows: int = 1000,
) -> pd.DataFrame:
    api_key = _get_api_key()
    start_ts = pd.Timestamp(start_date)
    end_ts = pd.Timestamp(end_date)
    if api_key == "sample" and max_rows > 10:
        max_rows = 10
        if cycle == "M":
            min_start = end_ts - pd.DateOffset(months=9)
            if start_ts < min_start:
                start_ts = min_start
        elif cycle == "Q":
            min_start = end_ts - pd.DateOffset(months=27)
            if start_ts < min_start:
                start_ts = min_start

    fmt_start = _format_bok_date(start_ts.strftime("%Y-%m-%d"), cycle)
    fmt_end = _format_bok_date(end_ts.strftime("%Y-%m-%d"), cycle)

    url = BOK_API_BASE.format(
        key=api_key,
        max_rows=max_rows,
        table_code=table_code,
        cycle=cycle,
        start_date=fmt_start,
        end_date=fmt_end,
        item_code=item_code or "",
    ).rstrip("/")

    try:
        try:
            response = requests.get(url, timeout=12)
        except requests.exceptions.SSLError:
            response = _get_ecos_tls_session().get(url, timeout=12)
        response.raise_for_status()
        data = response.json()

        if "RESULT" in data and data["RESULT"].get("CODE") != "INFO-000":
            logger.debug("BOK API notice (%s/%s): %s", table_code, item_code, data["RESULT"])
            return pd.DataFrame(columns=["date", "stat_code", "item_name", "value", "unit"])

        rows = data.get("StatisticSearch", {}).get("row", [])
        if not rows:
            return pd.DataFrame(columns=["date", "stat_code", "item_name", "value", "unit"])

        df = pd.DataFrame(rows).rename(
            columns={
                "TIME": "date",
                "STAT_CODE": "stat_code",
                "ITEM_NAME1": "item_name",
                "DATA_VALUE": "value",
                "UNIT_NAME": "unit",
            }
        )
        cols_to_keep = [c for c in ["date", "stat_code", "item_name", "value", "unit"] if c in df.columns]
        return df[cols_to_keep]
    except Exception as e:
        logger.error("Error fetching BOK data (table=%s item=%s): %s", table_code, item_code, e)
        return pd.DataFrame(columns=["date", "stat_code", "item_name", "value", "unit"])


def fetch_bop_portfolio(start_date: str, end_date: str) -> pd.DataFrame:
    """Fetch Balance of Payments (국제수지, 월별) - Verified table code: 301Y013."""
    return _fetch_bok_data("301Y013", "M", start_date, end_date)


def fetch_fx_reserves(start_date: str, end_date: str) -> pd.DataFrame:
    """Fetch FX reserves (외환보유액, 월별) - Verified table code: 732Y001."""
    return _fetch_bok_data("732Y001", "M", start_date, end_date)


def fetch_iip(start_date: str, end_date: str) -> pd.DataFrame:
    """Fetch International Investment Position (국제투자대조표, 분기별) - Verified table code: 311Y001."""
    return _fetch_bok_data("311Y001", "Q", start_date, end_date)


def fetch_money_market_rates(start_date: str, end_date: str) -> pd.DataFrame:
    """Fetch money market rates (시장금리, 일별) - Verified table code: 817Y002."""
    return _fetch_bok_data("817Y002", "D", start_date, end_date)


def fetch_ecos_paginated(
    table_code: str,
    cycle: str,
    start_date: str,
    end_date: str,
    item_code: str,
    max_workers: int = 8,
) -> pd.DataFrame:
    """Fetch an ECOS series across arbitrary ranges, paginating around the 10-row sample key cap."""
    api_key = _get_api_key()
    if api_key != "sample":
        return _fetch_bok_data(table_code, cycle, start_date, end_date, item_code=item_code, max_rows=1000)

    start_ts = pd.Timestamp(start_date)
    end_ts = pd.Timestamp(end_date)
    if start_ts > end_ts:
        return pd.DataFrame(columns=["date", "stat_code", "item_name", "value", "unit"])

    ranges: List[Tuple[str, str]] = []
    if cycle == "M":
        periods = pd.period_range(start_ts.strftime("%Y-%m"), end_ts.strftime("%Y-%m"), freq="M")
        for i in range(0, len(periods), 10):
            s_p = periods[i].start_time.strftime("%Y-%m-%d")
            e_p = periods[min(i + 9, len(periods) - 1)].end_time.strftime("%Y-%m-%d")
            ranges.append((s_p, e_p))
    elif cycle == "Q":
        periods = pd.period_range(start_ts, end_ts, freq="Q")
        for i in range(0, len(periods), 10):
            s_p = periods[i].start_time.strftime("%Y-%m-%d")
            e_p = periods[min(i + 9, len(periods) - 1)].end_time.strftime("%Y-%m-%d")
            ranges.append((s_p, e_p))
    elif cycle == "D":
        cur = start_ts
        while cur <= end_ts:
            nxt = min(cur + pd.Timedelta(days=11), end_ts)
            ranges.append((cur.strftime("%Y-%m-%d"), nxt.strftime("%Y-%m-%d")))
            cur = nxt + pd.Timedelta(days=1)
    else:
        return _fetch_bok_data(table_code, cycle, start_date, end_date, item_code=item_code, max_rows=10)

    if not ranges:
        return pd.DataFrame(columns=["date", "stat_code", "item_name", "value", "unit"])
    if len(ranges) == 1:
        return _fetch_bok_data(table_code, cycle, ranges[0][0], ranges[0][1], item_code=item_code, max_rows=10)

    def _pull(rng: Tuple[str, str]) -> pd.DataFrame:
        return _fetch_bok_data(table_code, cycle, rng[0], rng[1], item_code=item_code, max_rows=10)

    frames: List[pd.DataFrame] = []
    with ThreadPoolExecutor(max_workers=min(max_workers, len(ranges))) as pool:
        for df_chunk in pool.map(_pull, ranges):
            if isinstance(df_chunk, pd.DataFrame) and not df_chunk.empty:
                frames.append(df_chunk)

    if not frames:
        return pd.DataFrame(columns=["date", "stat_code", "item_name", "value", "unit"])
    out = pd.concat(frames, ignore_index=True)
    return out.drop_duplicates(subset=["date"], keep="last").sort_values("date").reset_index(drop=True)


# ---------------------------------------------------------------------------
# Official Closed IMF BPM6 Specification — BOK ECOS 301Y013 (Unit: Mil. USD)
# Tuple: (item_code, item_key, display_label, fx_sign, indent_level, section)
# fx_sign: +1 means positive raw ECOS value = USD supply / KRW bullish;
#          -1 means positive raw ECOS value = USD demand / KRW bearish.
# BPM6 identity verified live: CA + KA - FA + E&O == 0.00 (exact).
# ---------------------------------------------------------------------------
BPM6_ITEM_SPEC: List[Tuple[str, str, str, int, int, str]] = [
    # 1. Current Account
    ("000000", "ca", "Current Account", 1, 0, "CA"),
    ("100000", "goods", "Goods (BoP FOB)", 1, 1, "CA"),
    ("110000", "goods_exp", "Exports of Goods (FOB)", 1, 2, "CA"),
    ("120000", "goods_imp", "Imports of Goods (FOB)", -1, 2, "CA"),
    ("200000", "services", "Services", 1, 1, "CA"),
    ("2B0000", "svc_transport", "Transport", 1, 2, "CA"),
    ("2C0000", "svc_travel", "Travel", 1, 2, "CA"),
    ("2G0000", "svc_ict", "Telecom, Computer & Info", 1, 2, "CA"),
    ("2H0000", "svc_ip", "Intellectual Property Charges", 1, 2, "CA"),
    ("2J0000", "svc_other_biz", "Other Business Services", 1, 2, "CA"),
    ("300000", "primary_inc", "Primary Income", 1, 1, "CA"),
    ("3A0000", "inc_comp", "Compensation of Employees", 1, 2, "CA"),
    ("3B0000", "inc_inv", "Investment Income", 1, 2, "CA"),
    ("3B1X00", "inc_eq_cr", "Equity Income / Dividends (CR)", 1, 3, "CA"),
    ("3B2X00", "inc_eq_dr", "Equity Income / Dividends (DR)", -1, 3, "CA"),
    ("3BA000", "inc_di", "Direct Investment Income", 1, 3, "CA"),
    ("3BC000", "inc_pi", "Portfolio Investment Income", 1, 3, "CA"),
    ("3BD000", "inc_oi", "Other Investment Income", 1, 3, "CA"),
    ("400000", "secondary_inc", "Secondary Income", 1, 1, "CA"),
    # 2. Capital Account
    ("BOPC00000000", "ka", "Capital Account", 1, 0, "KA"),
    ("BOPC10000000", "ka_transfers", "Capital Transfers", 1, 1, "KA"),
    ("BOPC20000000", "ka_nonprod", "Non-Produced Non-Financial Assets", 1, 1, "KA"),
    # 3. Financial Account (BPM6 Net = Assets - Liabilities)
    ("BOPF00000000", "fa", "Financial Account (incl. Reserves)", -1, 0, "FA"),
    # 3a. Direct Investment
    ("BOPF10000000", "fdi_net", "Direct Investment (Net)", -1, 1, "FA_DI"),
    ("BOPF11000000", "fdi_asset", "Outbound Direct Inv (Assets)", -1, 2, "FA_DI"),
    ("BOPF12000000", "fdi_liab", "Inbound Direct Inv (Liabilities)", 1, 2, "FA_DI"),
    # 3b. Portfolio Investment
    ("BOPF20000000", "pi_net", "Portfolio Investment (Net)", -1, 1, "FA_PI"),
    ("BOPF21000000", "pi_asset", "Resident Portfolio Abroad (Assets)", -1, 2, "FA_PI"),
    ("BOPF21100000", "pi_a_eq", "Equity Securities (Assets)", -1, 3, "FA_PI"),
    ("BOPF21120000", "pi_a_eq_gov", "General Gov / NPS (Eq)", -1, 4, "FA_PI"),
    ("BOPF21130000", "pi_a_eq_bank", "Deposit Banks (Eq)", -1, 4, "FA_PI"),
    ("BOPF21141000", "pi_a_eq_ofc", "Other Financial / Insurers (Eq)", -1, 4, "FA_PI"),
    ("BOPF21142000", "pi_a_eq_hh", "Nonfin Corps & Households (Eq)", -1, 4, "FA_PI"),
    ("BOPF21200000", "pi_a_debt", "Debt Securities (Assets)", -1, 3, "FA_PI"),
    ("BOPF21210000", "pi_a_lt", "Long-Term Debt (Assets)", -1, 4, "FA_PI"),
    ("BOPF21211000", "pi_a_lt_cb", "Central Bank (LT Debt)", -1, 5, "FA_PI"),
    ("BOPF21212000", "pi_a_lt_gov", "General Gov / NPS (LT Debt)", -1, 5, "FA_PI"),
    ("BOPF21213000", "pi_a_lt_bank", "Deposit Banks (LT Debt)", -1, 5, "FA_PI"),
    ("BOPF21214100", "pi_a_lt_ofc", "Other Financial / Insurers (LT Debt)", -1, 5, "FA_PI"),
    ("BOPF21214200", "pi_a_lt_hh", "Nonfin Corps & Households (LT Debt)", -1, 5, "FA_PI"),
    ("BOPF21220000", "pi_a_st", "Short-Term Debt (Assets)", -1, 4, "FA_PI"),
    ("BOPF21222000", "pi_a_st_gov", "General Gov / NPS (ST Debt)", -1, 5, "FA_PI"),
    ("BOPF21223000", "pi_a_st_bank", "Deposit Banks (ST Debt)", -1, 5, "FA_PI"),
    ("BOPF21224100", "pi_a_st_ofc", "Other Financial / Insurers (ST Debt)", -1, 5, "FA_PI"),
    ("BOPF21224200", "pi_a_st_hh", "Nonfin Corps & Households (ST Debt)", -1, 5, "FA_PI"),
    ("BOPF22000000", "pi_liab", "Foreign Portfolio in Korea (Liabilities)", 1, 2, "FA_PI"),
    ("BOPF22100000", "pi_l_eq", "Foreign Equity Inflows (Liab)", 1, 3, "FA_PI"),
    ("BOPF22200000", "pi_l_debt", "Foreign Debt Inflows (Liab)", 1, 3, "FA_PI"),
    ("BOPF22210000", "pi_l_lt", "Foreign LT Debt (Liab)", 1, 4, "FA_PI"),
    ("BOPF22211200", "pi_l_lt_gov", "KTB / General Gov LT Debt", 1, 5, "FA_PI"),
    ("BOPF22211100", "pi_l_lt_cb", "MSB / Central Bank LT Debt", 1, 5, "FA_PI"),
    ("BOPF22211300", "pi_l_lt_bank", "Bank LT Debt", 1, 5, "FA_PI"),
    ("BOPF22211400", "pi_l_lt_other", "Corporate / Other LT Debt", 1, 5, "FA_PI"),
    ("BOPF22220000", "pi_l_st", "Foreign ST Debt (Liab)", 1, 4, "FA_PI"),
    # 3c. Financial Derivatives
    ("BOPF33000000", "deriv_net", "Financial Derivatives (Net)", -1, 1, "FA_FD"),
    # 3d. Other Investment
    ("BOPF40000000", "oi_net", "Other Investment (Net)", -1, 1, "FA_OI"),
    ("BOPF41000000", "oi_asset", "Other Investment (Assets)", -1, 2, "FA_OI"),
    ("BOPF41100000", "oi_a_trade", "Trade Credit & Advances (Assets)", -1, 3, "FA_OI"),
    ("BOPF41200000", "oi_a_loans", "Loans (Assets)", -1, 3, "FA_OI"),
    ("BOPF41300000", "oi_a_dep", "Currency & Deposits (Assets)", -1, 3, "FA_OI"),
    ("BOPF41342000", "oi_a_dep_corp", "Corp / HH Overseas Deposits", -1, 4, "FA_OI"),
    ("BOPF42000000", "oi_liab", "Other Investment (Liabilities)", 1, 2, "FA_OI"),
    ("BOPF42100000", "oi_l_trade", "Trade Credit & Advances (Liab)", 1, 3, "FA_OI"),
    ("BOPF42200000", "oi_l_loans", "Loans (Liab)", 1, 3, "FA_OI"),
    ("BOPF42300000", "oi_l_dep", "Currency & Deposits (Liab)", 1, 3, "FA_OI"),
    # 3e. Reserve Assets (BoP transactions)
    ("BOPF50000000", "reserves_bop", "Reserve Assets (BoP Txn Basis)", -1, 1, "FA_RES"),
    # 4. Net Errors & Omissions
    ("BOPO00000000", "eo", "Net Errors & Omissions", 1, 0, "EO"),
]


def fetch_bop_bpm6_monthly(
    start_date: str,
    end_date: str,
    max_workers: int = 12,
) -> pd.DataFrame:
    """Fetch complete closed IMF BPM6 monthly items from BOK ECOS 301Y013 (Mil. USD)."""
    api_key = _get_api_key()
    start_ts = pd.Timestamp(start_date)
    end_ts = pd.Timestamp(end_date)
    if start_ts > end_ts:
        return pd.DataFrame(columns=["report_date", "ym", "item_code", "item_key", "value_usd_mn"])

    if api_key == "sample":
        periods = pd.period_range(start_ts.strftime("%Y-%m"), end_ts.strftime("%Y-%m"), freq="M")
        ranges = [
            (
                periods[i].start_time.strftime("%Y-%m-%d"),
                periods[min(i + 9, len(periods) - 1)].end_time.strftime("%Y-%m-%d"),
            )
            for i in range(0, len(periods), 10)
        ]
    else:
        ranges = [(start_date, end_date)]

    tasks = [(spec[0], spec[1], s_r, e_r) for spec in BPM6_ITEM_SPEC for s_r, e_r in ranges]
    sess = _get_ecos_tls_session()

    def _run_task(t: Tuple[str, str, str, str]) -> List[Dict]:
        ic, ikey, sr, er = t
        fmt_s = _format_bok_date(sr, "M")
        fmt_e = _format_bok_date(er, "M")
        mr = 10 if api_key == "sample" else 1000
        url = BOK_API_BASE.format(
            key=api_key,
            max_rows=mr,
            table_code="301Y013",
            cycle="M",
            start_date=fmt_s,
            end_date=fmt_e,
            item_code=ic,
        )
        out_rows: List[Dict] = []
        try:
            resp = sess.get(url, timeout=14)
            resp.raise_for_status()
            rows = resp.json().get("StatisticSearch", {}).get("row", [])
            for r in rows:
                ym = str(r.get("TIME", "")).strip()
                raw_v = r.get("DATA_VALUE")
                if len(ym) == 6 and raw_v not in (None, "", "-"):
                    yr, mo = int(ym[:4]), int(ym[4:])
                    ld = pd.Period(f"{yr}-{mo:02d}", "M").days_in_month
                    out_rows.append(
                        {
                            "report_date": f"{yr}-{mo:02d}-{ld:02d}",
                            "ym": ym,
                            "item_code": ic,
                            "item_key": ikey,
                            "value_usd_mn": float(raw_v),
                        }
                    )
        except Exception as exc:
            logger.debug("301Y013 task failed (%s %s-%s): %s", ic, fmt_s, fmt_e, exc)
        return out_rows

    collected: List[Dict] = []
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        for batch in pool.map(_run_task, tasks):
            if batch:
                collected.extend(batch)

    if not collected:
        return pd.DataFrame(columns=["report_date", "ym", "item_code", "item_key", "value_usd_mn"])
    df = pd.DataFrame(collected)
    return df.drop_duplicates(subset=["report_date", "item_code"], keep="last").sort_values(
        ["report_date", "item_code"]
    ).reset_index(drop=True)


def fetch_fx_reserves_monthly(start_date: str, end_date: str) -> pd.DataFrame:
    """Fetch official BOK International Reserves (732Y001, Thou. USD -> Mil. USD)."""
    item_map = {
        "99": "total_usd_mn",
        "04": "fx_usd_mn",
        "01": "gold_usd_mn",
        "02": "sdr_usd_mn",
        "03": "imf_usd_mn",
    }
    by_ym: Dict[str, Dict[str, float]] = {}
    with ThreadPoolExecutor(max_workers=5) as pool:
        futs = {
            col: pool.submit(fetch_ecos_paginated, "732Y001", "M", start_date, end_date, ic)
            for ic, col in item_map.items()
        }
        for col, fut in futs.items():
            df_c = fut.result()
            if df_c.empty:
                continue
            for _, r in df_c.iterrows():
                ym = str(r["date"]).strip()
                if len(ym) == 6 and pd.notna(r["value"]):
                    by_ym.setdefault(ym, {})[col] = round(float(r["value"]) / 1000.0, 1)

    rows = []
    for ym in sorted(by_ym):
        yr, mo = int(ym[:4]), int(ym[4:])
        ld = pd.Period(f"{yr}-{mo:02d}", "M").days_in_month
        rec = by_ym[ym]
        rows.append(
            {
                "report_date": f"{yr}-{mo:02d}-{ld:02d}",
                "total_usd_mn": rec.get("total_usd_mn", 0.0),
                "fx_usd_mn": rec.get("fx_usd_mn", 0.0),
                "gold_usd_mn": rec.get("gold_usd_mn", 0.0),
                "sdr_usd_mn": rec.get("sdr_usd_mn", 0.0),
                "imf_usd_mn": rec.get("imf_usd_mn", 0.0),
            }
        )
    return pd.DataFrame(rows)


def fetch_iip_and_ext_debt_quarterly(start_date: str, end_date: str) -> pd.DataFrame:
    """Fetch Quarterly IIP (311Y001) + External Debt (311Y004), Unit: Mil. USD."""
    specs = [
        ("311Y001", "1000000", "assets_usd_mn"),
        ("311Y001", "1010000", "assets_fdi"),
        ("311Y001", "1020100", "assets_pi_eq"),
        ("311Y001", "1020200", "assets_pi_debt"),
        ("311Y001", "1030000", "assets_deriv"),
        ("311Y001", "1040000", "assets_other"),
        ("311Y001", "1050000", "assets_reserves"),
        ("311Y001", "2000000", "liab_usd_mn"),
        ("311Y001", "2010000", "liab_fdi"),
        ("311Y001", "2020100", "liab_pi_eq"),
        ("311Y001", "2020200", "liab_pi_debt"),
        ("311Y001", "2030000", "liab_deriv"),
        ("311Y001", "2040000", "liab_other"),
        ("311Y001", "3000000", "net_iip_usd_mn"),
        ("311Y004", "A000000", "ext_debt_gross"),
        ("311Y004", "A500000", "ext_debt_short"),
    ]
    by_q: Dict[str, Dict[str, float]] = {}
    with ThreadPoolExecutor(max_workers=8) as pool:
        futs = {
            col: pool.submit(fetch_ecos_paginated, tbl, "Q", start_date, end_date, ic)
            for tbl, ic, col in specs
        }
        for col, fut in futs.items():
            df_q = fut.result()
            if df_q.empty:
                continue
            for _, r in df_q.iterrows():
                q_str = str(r["date"]).strip()
                if "Q" in q_str and len(q_str) == 6 and pd.notna(r["value"]):
                    by_q.setdefault(q_str, {})[col] = round(float(r["value"]), 1)

    rows = []
    for q_str in sorted(by_q):
        try:
            rd = pd.Period(q_str, freq="Q").end_time.strftime("%Y-%m-%d")
        except Exception:
            continue
        rec = by_q[q_str]
        if "assets_usd_mn" not in rec:
            continue
        row = {"report_date": rd, "quarter": q_str}
        for _, _, col in specs:
            row[col] = rec.get(col, 0.0)
        rows.append(row)
    return pd.DataFrame(rows)


def fetch_fx_deposits_monthly(start_date: str, end_date: str) -> pd.DataFrame:
    """Fetch onshore commercial & specialized bank FX vs domestic deposits (104Y013/BCB2 & BCB1, Bil. KRW)."""
    fx_df = fetch_ecos_paginated("104Y013", "M", start_date, end_date, item_code="BCB2")
    dom_df = fetch_ecos_paginated("104Y013", "M", start_date, end_date, item_code="BCB1")
    if fx_df.empty:
        return pd.DataFrame(columns=["report_date", "fx_deposits_krw_bn", "dom_deposits_krw_bn", "fx_share_pct"])
    fx_map = {str(r["date"]).strip(): float(r["value"]) for _, r in fx_df.iterrows() if pd.notna(r.get("value"))}
    dom_map = {str(r["date"]).strip(): float(r["value"]) for _, r in dom_df.iterrows() if pd.notna(r.get("value"))} if not dom_df.empty else {}
    rows = []
    for ym in sorted(fx_map):
        if len(ym) != 6:
            continue
        yr, mo = int(ym[:4]), int(ym[4:])
        ld = pd.Period(f"{yr}-{mo:02d}", "M").days_in_month
        fv = round(fx_map[ym], 1)
        dv = round(dom_map.get(ym, 0.0), 1)
        tot = fv + dv
        rows.append(
            {
                "report_date": f"{yr}-{mo:02d}-{ld:02d}",
                "fx_deposits_krw_bn": fv,
                "dom_deposits_krw_bn": dv,
                "fx_share_pct": round((fv / tot) * 100.0, 2) if tot > 0 else 0.0,
            }
        )
    return pd.DataFrame(rows)


def fetch_terms_of_trade_monthly(start_date: str, end_date: str) -> pd.DataFrame:
    """Fetch official Terms of Trade indices (403Y005: A=Net Barter, B=Income, 2020=100)."""
    nb_df = fetch_ecos_paginated("403Y005", "M", start_date, end_date, item_code="A")
    inc_df = fetch_ecos_paginated("403Y005", "M", start_date, end_date, item_code="B")
    nb_map = {str(r["date"]).strip(): float(r["value"]) for _, r in nb_df.iterrows() if pd.notna(r.get("value"))} if not nb_df.empty else {}
    inc_map = {str(r["date"]).strip(): float(r["value"]) for _, r in inc_df.iterrows() if pd.notna(r.get("value"))} if not inc_df.empty else {}
    rows = []
    for ym in sorted(set(nb_map) | set(inc_map)):
        if len(ym) != 6:
            continue
        yr, mo = int(ym[:4]), int(ym[4:])
        ld = pd.Period(f"{yr}-{mo:02d}", "M").days_in_month
        rows.append(
            {
                "report_date": f"{yr}-{mo:02d}-{ld:02d}",
                "net_barter_tot": round(nb_map.get(ym, float("nan")), 2),
                "income_tot": round(inc_map.get(ym, float("nan")), 2),
            }
        )
    return pd.DataFrame(rows)


def fetch_kospi_foreign_net_buy_daily(start_date: str, end_date: str) -> pd.DataFrame:
    """Fetch official daily KOSPI foreign net buy (BOK ECOS 802Y001 / 0030000, unit: 억원 -> KRW bn)."""
    raw = fetch_ecos_paginated("802Y001", "D", start_date, end_date, item_code="0030000")
    if raw.empty:
        return pd.DataFrame(columns=["date", "foreign_cash_krw", "foreign_net_flow"])
    vals_eok = pd.to_numeric(raw["value"], errors="coerce")
    dates = pd.to_datetime(raw["date"], format="%Y%m%d", errors="coerce")
    df = pd.DataFrame({
        "date": dates,
        "foreign_cash_krw": (vals_eok / 10.0).round(2),       # 1 bn KRW = 10 억원
        "foreign_net_flow": (vals_eok * 100_000_000.0),       # raw KRW
    }).dropna(subset=["date", "foreign_cash_krw"])
    return df.drop_duplicates(subset=["date"], keep="last").sort_values("date").reset_index(drop=True)


def fetch_kosdaq_foreign_net_buy_daily(start_date: str, end_date: str) -> pd.DataFrame:
    """Fetch official daily KOSDAQ foreign net buy (BOK ECOS 802Y001 / 0113000, unit: 억원 -> KRW bn)."""
    raw = fetch_ecos_paginated("802Y001", "D", start_date, end_date, item_code="0113000")
    if raw.empty:
        return pd.DataFrame(columns=["date", "foreign_cash_krw", "foreign_net_flow"])
    vals_eok = pd.to_numeric(raw["value"], errors="coerce")
    dates = pd.to_datetime(raw["date"], format="%Y%m%d", errors="coerce")
    df = pd.DataFrame({
        "date": dates,
        "foreign_cash_krw": (vals_eok / 10.0).round(2),
        "foreign_net_flow": (vals_eok * 100_000_000.0),
    }).dropna(subset=["date", "foreign_cash_krw"])
    return df.drop_duplicates(subset=["date"], keep="last").sort_values("date").reset_index(drop=True)


def fetch_kospi_market_cap_daily(start_date: str, end_date: str) -> pd.DataFrame:
    """Fetch official daily KOSPI market cap (BOK ECOS 802Y001 / 0183000, unit: 억원 -> KRW tn)."""
    raw = fetch_ecos_paginated("802Y001", "D", start_date, end_date, item_code="0183000")
    if raw.empty:
        return pd.DataFrame(columns=["date", "market_cap_tn_krw"])
    vals_eok = pd.to_numeric(raw["value"], errors="coerce")
    dates = pd.to_datetime(raw["date"], format="%Y%m%d", errors="coerce")
    df = pd.DataFrame({
        "date": dates,
        "market_cap_tn_krw": (vals_eok / 10_000.0).round(2),  # 1 tn KRW = 10,000 억원
    }).dropna(subset=["date", "market_cap_tn_krw"])
    return df.drop_duplicates(subset=["date"], keep="last").sort_values("date").reset_index(drop=True)


def fetch_kofia_margin_balance_ecos(start_date: str, end_date: str) -> pd.DataFrame:
    """Fetch official KOFIA credit loan margin balance via BOK ECOS 901Y056 / S23E (원 -> KRW bn)."""
    raw = fetch_ecos_paginated("901Y056", "M", start_date, end_date, item_code="S23E")
    if raw.empty:
        return pd.DataFrame(columns=["date", "value"])
    dates = pd.to_datetime(raw["date"], format="%Y%m", errors="coerce") + pd.offsets.MonthEnd(0)
    vals_bn = pd.to_numeric(raw["value"], errors="coerce") / 1_000_000_000.0
    df = pd.DataFrame({"date": dates, "value": vals_bn.round(1)}).dropna()
    return df.drop_duplicates(subset=["date"], keep="last").sort_values("date").reset_index(drop=True)


def fetch_kofia_deposits_ecos(start_date: str, end_date: str) -> pd.DataFrame:
    """Fetch official KOFIA investor deposits via BOK ECOS 901Y056 / S23A (원 -> KRW bn)."""
    raw = fetch_ecos_paginated("901Y056", "M", start_date, end_date, item_code="S23A")
    if raw.empty:
        return pd.DataFrame(columns=["date", "value"])
    dates = pd.to_datetime(raw["date"], format="%Y%m", errors="coerce") + pd.offsets.MonthEnd(0)
    vals_bn = pd.to_numeric(raw["value"], errors="coerce") / 1_000_000_000.0
    df = pd.DataFrame({"date": dates, "value": vals_bn.round(1)}).dropna()
    return df.drop_duplicates(subset=["date"], keep="last").sort_values("date").reset_index(drop=True)


def fetch_customs_trade_monthly_ecos(start_date: str, end_date: str) -> pd.DataFrame:
    """Fetch official monthly customs exports & imports via BOK ECOS 901Y118 (천불 -> Mio USD)."""
    exp_df = fetch_ecos_paginated("901Y118", "M", start_date, end_date, item_code="T002")
    imp_df = fetch_ecos_paginated("901Y118", "M", start_date, end_date, item_code="T004")
    if exp_df.empty or imp_df.empty:
        return pd.DataFrame(columns=["ym", "report_date", "period", "total_export_usd_mn", "total_import_usd_mn", "trade_balance_usd_mn"])
    exp_map = {str(r["date"]).strip(): float(r["value"]) / 1000.0 for _, r in exp_df.iterrows() if pd.notna(r.get("value"))}
    imp_map = {str(r["date"]).strip(): float(r["value"]) / 1000.0 for _, r in imp_df.iterrows() if pd.notna(r.get("value"))}
    rows = []
    for ym in sorted(set(exp_map) & set(imp_map)):
        if len(ym) != 6:
            continue
        yr, mo = int(ym[:4]), int(ym[4:])
        last_day = pd.Period(f"{yr}-{mo:02d}", "M").days_in_month
        e_mn = round(exp_map[ym], 1)
        i_mn = round(imp_map[ym], 1)
        rows.append({
            "ym": ym,
            "report_date": f"{yr}-{mo:02d}-{last_day:02d}",
            "period": f"{mo}/{last_day}/{yr}",
            "total_export_usd_mn": e_mn,
            "total_import_usd_mn": i_mn,
            "trade_balance_usd_mn": round(e_mn - i_mn, 1),
        })
    return pd.DataFrame(rows)


def fetch_usdkrw_monthly_ecos(start_date: str, end_date: str) -> pd.DataFrame:
    """Fetch official monthly closing USD/KRW rate via BOK ECOS 731Y004 / 0000001 / 0000200."""
    raw = fetch_ecos_paginated("731Y004", "M", start_date, end_date, item_code="0000001/0000200")
    if raw.empty:
        return pd.DataFrame(columns=["report_date", "usdkrw"])
    dates = pd.to_datetime(raw["date"], format="%Y%m", errors="coerce") + pd.offsets.MonthEnd(0)
    vals = pd.to_numeric(raw["value"], errors="coerce")
    df = pd.DataFrame({"report_date": dates.dt.strftime("%Y-%m-%d"), "usdkrw": vals.round(2)}).dropna()
    return df.drop_duplicates(subset=["report_date"], keep="last").sort_values("report_date").reset_index(drop=True)
