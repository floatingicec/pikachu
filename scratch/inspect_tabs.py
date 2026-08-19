
from playwright.sync_api import sync_playwright
import time

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page()
    page.goto('http://127.0.0.1:8050/rates', wait_until='networkidle')
    time.sleep(2)
    tabs_container = page.locator('#rates-tabs')
    print("Rates tabs container HTML:")
    print(tabs_container.evaluate("el => el.outerHTML"))
    browser.close()
