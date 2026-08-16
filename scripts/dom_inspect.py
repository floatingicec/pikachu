# -*- coding: utf-8 -*-
import sys
import time
from playwright.sync_api import sync_playwright

if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page(viewport={"width": 1600, "height": 1000})
    print("Navigating to http://127.0.0.1:8501 ...", flush=True)
    page.goto("http://127.0.0.1:8501", timeout=60000)
    
    # Wait for the main app container
    print("Waiting for stApp...", flush=True)
    page.wait_for_selector(".stApp", timeout=30000)
    time.sleep(8)
    
    print("Page Title:", page.title(), flush=True)
    
    # Find all text in sidebar
    sidebar = page.locator("[data-testid='stSidebar']")
    if sidebar.count() > 0:
        print("Sidebar found! Text content snippet:", sidebar.first.inner_text()[:300], flush=True)
    else:
        print("Sidebar not found by data-testid. Looking for aside / details...", flush=True)
        asides = page.locator("aside, section, details").all_text_contents()
        print("Asides/Details found:", len(asides), flush=True)

    page.screenshot(path="U:/PythonN/outputs/ui_tests/dom_inspect2.png", full_page=True)
    print("Saved dom_inspect2.png", flush=True)
    browser.close()
