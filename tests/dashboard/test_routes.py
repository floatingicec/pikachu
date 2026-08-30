# coding=utf-8
import time
from playwright.sync_api import sync_playwright

def test_routes():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, channel="msedge")
        try:
            page = browser.new_page()
            print("Going to http://127.0.0.1:8050/ ...")
            page.goto("http://127.0.0.1:8050/", timeout=30000)
            
            # Wait for sidebar
            page.wait_for_selector(".nav-link", timeout=10000)
            
            # Get links
            links = page.locator(".nav-link")
            routes = []
            for i in range(links.count()):
                href = links.nth(i).get_attribute("href")
                text = links.nth(i).inner_text().strip()
                if href and text:
                    routes.append((text, href))
                    
            print(f"Found {len(routes)} routes.")
            
            failed = []
            for text, href in routes:
                print(f"Testing {text} ({href})...")
                try:
                    page.goto(f"http://127.0.0.1:8050{href}", timeout=20000)
                    time.sleep(1.5)
                    
                    # Check if error div exists
                    err = page.locator(".dash-debug-alert")
                    if err.count() > 0 and err.first.is_visible():
                        print(f"  ❌ FAILED: Exception overlay visible!")
                        failed.append(text)
                    else:
                        print(f"  ✅ Passed")
                except Exception as e:
                    print(f"  ❌ FAILED: {e}")
                    failed.append(text)
                    
            print("\n--- RESULTS ---")
            if not failed:
                print("🎉 All routes passed without exceptions!")
            else:
                print(f"⚠️ {len(failed)} routes failed:")
                for r in failed:
                    print(f"  - {r}")
                    
        except Exception as e:
            print("Main error:", e)
        finally:
            browser.close()

if __name__ == "__main__":
    test_routes()
