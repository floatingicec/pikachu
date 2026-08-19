# -*- coding: utf-8 -*-
"""
Citi Velocity Excel Add-In Python Integration Bridge.
Connects to an active or new Excel instance with Citi Velocity Add-In loaded,
evaluates Citi Velocity UDF formulas (e.g. CVTSHIST), and extracts the live time series into Pandas.
"""

import sys
import os
import time
from pathlib import Path

if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import win32com.client
import pandas as pd

CITI_XLL_PATH = Path(r"C:\Users\carso\AppData\Local\Citi\Citi.Velocity.Excel.Charting\bin\Excel_Charting\CitiVelocity-Ribbon-AddIn.xll")

def fetch_citi_series_via_excel(tag="FX.SPOT.EUR.USD.CITI", freq="DAILY", period="1M", wait_seconds=5):
    """
    Fetches historical timeseries from Citi Velocity Excel Add-In into a Pandas DataFrame.
    
    Parameters:
        tag (str): Citi series tag, e.g. "FX.SPOT.EUR.USD.CITI", "FX.SPOT.USD.JPY.CITI"
        freq (str): "DAILY", "HOURLY", "WEEKLY", "MONTHLY"
        period (str): "1M", "3M", "6M", "1Y", "5Y", "MAX"
        wait_seconds (int): Seconds to wait for Add-In calculation
    """
    print(f"🔗 Connecting to Microsoft Excel...")
    excel = None
    wb = None
    created_new_instance = False

    try:
        # Try to connect to already running Excel instance where user is logged in
        try:
            excel = win32com.client.GetActiveObject("Excel.Application")
            print("  ✓ Connected to existing running Excel instance (with active Citi SSO session).")
        except Exception:
            excel = win32com.client.Dispatch("Excel.Application")
            excel.Visible = True  # Keep visible so user can see/interact with Citi Ribbon
            created_new_instance = True
            print("  ✓ Launched new Excel instance.")
            
            if CITI_XLL_PATH.exists():
                print(f"  ✓ Registering Citi Velocity Add-In: {CITI_XLL_PATH.name}")
                excel.RegisterXLL(str(CITI_XLL_PATH))

        # Add a temporary scratch workbook
        wb = excel.Workbooks.Add()
        ws = wb.Sheets(1)
        ws.Name = "CitiVelocity_Pull"

        formula = f'=CVTSHIST("{tag}", "{freq}", "{period}")'
        print(f"  📝 Injected Citi Formula into Cell A1: {formula}")
        ws.Range("A1").Formula = formula

        print(f"  ⏳ Waiting {wait_seconds}s for Citi Velocity Add-In data fetch...")
        time.sleep(wait_seconds)
        excel.Calculate()
        time.sleep(2)

        # Read populated range
        used_range = ws.UsedRange
        data = used_range.Value

        if not data:
            print("  ⚠️ No data returned from Excel cell.")
            return None

        # Convert to list of rows
        if isinstance(data, tuple):
            rows = [list(r) for r in data]
        else:
            rows = [[data]]

        print(f"  📊 Raw rows returned from Add-In: {len(rows)}")
        
        # Check if first cell is an error like #NAME? or #VALUE!
        first_cell = str(rows[0][0])
        if first_cell.startswith("#"):
            print(f"  ⚠️ Excel returned status: {first_cell}")
            if first_cell == "#NAME?":
                print("     -> Please ensure Citi Velocity Add-In is enabled in Excel and logged in via the Citi Velocity ribbon tab.")
            return None

        # Convert to Pandas DataFrame
        df = pd.DataFrame(rows[1:], columns=rows[0])
        print(f"  ✅ Successfully extracted {len(df)} records from Citi Velocity!")
        return df

    except Exception as e:
        print(f"  ❌ Error during Excel automation: {e}")
        return None
    finally:
        if wb:
            try:
                wb.Close(SaveChanges=False)
            except Exception:
                pass
        if created_new_instance and excel:
            # We don't quit Excel immediately if created so user can inspect if desired, or quit gracefully
            pass

if __name__ == "__main__":
    tag = sys.argv[1] if len(sys.argv) > 1 else "FX.SPOT.EUR.USD.CITI"
    period = sys.argv[2] if len(sys.argv) > 2 else "1M"
    df = fetch_citi_series_via_excel(tag=tag, period=period)
    if df is not None:
        print("\n=== CITI VELOCITY EXTRACTED DATA ===")
        print(df.to_string())
