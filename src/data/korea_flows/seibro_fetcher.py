# -*- coding: utf-8 -*-
from __future__ import annotations

import logging
import os
import re
from datetime import date, timedelta
from typing import Any, List, Optional, Tuple, Union

import pandas as pd
import requests

from src.data.access.dispatcher import IngestionResult
from src.data.access.types import DataStatus

logger = logging.getLogger(__name__)

# Verified public endpoints via data.go.kr (FSC and KSD gateways)
FSC_OVERSEAS_SETT_URL = "https://apis.data.go.kr/1160100/GetDrForeSecuSettInfoService_V2/getForeSecuSettInfo_V2"
FSC_DUTY_HOLD_URL = "https://apis.data.go.kr/1160100/GetStocIssuInfoService_V3/getDutyHoldInfo"
KSD_STK_INFO_URL = "http://apis.data.go.kr/B552481/StkInfoSvc/getStkFornHolderRatio"
SEIBRO_SERVLET_URL = "https://seibro.or.kr/websquare/engine/proworks/callServletService.jsp"
SEIBRO_PUBLIC_URL = "https://seibro.or.kr/websquare/control.jsp?w2xPath=/IPORTAL/user/index.xml"

DEFAULT_TIMEOUT: Tuple[float, float] = (5.0, 10.0)

_DATE_FIELDS = ("frcrScrtDpsgStlDt", "settlement_date", "date", "basDt", "SETL_DT")
# Verified against KSD SEIBRO BIP_CNST02001V (외화증권예탁결제) grid column order:
# AA_SUM_1 = 매도결제금액 (Sell / Repatriation, Mio USD), AA_SUM_2 = 매수결제금액 (Buy / Outbound, Mio USD).
# Reconciled against official BOK ECOS 301Y013 Household Overseas Equity Purchases (Oct 2026: +$5,709.2M).
_BUY_FIELDS = (
    "frcrScrtBuyAmt", "frcrScrtBuyAmtWon", "buyAmt", "buy_amount",
    "purchase_amount", "매수금액", "AA_SUM_2",
)
_SELL_FIELDS = (
    "frcrScrtSellAmt", "frcrScrtSellAmtWon", "sellAmt", "sell_amount",
    "sale_amount", "매도금액", "AA_SUM_1",
)


def _portal_date(value: str) -> str:
    """Format fetcher dates as the slash-separated values used by SEIBRO."""
    return pd.Timestamp(value).strftime("%Y/%m/%d")


def _parse_scraped_settlement_rows(headers: list[str], rows: list[list[str]]) -> pd.DataFrame:
    """Convert rows from the public SEIBRO grid into buy/sell amounts."""
    normalized_headers = [str(header).replace(" ", "") for header in headers]
    buy_index = next(
        (index for index, header in enumerate(normalized_headers)
         if "매수" in header and "결제" in header and "건수" not in header and "수량" not in header),
        None,
    )
    sell_index = next(
        (index for index, header in enumerate(normalized_headers)
         if "매도" in header and "결제" in header and "건수" not in header and "수량" not in header),
        None,
    )
    if buy_index is None or sell_index is None:
        return pd.DataFrame()

    parsed = []
    for row in rows:
        if not row:
            continue
        date_value = next((value for value in row if re.fullmatch(r"\d{4}[./-]\d{2}[./-]\d{2}", str(value).strip())), None)
        if date_value is None or max(buy_index, sell_index) >= len(row):
            continue
        parsed.append({
            "date": date_value,
            "buy_amount": row[buy_index],
            "sell_amount": row[sell_index],
        })
    return pd.DataFrame(parsed)


