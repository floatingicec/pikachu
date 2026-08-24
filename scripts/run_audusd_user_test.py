from playwright.sync_api import sync_playwright
import time
import os
import json

os.makedirs("outputs", exist_ok=True)

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page(viewport={"width": 1600, "height": 1200})
    
    print("[1/5] Navigating to http://127.0.0.1:8050/fxvol ...")
    page.goto("http://127.0.0.1:8050/fxvol", wait_until="networkidle", timeout=30000)
    time.sleep(2)

    print("[2/5] Clicking 'Visual Structuring' tab...")
    # Click the tab
    tab = page.locator("a:has-text('Visual Structuring')")
    tab.click()
    time.sleep(2)

    print("[3/5] Setting inputs for AUDUSD 0.72/0.73 1M Call Spread...")

    # Underlying
    page.locator("#fxv-vs-underlying").fill("AUDUSD")
    
    # Strategy -> Call Spread (default is Call Spread)
    
    # Lower strike -> 0.72
    page.locator("#fxv-vs-lower").fill("0.72")
    
    # Upper strike -> 0.73
    page.locator("#fxv-vs-upper").fill("0.73")
    
    # Tenor days -> 30 (1 Month)
    page.locator("#fxv-vs-tenor").fill("30")
    
    # Spot -> 0.6700
    page.locator("#fxv-vs-spot").fill("0.6700")
    
    # Forward -> 0.6705
    page.locator("#fxv-vs-forward").fill("0.6705")
    
    # Implied Vol -> 8.5%
    page.locator("#fxv-vs-vol").fill("8.5")

    # Domestic Rate (USD) -> 5.25%
    page.locator("#fxv-vs-r-dom").fill("5.25")

    # Foreign Rate (AUD) -> 4.35%
    page.locator("#fxv-vs-r-for").fill("4.35")

    # Premium Source -> Select 'Model'
    page.locator("#fxv-vs-premium-source").click()
    time.sleep(0.5)
    page.keyboard.type("Model")
    page.keyboard.press("Enter")
    time.sleep(0.5)

    print("[4/5] Clicking 'Build Visual' button...")
    page.locator("#fxv-vs-btn").click()
    time.sleep(3)

    # Extract all text from results
    print("[5/5] Extracting results from DOM...")
    results_div = page.locator("#fxv-vs-results")
    text_content = results_div.inner_text()
    
    print("\n=======================================================")
    print("      LIVE DOM OUTPUT: AUDUSD 0.72/0.73 1M CALL SPREAD")
    print("=======================================================\n")
    print(text_content)
    
    screenshot_path = "outputs/audusd_visual_structuring_result.png"
    page.screenshot(path=screenshot_path, full_page=True)
    print(f"\n[Screenshot] Saved full page UI screenshot to {screenshot_path}")

    browser.close()
