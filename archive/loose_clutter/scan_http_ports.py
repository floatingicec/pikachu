import os
from playwright.sync_api import sync_playwright

def main():
    print("Initializing Playwright...")
    try:
        with sync_playwright() as p:
            ws_url = "ws://127.0.0.1:9222/devtools/browser"
            print(f"Connecting to {ws_url} over CDP...")
            browser = p.chromium.connect_over_cdp(ws_url)
            print("Connected successfully!")
            
            contexts = browser.contexts
            print(f"Contexts count: {len(contexts)}")
            
            target_page = None
            for ctx_idx, ctx in enumerate(contexts):
                pages = ctx.pages
                print(f"Context [{ctx_idx}] Pages count: {len(pages)}")
                for p_idx, page in enumerate(pages):
                    try:
                        title = page.title()
                        url = page.url
                        print(f"  Page [{p_idx}]: Title: '{title}', URL: {url}")
                        
                        # Select target page
                        if "Antigravity Tools" in title or "nas-cy:8045" in url:
                            target_page = page
                    except Exception as pe:
                        print(f"  Error reading page [{p_idx}]: {pe}")
            
            # If we didn't find specific target page, use the first page of the first context
            if not target_page and contexts:
                for ctx in contexts:
                    if ctx.pages:
                        target_page = ctx.pages[0]
                        break
            
            if target_page:
                print(f"Selected page to screenshot: '{target_page.title()}' ({target_page.url})")
                
                dest_dirs = [
                    r"C:\Users\carso\.gemini\antigravity\brain\aa7bd339-8af7-4bad-8e42-c266aeb9fc57",
                    r"C:\Users\carso\.gemini\antigravity\brain\7070c0ef-e3e5-4157-a1c4-8bb868eb5c16"
                ]
                
                # Take screenshot
                for d in dest_dirs:
                    os.makedirs(d, exist_ok=True)
                    path = os.path.join(d, "portal_screenshot.png")
                    target_page.screenshot(path=path)
                    print(f"Saved screenshot to {path} (size: {os.path.getsize(path)} bytes)")
                
                print("Screenshot process finished successfully!")
            else:
                print("No pages found to screenshot.")
                
            browser.close()
    except Exception as e:
        print("Error during Playwright execution:", e)

if __name__ == "__main__":
    main()