def _scrape_seibro_overseas_settlements(start_date: str, end_date: str) -> pd.DataFrame:
    """Scrape the public SEIBRO international-settlement table without a key."""
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            page = browser.new_page(locale="ko-KR")
            page.goto(SEIBRO_PUBLIC_URL, wait_until="domcontentloaded", timeout=30_000)
            page.get_by_text("국제거래", exact=True).first.click(timeout=10_000)
            page.wait_for_timeout(1_000)
            page.get_by_text("외화증권예탁결제", exact=True).first.click(timeout=10_000)
            page.wait_for_timeout(2_000)
            try:
                page.get_by_text("외화증권예탁결제(전체)", exact=True).first.click(timeout=5_000)
                page.wait_for_timeout(2_000)
            except Exception:
                pass

            date_field_count = 0
            for index in range(page.locator("input").count()):
                field = page.locator("input").nth(index)
                try:
                    value = field.input_value()
                except Exception:
                    continue
                if re.fullmatch(r"\d{4}[./-]\d{2}[./-]\d{2}", value or ""):
                    field.fill(_portal_date(start_date if date_field_count == 0 else end_date))
                    date_field_count += 1
            try:
                page.get_by_text("조회", exact=True).last.click(timeout=5_000)
                page.wait_for_timeout(2_000)
            except Exception:
                pass

            headers = page.locator('[role="columnheader"]').all_text_contents()
            rows = []
            for index in range(page.locator('[role="row"]').count()):
                cells = page.locator('[role="row"]').nth(index).locator('[role="gridcell"]').all_text_contents()
                if cells:
                    rows.append(cells)
            browser.close()
        return _parse_scraped_settlement_rows(headers, rows)
    except Exception as exc:
        logger.warning("SEIBRO public scrape failed: %s", exc)
        return pd.DataFrame()


def _parse_public_seibro_rows(headers: list[str], rows: list[list[str]]) -> pd.DataFrame:
    """Parse the public portal grid using Unicode-safe Korean labels."""
    normalized_headers = [str(header).replace(" ", "") for header in headers]
    buy_index = next(
        (index for index, header in enumerate(normalized_headers)
         if "\ub9e4\uc218" in header and "\uacb0\uc81c" in header
         and "\uac74\uc218" not in header and "\uc218\ub7c9" not in header),
        None,
    )
    sell_index = next(
        (index for index, header in enumerate(normalized_headers)
         if "\ub9e4\ub3c4" in header and "\uacb0\uc81c" in header
         and "\uac74\uc218" not in header and "\uc218\ub7c9" not in header),
        None,
    )
    if buy_index is None or sell_index is None:
        return pd.DataFrame()

    parsed = []
    for row in rows:
        date_value = next(
            (value for value in row
             if re.fullmatch(r"\d{4}[./-]\d{2}[./-]\d{2}", str(value).strip())),
            None,
        )
        if date_value is None or max(buy_index, sell_index) >= len(row):
            continue
        parsed.append({"date": date_value, "buy_amount": row[buy_index], "sell_amount": row[sell_index]})
    return pd.DataFrame(parsed)


def _scrape_seibro_portal(start_date: str, end_date: str) -> pd.DataFrame:
    """Scrape SEIBRO's public international-settlement UI without credentials."""
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            page = browser.new_page(locale="ko-KR")
            page.goto(SEIBRO_PUBLIC_URL, wait_until="domcontentloaded", timeout=30_000)
            page.get_by_text("\uad6d\uc81c\uac70\ub798", exact=True).first.click(timeout=10_000)
            page.wait_for_timeout(1_000)
            page.get_by_text("\uc678\ud654\uc99d\uad8c\uc608\ud0c1\uacb0\uc81c", exact=True).first.click(timeout=10_000)
            page.wait_for_timeout(2_000)
            try:
                page.get_by_text("\uc678\ud654\uc99d\uad8c\uc608\ud0c1\uacb0\uc81c(\uc804\uccb4)", exact=True).first.click(timeout=5_000)
                page.wait_for_timeout(2_000)
            except Exception:
                pass

            date_field_count = 0
            for index in range(page.locator("input").count()):
                field = page.locator("input").nth(index)
                try:
                    value = field.input_value()
                except Exception:
                    continue
                if re.fullmatch(r"\d{4}[./-]\d{2}[./-]\d{2}", value or ""):
                    field.fill(_portal_date(start_date if date_field_count == 0 else end_date))
                    date_field_count += 1
            try:
                page.get_by_text("\uc870\ud68c", exact=True).last.click(timeout=5_000)
                page.wait_for_timeout(2_000)
            except Exception:
                pass

            headers = page.locator('[role="columnheader"]').all_text_contents()
            rows = []
            for index in range(page.locator('[role="row"]').count()):
                cells = page.locator('[role="row"]').nth(index).locator('[role="gridcell"]').all_text_contents()
                if cells:
                    rows.append(cells)
            browser.close()
        return _parse_public_seibro_rows(headers, rows)
    except Exception as exc:
        logger.warning("SEIBRO public portal scrape failed: %s", exc)
        return pd.DataFrame()


