import asyncio
from playwright.async_api import async_playwright

async def test_ping():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.goto("http://127.0.0.1:8050/", wait_until="domcontentloaded", timeout=15000)
        title = await page.title()
        print(f"Title: {title}")
        # Wait for page-content div
        await page.wait_for_selector("#page-content", timeout=15000)
        content_text = await page.inner_text("#page-content")
        print(f"Initial page-content preview: {content_text[:120]}")
        await browser.close()

asyncio.run(test_ping())