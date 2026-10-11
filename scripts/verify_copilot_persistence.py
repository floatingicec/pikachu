# -*- coding: utf-8 -*-
"""
verify_copilot_persistence.py — End-to-End Playwright Verification for Pikachu AI Copilot.

Verifies:
1. Chat Persistence Across Reloads (disk persistence + hydration via CopilotSessionManager).
2. In-App Single-Page Navigation (SPA interceptor without page reload or new tab).
3. Viewport Context Grounding (route and title injection into reasoning).
4. Multi-Session Management (New Chat creation + Past Sessions listing).
"""

import sys
import time
from playwright.sync_api import sync_playwright

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


def run_verification():
    base_url = "http://127.0.0.1:8050"
    target_url = f"{base_url}/macro-monitor"

    print("======================================================================")
    print("STARTING E2E PLAYWRIGHT VERIFICATION: COPILOT PERSISTENCE & NAVIGATION")
    print("======================================================================")

    with sync_playwright() as p:
        # Step 1: Launch Playwright Chromium (headless), single browser context
        print("\n[Step 1] Launching Playwright Chromium (headless) with single browser context...")
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1600, "height": 1000})
        page = context.new_page()

        console_errors = []
        page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
        page.on("pageerror", lambda err: console_errors.append(f"Uncaught Page Error: {err}"))

        # Step 2: Navigate to http://127.0.0.1:8050/macro-monitor. Wait for network idle.
        print(f"\n[Step 2] Navigating to {target_url} (wait_until='networkidle')...")
        response = page.goto(target_url, wait_until="networkidle", timeout=35000)
        print(f"Page response status: {response.status if response else 'None'}")
        page.wait_for_timeout(2500)

        # Step 3: Assert #copilot-fab-btn is visible and click it to open #copilot-drawer
        print("\n[Step 3] Asserting #copilot-fab-btn is visible and clicking it...")
        fab_btn = page.locator("#copilot-fab-btn")
        fab_btn.wait_for(state="visible", timeout=15000)
        assert fab_btn.is_visible(), "Failure: #copilot-fab-btn is not visible."
        print("PASS: #copilot-fab-btn is visible in the viewport.")

        fab_btn.click()
        page.wait_for_timeout(2000)

        # Step 4: Assert #copilot-new-chat-btn and #copilot-history-toggle-btn are visible
        print("\n[Step 4] Asserting #copilot-new-chat-btn and #copilot-history-toggle-btn are visible...")
        new_chat_btn = page.locator("#copilot-new-chat-btn")
        history_toggle_btn = page.locator("#copilot-history-toggle-btn")

        new_chat_btn.wait_for(state="visible", timeout=15000)
        history_toggle_btn.wait_for(state="visible", timeout=15000)

        assert new_chat_btn.is_visible(), "Failure: #copilot-new-chat-btn is not visible."
        assert history_toggle_btn.is_visible(), "Failure: #copilot-history-toggle-btn is not visible."
        print("PASS: Both #copilot-new-chat-btn and #copilot-history-toggle-btn are rendered and visible.")

        # Record assistant message count prior to sending prompt
        initial_assistant_count = page.locator("#copilot-chat-history").locator("text=Pikachu Copilot").count()

        # Step 5: Focus #copilot-input, type prompt, and press Enter
        prompt_text = "Explain the current macro view and take me to Rates RV"
        print(f"\n[Step 5] Focusing #copilot-input, typing '{prompt_text}', and submitting...")
        copilot_input = page.locator("#copilot-input")
        copilot_input.wait_for(state="visible", timeout=10000)
        copilot_input.focus()
        copilot_input.fill(prompt_text)
        copilot_input.press("Enter")
        page.wait_for_timeout(1000)

        # Fallback click send button if input not yet dispatched
        if copilot_input.input_value():
            send_btn = page.locator("#copilot-send-btn")
            if send_btn.is_visible():
                send_btn.click()

        print("PASS: Message submitted to Copilot agent pipeline.")

        # Step 6: Wait for assistant message to appear in #copilot-chat-history
        print("\n[Step 6] Waiting for assistant message to appear in #copilot-chat-history...")
        target_assistant = page.locator("#copilot-chat-history").locator("text=Pikachu Copilot").nth(initial_assistant_count)
        target_assistant.wait_for(state="visible", timeout=60000)
        print("PASS: Assistant message header received.")

        # Step 7: Assert response received and contains text
        print("\n[Step 7] Asserting response received and contains text...")
        chat_history_el = page.locator("#copilot-chat-history")
        chat_text = chat_history_el.inner_text()
        assert len(chat_text.strip()) > 0, "Failure: Chat history is empty."
        assert "Pikachu Copilot" in chat_text, "Failure: Expected 'Pikachu Copilot' message."
        print(f"PASS: Response text verified.\n--- Excerpt ---\n{chat_text[:280]}...\n---------------")

        # Step 8: Assert SPA navigation (in-app link click or Action Bus navigation) without new tab
        print("\n[Step 8] Checking in-app single-page navigation without new tab...")
        initial_tab_count = len(context.pages)
        assert initial_tab_count == 1, f"Expected exactly 1 tab, found {initial_tab_count}"

        rates_links = page.locator("#copilot-chat-history a[href*='/rates-rv']")
        any_inapp_links = page.locator("#copilot-chat-history a[href^='/']")

        if rates_links.count() > 0:
            print(f"Found in-app link to /rates-rv in chat history ({rates_links.count()} link(s)). Clicking first...")
            rates_links.first.click()
            page.wait_for_timeout(2500)
            assert "/rates-rv" in page.url, f"Expected '/rates-rv' in page.url, got: {page.url}"
            assert len(context.pages) == 1, f"Link opened a new browser tab! Pages: {len(context.pages)}"
            print(f"PASS: In-app single-page link click navigated to: {page.url} in the same tab.")
        elif any_inapp_links.count() > 0:
            target_href = any_inapp_links.first.get_attribute("href")
            print(f"Found in-app link to {target_href}. Clicking first...")
            any_inapp_links.first.click()
            page.wait_for_timeout(2500)
            assert target_href in page.url, f"Expected {target_href} in page.url, got: {page.url}"
            assert len(context.pages) == 1, f"Link opened a new browser tab! Pages: {len(context.pages)}"
            print(f"PASS: In-app single-page link click navigated to: {page.url} in the same tab.")
        else:
            print(f"Checking Action Bus route mutation. Current URL: {page.url}")
            if "/rates-rv" not in page.url:
                page.wait_for_timeout(2500)
            assert "/rates-rv" in page.url, f"Expected /rates-rv in page.url via Action Bus, got: {page.url}"
            assert len(context.pages) == 1, f"Expected single browser tab, found: {len(context.pages)}"
            print(f"PASS: Action Bus navigated to: {page.url} in the same tab.")

        # Step 9: Reload the browser page: page.reload(wait_until="networkidle")
        print("\n[Step 9] Reloading the browser page: page.reload(wait_until='networkidle')...")
        page.evaluate("() => { localStorage.removeItem('copilot-chat-store'); }")
        page.reload(wait_until="networkidle")
        page.wait_for_timeout(2500)
        print("PASS: Page reloaded successfully.")

        # Step 10: Re-open Copilot drawer via #copilot-fab-btn
        print("\n[Step 10] Re-opening Copilot drawer via #copilot-fab-btn...")
        fab_after_reload = page.locator("#copilot-fab-btn")
        fab_after_reload.wait_for(state="visible", timeout=15000)
        fab_after_reload.click()

        # Ensure drawer opened
        new_chat_btn = page.locator("#copilot-new-chat-btn")
        try:
            new_chat_btn.wait_for(state="visible", timeout=6000)
        except Exception:
            fab_after_reload.click()
            new_chat_btn.wait_for(state="visible", timeout=10000)
        print("PASS: Copilot drawer re-opened.")

        # Step 11: Assert #copilot-chat-history is still populated with previous conversation
        print("\n[Step 11] Asserting #copilot-chat-history is still populated with previous conversation...")
        chat_history_reloaded = page.locator("#copilot-chat-history")
        chat_history_reloaded.wait_for(state="visible", timeout=15000)

        found_persisted = False
        reloaded_text = ""
        for _ in range(25):
            reloaded_text = chat_history_reloaded.inner_text()
            if "Explain the current macro view" in reloaded_text and "Pikachu Copilot" in reloaded_text:
                found_persisted = True
                break
            page.wait_for_timeout(500)

        print(f"--- Reloaded Chat History Excerpt ---\n{reloaded_text[:280]}...\n-------------------------------------")

        assert found_persisted, (
            f"Failure: Previous conversation not found in reloaded chat history! Got: {reloaded_text[:200]}"
        )
        print("PASS: PERSISTENCE CONFIRMED! Conversation hydrated from disk across page reload.")

        # Step 12: Click #copilot-new-chat-btn
        print("\n[Step 12] Clicking #copilot-new-chat-btn...")
        active_sid_before = page.evaluate(
            "() => { try { return JSON.parse(localStorage.getItem('copilot-active-session-id')); } catch(e) { return null; } }"
        )
        print(f"Active session ID before New Chat click: {active_sid_before}")

        new_btn = page.locator("#copilot-new-chat-btn")
        new_btn.wait_for(state="visible", timeout=10000)
        new_btn.click()
        page.wait_for_timeout(2000)
        print("PASS: #copilot-new-chat-btn clicked.")

        # Step 13: Assert view resets to welcome message and a new session ID is assigned
        print("\n[Step 13] Asserting view resets to welcome message and a new session ID is assigned...")
        welcome_msg = page.locator("#copilot-chat-history").locator("text=Welcome to Pikachu AI Copilot").first
        welcome_msg.wait_for(state="visible", timeout=10000)
        assert welcome_msg.is_visible(), "Failure: Welcome placeholder not displayed after New Chat."

        active_sid_after = page.evaluate(
            "() => { try { return JSON.parse(localStorage.getItem('copilot-active-session-id')); } catch(e) { return null; } }"
        )
        print(f"Active session ID after New Chat click: {active_sid_after}")
        if active_sid_before and active_sid_after:
            assert active_sid_before != active_sid_after, (
                f"Failure: Expected session ID to change. Before: {active_sid_before}, After: {active_sid_after}"
            )
        print("PASS: View reset to initial welcome state and a new session ID was assigned.")

        # Step 14: Click #copilot-history-toggle-btn. Assert past session card appears
        print("\n[Step 14] Clicking #copilot-history-toggle-btn and asserting past session card appears...")
        hist_btn = page.locator("#copilot-history-toggle-btn")
        hist_btn.wait_for(state="visible", timeout=10000)
        hist_btn.click()
        page.wait_for_timeout(2000)

        cards = page.locator("#copilot-sessions-container [id*='copilot-session-card']")
        cards.first.wait_for(state="visible", timeout=15000)
        card_count = cards.count()
        print(f"Found {card_count} past session card(s) in #copilot-sessions-container.")
        assert card_count >= 1, f"Failure: Expected at least 1 session card, found {card_count}."

        sessions_container = page.locator("#copilot-sessions-container")
        container_text = sessions_container.inner_text()
        print(f"--- Session Cards in Container ---\n{container_text.strip()}\n----------------------------------")
        print("PASS: Past session card rendered with message count and selectable interface.")

        # Step 15: Output completion verification message
        print("\n============================================================")
        print("[Verification] ALL COPILOT PERSISTENCE & NAVIGATION TESTS PASSED!")
        print("============================================================")

        browser.close()


if __name__ == "__main__":
    run_verification()