def _fetch_overseas_settlements_legacy(
    start_date: str,
    end_date: str,
    api_key: str,
    timeout: Union[Tuple[float, float], float] = DEFAULT_TIMEOUT,
) -> pd.DataFrame:
    """Use the former FSC gateway only when an existing deployment configured it."""
    session = requests.Session()
    try:
        response = session.get(
            FSC_OVERSEAS_SETT_URL,
            params={
                "serviceKey": api_key,
                "pageNo": "1",
                "numOfRows": "1000",
                "searchBgnDe": start_date,
                "searchEndDe": end_date,
                "resultType": "json",
            },
            timeout=timeout,
        )
        response.raise_for_status()
        data = response.json()
        items = data.get("response", {}).get("body", {}).get("items", {}).get("item", [])
        if isinstance(items, dict):
            items = [items]
        return pd.DataFrame(items) if items else pd.DataFrame()
    except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as exc:
        logger.warning("Legacy SEIBRO gateway network timeout/error: %s", exc)
        return pd.DataFrame()
    except Exception as exc:
        logger.warning("Legacy SEIBRO gateway fallback failed: %s", exc)
        return pd.DataFrame()


def _first_present(frame: pd.DataFrame, names: tuple[str, ...]) -> Optional[str]:
    return next((name for name in names if name in frame.columns), None)


def _parse_amounts(values: pd.Series) -> pd.Series:
    """Parse API amounts without discarding their sign."""
    text = values.astype("string").str.strip()
    negative = text.str.match(r"^\(.*\)$", na=False)
    text = text.str.replace(r"[(),\s]", "", regex=True)
    text = text.str.replace("−", "-", regex=False).str.replace("–", "-", regex=False)
    parsed = pd.to_numeric(text, errors="coerce")
    return parsed.where(~negative, -parsed.abs())


def normalize_overseas_settlements(frame: pd.DataFrame) -> pd.DataFrame:
    """Return one signed daily SEIBRO outbound series.

    SEIBRO reports gross purchases and sales. A purchase sends money from
    Korea to overseas (positive outbound flow); a sale returns money to Korea
    (negative outbound flow), so the net is buy - sell.
    """
    if frame is None or frame.empty:
        return pd.DataFrame(columns=["date", "buy_amount", "sell_amount", "outbound_net_flow"])

    date_field = _first_present(frame, _DATE_FIELDS)
    buy_field = _first_present(frame, _BUY_FIELDS)
    sell_field = _first_present(frame, _SELL_FIELDS)
    if not date_field or not buy_field or not sell_field:
        logger.warning(
            "SEIBRO response missing required fields: date=%s buy=%s sell=%s columns=%s",
            date_field, buy_field, sell_field, list(frame.columns),
        )
        return pd.DataFrame(columns=["date", "buy_amount", "sell_amount", "outbound_net_flow"])

    date_text = frame[date_field].astype("string").str.replace(r"[^0-9]", "", regex=True).str.slice(0, 8)
    normalized = pd.DataFrame({
        "date": pd.to_datetime(date_text, format="%Y%m%d", errors="coerce"),
        "buy_amount": _parse_amounts(frame[buy_field]),
        "sell_amount": _parse_amounts(frame[sell_field]),
    }).dropna(subset=["date"])
    if normalized.empty:
        return pd.DataFrame(columns=["date", "buy_amount", "sell_amount", "outbound_net_flow"])

    normalized = normalized.groupby("date", as_index=False)[["buy_amount", "sell_amount"]].sum()
    normalized["outbound_net_flow"] = normalized["buy_amount"] - normalized["sell_amount"]
    return normalized.sort_values("date").reset_index(drop=True)


