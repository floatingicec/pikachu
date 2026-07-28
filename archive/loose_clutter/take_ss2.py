from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page()
    page.goto("http://localhost:8050/cfets")
    
    page.wait_for_selector("#cfets-refresh-btn", timeout=5000)
    
    try:
        page.wait_for_selector("text=CFETS RMB INDEX", timeout=15000)
    except Exception as e:
        print("Timeout")
        
    page.screenshot(path="cfets2.png", full_page=True)
    browser.close()
    print("Saved")
