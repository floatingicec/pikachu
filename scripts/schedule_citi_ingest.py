# -*- coding: utf-8 -*-
"""
Scheduler and Windows Task Manager for Citi Velocity Daily Ingestion.

Supports:
1. Continuous in-process daemon mode with configurable interval.
2. Generating & registering Windows Scheduled Task (schtasks).
3. One-off immediate trigger.
"""

from __future__ import annotations

import argparse
from datetime import datetime
import logging
import os
from pathlib import Path
import subprocess
import sys
import time

if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("CitiScheduler")

PYTHON_EXE = sys.executable
PROJECT_ROOT = Path("U:/PythonN").resolve()
INGEST_SCRIPT = PROJECT_ROOT / "src" / "data" / "ingestion" / "citi_velocity_ingest.py"
TASK_NAME = "CitiVelocity_Daily_MarketData_Ingest"


def run_single_job(symbols=None, period="1M"):
    """Executes a single run of the Citi Velocity ingestion pipeline."""
    from src.data.ingestion.citi_velocity_ingest import run_citi_ingestion
    logger.info("Executing scheduled Citi Velocity ingestion run...")
    return run_citi_ingestion(symbols=symbols, period=period)


def start_daemon_loop(interval_hours: float = 24.0, run_at_time: str = "17:15"):
    """
    Runs an internal daemon loop that executes daily at the specified time.
    """
    logger.info(f"🚀 Starting in-process Citi Velocity Ingestion Daemon.")
    logger.info(f"Target run time: {run_at_time} (or every {interval_hours} hours).")
    
    while True:
        now = datetime.now()
        current_hm = now.strftime("%H:%M")
        
        if current_hm == run_at_time:
            logger.info(f"⏰ Triggering scheduled job at {current_hm}...")
            try:
                run_single_job()
            except Exception as e:
                logger.error(f"Error during job execution: {e}", exc_info=True)
            # Sleep 65 seconds so we don't trigger multiple times in the same minute
            time.sleep(65)
        else:
            time.sleep(30)


def create_windows_scheduled_task(run_time: str = "17:15"):
    """
    Registers a native Windows Task in Task Scheduler to run daily.
    """
    cmd = f'"{PYTHON_EXE}" "{INGEST_SCRIPT}" --period 1M'
    bat_file = PROJECT_ROOT / "scripts" / "run_citi_ingest.bat"
    bat_file.parent.mkdir(parents=True, exist_ok=True)
    
    bat_content = f"""@echo off
cd /d "{PROJECT_ROOT}"
"{PYTHON_EXE}" "{INGEST_SCRIPT}" --period 1M >> "{PROJECT_ROOT}\\outputs\\logs\\citi_ingest.log" 2>&1
"""
    with open(bat_file, "w", encoding="utf-8") as f:
        f.write(bat_content)
        
    logger.info(f"Created runner batch file: {bat_file}")
    
    # Register with schtasks
    schtasks_cmd = [
        "schtasks", "/Create",
        "/TN", TASK_NAME,
        "/TR", f'"{bat_file}"',
        "/SC", "DAILY",
        "/ST", run_time,
        "/F" # Overwrite if exists
    ]
    
    logger.info(f"Registering Windows Task '{TASK_NAME}' for daily execution at {run_time}...")
    res = subprocess.run(schtasks_cmd, capture_output=True, text=True)
    
    if res.returncode == 0:
        logger.info(f"✅ Successfully registered Windows Scheduled Task '{TASK_NAME}'!")
        logger.info(res.stdout)
    else:
        logger.warning(f"Task registration warning/error: {res.stderr}")
        logger.info("If admin privileges are required, you can run PowerShell as Administrator to register.")


def remove_windows_scheduled_task():
    """Removes the Windows Task."""
    schtasks_cmd = ["schtasks", "/Delete", "/TN", TASK_NAME, "/F"]
    res = subprocess.run(schtasks_cmd, capture_output=True, text=True)
    if res.returncode == 0:
        logger.info(f"✅ Successfully deleted Windows Task '{TASK_NAME}'.")
    else:
        logger.warning(f"Failed to delete task: {res.stderr}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Citi Velocity Scheduled Ingestion Manager")
    parser.add_argument("--action", choices=["run-now", "daemon", "create-task", "delete-task"], default="run-now")
    parser.add_argument("--time", default="17:15", help="Daily execution time in HH:MM format (default: 17:15)")
    args = parser.parse_args()

    # Ensure log output directory exists
    (PROJECT_ROOT / "outputs" / "logs").mkdir(parents=True, exist_ok=True)

    if args.action == "run-now":
        run_single_job()
    elif args.action == "daemon":
        start_daemon_loop(run_at_time=args.time)
    elif args.action == "create-task":
        create_windows_scheduled_task(run_time=args.time)
    elif args.action == "delete-task":
        remove_windows_scheduled_task()
