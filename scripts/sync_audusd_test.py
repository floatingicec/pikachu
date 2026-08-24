from playwright.sync_api import sync_playwright
import time
import os

os.makedirs("outputs", exist_ok=True)

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page(viewport={"width": 1600, "height": 1200})
    print("[Browser] Navigating to http://127.0.0.1:8050/fxvol ...")
    page.goto("http://127.0.0.1:8050/fxvol", wait_until="load", timeout=15000)
    time.sleep(2)

    # Type AUDUSD
    el = page.wait_for_selector("#fxv-vs-underlying", timeout=5000)
    el.click()
    page.keyboard.press("Control+A")
    page.keyboard.press("Backspace")
    page.keyboard.type("AUDUSD")

    # Lower strike 0.72
    el = page.wait_for_selector("#fxv-vs-lower", timeout=5000)
    el.click()
    page.keyboard.press("Control+A")
    page.keyboard.press("Backspace")
    page.keyboard.type("0.72")

    # Upper strike 0.73
    el = page.wait_for_selector("#fxv-vs-upper", timeout=5000)
    el.click()
    page.keyboard.press("Control+A")
    page.keyboard.press("Backspace")
    page.keyboard.type("0.73")

    # Tenor days 30 (1M)
    el = page.wait_for_selector("#fxv-vs-tenor", timeout=5000)
    el.click()
    page.keyboard.press("Control+A")
    page.keyboard.press("Backspace")
    page.keyboard.type("30")

    # Spot 0.7100
    el = page.wait_for_selector("#fxv-vs-spot", timeout=5000)
    el.click()
    page.keyboard.press("Control+A")
    page.keyboard.press("Backspace")
    page.keyboard.type("0.7100")

    # Vol 8.5%
    el = page.wait_for_selector("#fxv-vs-vol", timeout=5000)
    el.click()
    page.keyboard.press("Control+A")
    page.keyboard.press("Backspace")
    page.keyboard.type("8.5")

    # Click Build Visual
    btn = page.wait_for_selector("#fxv-vs-btn", timeout=5000)
    btn.click()
    print("[Browser] Clicked Build Visual button...")
    time.sleep(3)

    results_text = page.inner_text("#fxv-vs-results")
    print("\n=== DOM TEXT OUTPUT ===")
    print(results_text)

    page.screenshot(path="outputs/audusd_ui_screenshot.png", full_page=True)
    print("Saved screenshot to outputs/audusd_ui_screenshot.png")
    browser.close()
