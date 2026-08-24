import asyncio
from playwright.async_api import async_playwright
import json

async def run_ui_test():
    async with async_playwright() as p:
        # Launch browser
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(viewport={"width": 1600, "height": 1200})
        page = await context.new_page()

        print("[User Flow] Step 1: Navigating to http://127.0.0.1:8050/fxvol ...")
        await page.goto("http://127.0.0.1:8050/fxvol", wait_until="networkidle", timeout=30000)
        await page.wait_for_timeout(2000)

        # Check page title and structure
        title = await page.title()
        print(f"[User Flow] Page title: {title}")

        # Locate Visual Structuring section inputs
        # Inputs:
        # #fxv-vs-underlying -> AUDUSD
        # #fxv-vs-strategy -> Call Spread
        # #fxv-vs-spot -> 0.7000 (or current spot)
        # #fxv-vs-forward -> 0.7010
        # #fxv-vs-lower -> 0.72
        # #fxv-vs-upper -> 0.73
        # #fxv-vs-tenor -> 30
        # #fxv-vs-vol -> 8.5
        # #fxv-vs-premium-source -> Model
        # #fxv-vs-btn -> Click

        print("[User Flow] Step 2: Interacting with Visual Structuring form using keyboard & mouse...")

        # Underlying
        underlying_input = await page.wait_for_selector("#fxv-vs-underlying", timeout=5000)
        if underlying_input:
            print("[User Flow] Clicking and typing Underlying: 'AUDUSD'...")
            await underlying_input.click()
            await page.keyboard.press("Control+A")
            await page.keyboard.press("Backspace")
            await page.keyboard.type("AUDUSD", delay=50)

        # Lower Strike (0.72)
        lower_input = await page.query_selector("#fxv-vs-lower")
        if lower_input:
            print("[User Flow] Clicking and typing Lower Strike: 0.72...")
            await lower_input.click()
            await page.keyboard.press("Control+A")
            await page.keyboard.press("Backspace")
            await page.keyboard.type("0.72", delay=50)

        # Upper Strike (0.73)
        upper_input = await page.query_selector("#fxv-vs-upper")
        if upper_input:
            print("[User Flow] Clicking and typing Upper Strike: 0.73...")
            await upper_input.click()
            await page.keyboard.press("Control+A")
            await page.keyboard.press("Backspace")
            await page.keyboard.type("0.73", delay=50)

        # Tenor Days (30 for 1 Month)
        tenor_input = await page.query_selector("#fxv-vs-tenor")
        if tenor_input:
            print("[User Flow] Clicking and typing Tenor Days: 30 (1 Month)...")
            await tenor_input.click()
            await page.keyboard.press("Control+A")
            await page.keyboard.press("Backspace")
            await page.keyboard.type("30", delay=50)

        # Set Premium Source to 'Model'
        print("[User Flow] Selecting Premium Source: 'Model'...")
        # Check if dropdown exists
        source_dropdown = await page.query_selector("#fxv-vs-premium-source")
        if source_dropdown:
            await source_dropdown.click()
            await page.wait_for_timeout(300)
            # Find Model option in dropdown
            model_opt = await page.query_selector("div.Select-option:has-text('Model'), div[class*='option']:has-text('Model')")
            if model_opt:
                await model_opt.click()
            else:
                await page.keyboard.type("Model")
                await page.keyboard.press("Enter")

        # Spot
        spot_input = await page.query_selector("#fxv-vs-spot")
        if spot_input:
            print("[User Flow] Setting reference Spot to 0.7100...")
            await spot_input.click()
            await page.keyboard.press("Control+A")
            await page.keyboard.press("Backspace")
            await page.keyboard.type("0.7100", delay=50)

        # Forward
        fwd_input = await page.query_selector("#fxv-vs-forward")
        if fwd_input:
            print("[User Flow] Setting reference Forward to 0.7105...")
            await fwd_input.click()
            await page.keyboard.press("Control+A")
            await page.keyboard.press("Backspace")
            await page.keyboard.type("0.7105", delay=50)

        # Volatility
        vol_input = await page.query_selector("#fxv-vs-vol")
        if vol_input:
            print("[User Flow] Setting AUDUSD 1M Implied Vol to 8.5%...")
            await vol_input.click()
            await page.keyboard.press("Control+A")
            await page.keyboard.press("Backspace")
            await page.keyboard.type("8.5", delay=50)

        # Domestic Rate (USD 5.0%) and Foreign Rate (AUD 4.35%)
        r_dom_input = await page.query_selector("#fxv-vs-r-dom")
        if r_dom_input:
            await r_dom_input.click()
            await page.keyboard.press("Control+A")
            await page.keyboard.press("Backspace")
            await page.keyboard.type("5.0", delay=50)

        r_for_input = await page.query_selector("#fxv-vs-r-for")
        if r_for_input:
            await r_for_input.click()
            await page.keyboard.press("Control+A")
            await page.keyboard.press("Backspace")
            await page.keyboard.type("4.35", delay=50)

        # Click Build Visual button
        print("[User Flow] Step 3: Mouse clicking 'Build Visual' button...")
        btn = await page.wait_for_selector("#fxv-vs-btn")
        await btn.click()

        # Wait for calculation results
        print("[User Flow] Step 4: Waiting for DOM updates and rendering...")
        await page.wait_for_timeout(3000)

        # Extract Trade Metrics Table
        results_div = await page.query_selector("#fxv-vs-results")
        if results_div:
            text_content = await results_div.inner_text()
            print("\n--- [DOM RENDERED RESULTS] ---")
            print(text_content)

        # Take screenshot for visual inspection
        screenshot_path = "outputs/audusd_call_spread_ui.png"
        await page.screenshot(path=screenshot_path, full_page=True)
        print(f"\n[User Flow] Screenshot saved to: {screenshot_path}")

        await browser.close()

if __name__ == "__main__":
    asyncio.run(run_ui_test())
