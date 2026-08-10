# -*- coding: utf-8 -*-
from __future__ import annotations

import os
import logging
import re
from datetime import date, timedelta
import requests
import pandas as pd
from typing import Optional

logger = logging.getLogger(__name__)

# Verified public endpoints via data.go.kr (FSC and KSD gateways)
FSC_OVERSEAS_SETT_URL = "https://apis.data.go.kr/1160100/GetDrForeSecuSettInfoService_V2/getForeSecuSettInfo_V2"
FSC_DUTY_HOLD_URL = "https://apis.data.go.kr/1160100/GetStocIssuInfoService_V3/getDutyHoldInfo"
KSD_STK_INFO_URL = "http://apis.data.go.kr/B552481/StkInfoSvc/getStkFornHolderRatio"

_DATE_FIELDS = ("frcrScrtDpsgStlDt", "settlement_date", "date", "basDt")
_BUY_FIELDS = (
    "frcrScrtBuyAmt", "frcrScrtBuyAmtWon", "buyAmt", "buy_amount",
    "purchase_amount", "매수금액",
)
_SELL_FIELDS = (
    "frcrScrtSellAmt", "frcrScrtSellAmtWon", "sellAmt", "sell_amount",
    "sale_amount", "매도금액",
)
SEIBRO_PUBLIC_URL = "https://seibro.or.kr/websquare/control.jsp?w2xPath=/IPORTAL/user/index.xml"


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
                    field.fill(start_date if date_field_count == 0 else end_date)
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
                    field.fill(start_date if date_field_count == 0 else end_date)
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


def _fetch_overseas_settlements_legacy(start_date: str, end_date: str, api_key: str) -> pd.DataFrame:
    """Use the former FSC gateway only when an existing deployment configured it."""
    session = requests.Session()
    raw_frames = []
    current = pd.Timestamp(start_date).date()
    last = pd.Timestamp(end_date).date()
    try:
        while current <= last:
            response = session.get(
                FSC_OVERSEAS_SETT_URL,
                params={
                    "serviceKey": api_key,
                    "pageNo": "1",
                    "numOfRows": "1000",
                    "frcrScrtDpsgStlDt": current.strftime("%Y%m%d"),
                    "resultType": "json",
                },
                timeout=10,
            )
            response.raise_for_status()
            data = response.json()
            items = data.get("response", {}).get("body", {}).get("items", {}).get("item", [])
            if isinstance(items, dict):
                items = [items]
            if items:
                raw_frames.append(pd.DataFrame(items))
            current += timedelta(days=1)
        return pd.concat(raw_frames, ignore_index=True) if raw_frames else pd.DataFrame()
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
    text = text.str.replace("−", "-", regex=False).str.replace("–", "-", regex=False)
    parsed = pd.to_numeric(text, errors="coerce")
    return parsed.where(~negative, -parsed.abs())


def normalize_overseas_settlements(frame: pd.DataFrame) -> pd.DataFrame:
    """Return one signed daily SEIBRO outbound series.

    SEIBRO reports gross purchases and sales.  A purchase sends money from
    Korea to overseas (positive outbound flow); a sale returns money to Korea
    (negative outbound flow), so the net is ``buy - sell``.  In particular,
    never use ``abs`` here: it hides repatriation days and makes every bar
    appear positive.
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

    normalized = pd.DataFrame({
        "date": pd.to_datetime(frame[date_field], errors="coerce"),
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

def fetch_overseas_settlements(start_date: str, end_date: str) -> pd.DataFrame:
    """
    Scrape Korean investors' overseas securities settlement info from SEIBRO.

    The public portal is the source of record for this dashboard path. The
    data.go.kr API remains documented above for other integrations, but this
    fetcher intentionally does not require its service key.
    """
    scraped = _scrape_seibro_portal(start_date, end_date)
    if not scraped.empty:
        return scraped

    # Preserve compatibility with deployments that already had a working
    # service key, without making that credential necessary for this fetcher.
    api_key = os.getenv("SEIBRO_API_KEY", "")
    if api_key:
        return _fetch_overseas_settlements_legacy(start_date, end_date, api_key)
    return pd.DataFrame()


def fetch_outbound_flows(
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
) -> pd.DataFrame:
    """Fetch and normalize daily Korea-to-overseas SEIBRO cash flow."""
    end = pd.Timestamp(end_date or date.today()).date()
    start = pd.Timestamp(start_date or (end - timedelta(days=60))).date()
    return normalize_overseas_settlements(
        fetch_overseas_settlements(start.strftime("%Y%m%d"), end.strftime("%Y%m%d"))
    )

def fetch_lockup_schedule(base_date: str) -> pd.DataFrame:
    """
    Fetch mandatory lock-up release schedule.
    Verified endpoint: FSC_DUTY_HOLD_URL
    """
    api_key = _get_api_key()
    if not api_key:
        return pd.DataFrame()

    params = {
        "serviceKey": api_key,
        "pageNo": "1",
        "numOfRows": "1000",
        "basDt": base_date,
        "resultType": "json"
    }

    session = requests.Session()
    try:
        response = session.get(FSC_DUTY_HOLD_URL, params=params, timeout=10)
        response.raise_for_status()
        data = response.json()
        
        items = data.get("response", {}).get("body", {}).get("items", {}).get("item", [])
        if isinstance(items, dict):
            items = [items]
            
        return pd.DataFrame(items) if items else pd.DataFrame()
    except Exception as e:
        logger.error(f"Error fetching lockup schedule: {e}")
        return pd.DataFrame()

def fetch_foreign_ownership(stock_name: str = "삼성전자") -> pd.DataFrame:
    """
    Fetch foreign ownership ratio for a given stock.
    Verified endpoint: KSD_STK_INFO_URL
    """
    api_key = _get_api_key()
    if not api_key:
        return pd.DataFrame()

    params = {
        "serviceKey": api_key,
        "secnNm": stock_name,
        "pageNo": "1",
        "numOfRows": "10",
        "resultType": "json"
    }

    session = requests.Session()
    try:
        response = session.get(KSD_STK_INFO_URL, params=params, timeout=10)
        response.raise_for_status()
        data = response.json()
        
        items = data.get("response", {}).get("body", {}).get("items", {}).get("item", [])
        if isinstance(items, dict):
            items = [items]
            
        return pd.DataFrame(items) if items else pd.DataFrame()
    except Exception as e:
        logger.error(f"Error fetching foreign ownership: {e}")
        return pd.DataFrame()