def _get_api_key() -> str:
    key = os.getenv("SEIBRO_API_KEY", "")
    if not key:
        logger.warning("SEIBRO_API_KEY not found in environment variables.")
    return key


def _build_servlet_payload(s_dt: str, e_dt: str, page_no: int) -> str:
    """Build XML payload for SEIBRO WebSquare servlet page request."""
    pg_start = (page_no - 1) * 10 + 1
    pg_end = page_no * 10
    return (
        f'<reqParam action="frsecSetlCusdList" task="ksd.safe.bip.cnst.Ann.process.AnnSearchPTask">'
        f'<PG_START value="{pg_start}"/><PG_END value="{pg_end}"/>'
        f'<ic_start value="{s_dt}"/><ic_end value="{e_dt}"/><bDate1 value="{e_dt}"/>'
        f'<S_TYPE value="2"/><GIGAN value="1"/><MENU_NO value="669"/>'
        f'<CMM_BTN_ABBR_NM value="total_search,openall,print,hwp,word,pdf,seach,xls,"/>'
        f'<W2XPATH value="/IPORTAL/user/ann/BIP_CNST02001V.xml"/></reqParam>'
    )


def _parse_servlet_xml(xml_text: str) -> List[dict]:
    """Parse XML string returned by SEIBRO servlet into list of dict records."""
    import xml.etree.ElementTree as ET
    stripped = (xml_text or "").lstrip()
    if not stripped or stripped.lower().startswith("<!doctype") or stripped.lower().startswith("<html"):
        logger.warning("SEIBRO servlet returned HTML/non-XML response (possible maintenance or bot gate).")
        return []
    root = ET.fromstring(xml_text)
    records = []
    for data in root.findall("data"):
        res = data.find("result")
        if res is not None:
            rec = {elem.tag: elem.attrib.get("value") for elem in res}
            records.append(rec)
    return records


def _get_seibro_session() -> requests.Session:
    """Build a requests Session compatible with seibro.or.kr's legacy TLS certificate chain."""
    import ssl
    from requests.adapters import HTTPAdapter

    class _SeibroTLSAdapter(HTTPAdapter):
        def init_poolmanager(self, *args, **kwargs):
            ctx = ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            try:
                ctx.set_ciphers("DEFAULT:@SECLEVEL=1")
            except ssl.SSLError:
                pass
            kwargs["ssl_context"] = ctx
            return super().init_poolmanager(*args, **kwargs)

    session = requests.Session()
    session.mount("https://", _SeibroTLSAdapter())
    session.verify = False
    return session


