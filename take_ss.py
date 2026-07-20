from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page()
    page.goto("http://localhost:8050/cfets")
    page.wait_for_timeout(2000)
    page.screenshot(path="cfets.png", full_page=True)
    browser.close()
    print("Saved cfets.png")
