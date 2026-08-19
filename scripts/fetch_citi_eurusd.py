# -*- coding: utf-8 -*-
"""
Fetch 1-month EURUSD time series from Citi Velocity API.
"""

import sys
import os
import json
import urllib.request
import urllib.error
from datetime import datetime, timedelta

if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

URL = "https://www.citivelocity.com/analytics/chartingbe/rest/data/v2"

def fetch_eurusd():
    payload = {
        "RequestParams": {
            "Interpolation": "NONE",
            "Period": "1M",
            "Frequency": "DAILY",
            "InstanceId": "citi_excel_addin",
            "CallerId": "excel_plugin",
            "AccessType": "interactive",
            "TradingHoursAware": False,
            "TimeZone": "GMT-00:00",
            "Sparklines": False,
            "StartDate": None,
            "EndDate": None,
            "StartTime": None,
            "EndTime": None,
            "SameDayPoint": True
        },
        "ResponseParams": {
            "Data": True,
            "FormulaParse": True,
            "Statistics": False,
            "User": False,
            "IntradayFlag": False,
            "Buckets": False,
            "RequestId": ""
        },
        "Tags": {
            "FX.SPOT.EUR.USD.CITI": "FX.SPOT.EUR.USD.CITI"
        },
        "PerTagParams": {
            "FX.SPOT.EUR.USD.CITI": {
                "candleSides": [
                    "CLOSE"
                ]
            }
        }
    }

    body = json.dumps(payload).encode("utf-8")
    headers = {
        "User-Agent": "CitiVelocityExcelAddIn/2.0",
        "Content-Type": "application/json",
        "Accept": "application/json, text/plain, */*"
    }

    req = urllib.request.Request(URL, data=body, headers=headers, method="POST")
    print(f"📡 Sending POST request to: {URL}")
    print("Payload:")
    print(json.dumps(payload, indent=2))
    print("-" * 60)

    try:
        with urllib.request.urlopen(req, timeout=10.0) as resp:
            data = resp.read().decode("utf-8")
            print(f"✅ Success HTTP {resp.status} {resp.reason}")
            try:
                parsed = json.loads(data)
                print("Parsed JSON Response:")
                print(json.dumps(parsed, indent=2)[:1000])
            except Exception:
                print("Raw Response:")
                print(data[:1000])
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        print(f"🔒 HTTP Status: {e.code} {e.reason}")
        print("Response Headers:")
        for k, v in e.headers.items():
            print(f"  {k}: {v}")
        print("\nResponse Body:")
        print(body[:500])
    except Exception as ex:
        print(f"❌ Error: {ex}")

if __name__ == "__main__":
    fetch_eurusd()