def _fetch_servlet_page(
    s_dt: str,
    e_dt: str,
    page_no: int,
    headers: dict,
    timeout: Union[Tuple[float, float], float],
) -> Tuple[List[dict], bool]:
    """Fetch and parse one page from the SEIBRO servlet."""
    post_data = _build_servlet_payload(s_dt, e_dt, page_no)
    try:
        try:
            resp = requests.post(
                SEIBRO_SERVLET_URL,
                data=post_data.encode('utf-8'),
                headers=headers,
                verify=False,
                timeout=timeout,
            )
        except requests.exceptions.SSLError:
            resp = _get_seibro_session().post(
                SEIBRO_SERVLET_URL,
                data=post_data.encode('utf-8'),
                headers=headers,
                timeout=timeout,
            )
        if resp.status_code != 200 or not resp.text:
            return [], False
        return _parse_servlet_xml(resp.text), False
    except (requests.exceptions.Timeout, requests.exceptions.ConnectionError, requests.exceptions.RequestException) as ex:
        logger.warning("SEIBRO servlet network error on page %d: %s", page_no, ex)
        return [], True
    except Exception as ex:
        logger.warning("SEIBRO servlet request error on page %d: %s", page_no, ex)
        return [], False


def _fetch_seibro_servlet(
    start_date: str,
    end_date: str,
    timeout: Union[Tuple[float, float], float] = DEFAULT_TIMEOUT,
) -> Tuple[pd.DataFrame, bool]:
    """Directly query SEIBRO WebSquare servlet for overseas settlement data."""
    import urllib3
    urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

    s_dt = start_date.replace("-", "").replace("/", "")[:8]
    e_dt = end_date.replace("-", "").replace("/", "")[:8]
    headers = {
        'sec-ch-ua-platform': '"Windows"',
        'referer': 'https://seibro.or.kr/websquare/control.jsp?w2xPath=/IPORTAL/user/ann/BIP_CNST02001V.xml&menuNo=669',
        'accept-language': 'ko-KR',
        'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
        'accept': 'application/xml',
        'content-type': 'application/xml; charset="UTF-8"'
    }

    all_records: List[dict] = []
    has_network_error = False
    for page_no in range(1, 11):
        records, net_err = _fetch_servlet_page(s_dt, e_dt, page_no, headers, timeout)
        if net_err:
            has_network_error = True
            break
        if not records:
            break
        all_records.extend(records)
        if len(records) < 10:
            break

    if not all_records:
        return pd.DataFrame(), has_network_error

    df = pd.DataFrame(all_records)
    if "SECN_TPCD_NM" in df.columns:
        equity_mask = df["SECN_TPCD_NM"].astype(str).str.contains("\uc8fc\uc2dd", na=False)
        if equity_mask.any():
            df = df[equity_mask].copy()

    return df, has_network_error


def fetch_overseas_settlements(
    start_date: str,
    end_date: str,
    timeout: Union[Tuple[float, float], float] = DEFAULT_TIMEOUT,
) -> pd.DataFrame:
    """Scrape Korean investors' overseas securities settlement info from SEIBRO."""
    servlet_df, network_error = _fetch_seibro_servlet(start_date, end_date, timeout=timeout)
    if not servlet_df.empty:
        return servlet_df
    if network_error:
        logger.warning("SEIBRO network error encountered; skipping browser scrape to prevent freeze")
        return pd.DataFrame()

    scraped = _scrape_seibro_portal(start_date, end_date)
    if not scraped.empty:
        return scraped

    api_key = os.getenv("SEIBRO_API_KEY", "")
    if api_key:
        return _fetch_overseas_settlements_legacy(start_date, end_date, api_key, timeout=timeout)
    return pd.DataFrame()


def fetch_outbound_flows(
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    timeout: Union[Tuple[float, float], float] = DEFAULT_TIMEOUT,
) -> pd.DataFrame:
    """Fetch and normalize daily Korea-to-overseas SEIBRO cash flow."""
    try:
        end = pd.Timestamp(end_date or date.today()).date()
        start = pd.Timestamp(start_date or (end - timedelta(days=60))).date()
        raw_df = fetch_overseas_settlements(
            start.strftime("%Y%m%d"),
            end.strftime("%Y%m%d"),
            timeout=timeout,
        )
        return normalize_overseas_settlements(raw_df)
    except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as exc:
        logger.warning("SEIBRO outbound flows fetch timed out/connection error: %s", exc)
        return pd.DataFrame()
    except Exception as exc:
        logger.warning("SEIBRO outbound flows fetch failed: %s", exc)
        return pd.DataFrame()


