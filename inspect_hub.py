# coding=utf-8
import time
from playwright.sync_api import sync_playwright

def inspect_curve_hub():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.goto("http://127.0.0.1:8050/curve-hub", timeout=30000)
            page.wait_for_load_state("domcontentloaded")
            time.sleep(5)
            
            # Print any visible dash errors
            errs = page.locator(".dash-debug-alert")
            if errs.count() > 0 and errs.first.is_visible():
                print("DASH ERROR FOUND:")
                print(errs.first.inner_text())
                
            print("\nPAGE CONTENT:")
            content = page.locator("#page-content")
            if content.count() > 0:
                print(content.first.inner_text())
            else:
                print("No #page-content found!")
                
            page.screenshot(path="curve_hub_debug.png", full_page=True)
            
        except Exception as e:
            print("Error:", e)
        finally:
            browser.close()

inspect_curve_hub()