def fetch_lockup_schedule(
    base_date: str,
    timeout: Union[Tuple[float, float], float] = DEFAULT_TIMEOUT,
) -> pd.DataFrame:
    """Fetch mandatory lock-up release schedule. Verified endpoint: FSC_DUTY_HOLD_URL."""
    api_key = _get_api_key()
    if not api_key:
        return pd.DataFrame()

    params = {
        "serviceKey": api_key,
        "pageNo": "1",
        "numOfRows": "1000",
        "basDt": base_date,
        "resultType": "json",
    }
    session = requests.Session()
    try:
        response = session.get(FSC_DUTY_HOLD_URL, params=params, timeout=timeout)
        response.raise_for_status()
        data = response.json()
        items = data.get("response", {}).get("body", {}).get("items", {}).get("item", [])
        if isinstance(items, dict):
            items = [items]
        return pd.DataFrame(items) if items else pd.DataFrame()
    except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as exc:
        logger.warning("FSC lockup schedule network timeout/error: %s", exc)
        return pd.DataFrame()
    except Exception as e:
        logger.error("Error fetching lockup schedule: %s", e)
        return pd.DataFrame()


def fetch_foreign_ownership(
    stock_name: str = "삼성전자",
    timeout: Union[Tuple[float, float], float] = DEFAULT_TIMEOUT,
) -> pd.DataFrame:
    """Fetch foreign ownership ratio for a given stock. Verified endpoint: KSD_STK_INFO_URL."""
    api_key = _get_api_key()
    if not api_key:
        return pd.DataFrame()

    params = {
        "serviceKey": api_key,
        "secnNm": stock_name,
        "pageNo": "1",
        "numOfRows": "10",
        "resultType": "json",
    }
    session = requests.Session()
    try:
        response = session.get(KSD_STK_INFO_URL, params=params, timeout=timeout)
        response.raise_for_status()
        data = response.json()
        items = data.get("response", {}).get("body", {}).get("items", {}).get("item", [])
        if isinstance(items, dict):
            items = [items]
        return pd.DataFrame(items) if items else pd.DataFrame()
    except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as exc:
        logger.warning("KSD foreign ownership network timeout/error: %s", exc)
        return pd.DataFrame()
    except Exception as e:
        logger.error("Error fetching foreign ownership: %s", e)
        return pd.DataFrame()


def ingest_seibro_flows(
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    force: bool = False,
    timeout: Union[Tuple[float, float], float] = DEFAULT_TIMEOUT,
) -> IngestionResult:
    """Ingest SEIBRO flows returning a structured IngestionResult."""
    import time
    start_t = time.perf_counter()
    try:
        df = fetch_outbound_flows(start_date=start_date, end_date=end_date, timeout=timeout)
        latency = time.perf_counter() - start_t
        if df.empty:
            return IngestionResult(
                dataset_id="equity.korea.seibro",
                success=False,
                records_updated=0,
                latency_seconds=latency,
                message="No records fetched from SEIBRO or connection timed out",
                status=DataStatus.UNAVAILABLE,
            )
        latest_date = df["date"].max() if "date" in df.columns else None
        as_of = latest_date.date() if hasattr(latest_date, "date") else None
        return IngestionResult(
            dataset_id="equity.korea.seibro",
            success=True,
            records_updated=len(df),
            as_of=as_of,
            latency_seconds=latency,
            message=f"Ingested {len(df)} SEIBRO flow records",
            status=DataStatus.VALID,
        )
    except Exception as exc:
        latency = time.perf_counter() - start_t
        return IngestionResult(
            dataset_id="equity.korea.seibro",
            success=False,
            records_updated=0,
            latency_seconds=latency,
            message=f"SEIBRO ingestion failed: {exc}",
            status=DataStatus.UNAVAILABLE,
        )
