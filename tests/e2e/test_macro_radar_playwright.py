# -*- coding: utf-8 -*-
"""
End-to-End Playwright Browser Verification for Macro Monitor 8-Card Dislocation Radar.
Target URL: http://127.0.0.1:8050/macro-monitor

Assertions:
1. .dash-fe-error count == 0
2. Exactly 8 radar cards rendered in the DOM
3. Zero occurrences of IEEE NaNs across all card text (+nan, $nan, nanσ, or standalone nan)
4. All 8 indicators present with expected units:
   - US 2s10s Spread (with bps)
   - US 10Y Breakeven (with %)
   - Global Manufacturing PMI (diffusion value between 35 and 65)
   - Copper / Gold Ratio
   - HY Corporate Credit (HYG) (with $)
   - US Dollar Index (DXY)
   - CBOE VIX Index
   - Asian Basket (e.g. SGD/THB/KRW 6M Forward Basket)
"""

import sys
import re
import pytest
from playwright.sync_api import sync_playwright

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')


def test_macro_dislocation_radar_playwright():
    url = "http://127.0.0.1:8050/macro-monitor"
    
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_context(viewport={"width": 1600, "height": 1000}).new_page()
        
        response = page.goto(url, wait_until="domcontentloaded", timeout=25000)
        assert response and response.status == 200, f"Page load failed with status {response.status if response else 'None'}"
        
        page.wait_for_timeout(3000)
        page.wait_for_selector("#macro-monitor-tab-content", timeout=15000)
        page.wait_for_selector("text=Top Macro Dislocation & Relative Valuation Radar", timeout=15000)
        
        # 1. Assert .dash-fe-error count is 0
        fe_errors = page.locator(".dash-fe-error").all()
        assert len(fe_errors) == 0, f"Expected 0 dash-fe-error elements, found {len(fe_errors)}"
        
        # 2. Locate radar cards
        cards = page.locator("#macro-monitor-tab-content .card").all()
        radar_cards = [c for c in cards if "σ" in c.inner_text()]
        assert len(radar_cards) == 8, f"Expected exactly 8 radar cards, found {len(radar_cards)}"
        
        card_data = []
        for idx, card in enumerate(radar_cards, 1):
            text = card.inner_text().strip()
            # Assert zero occurrences of NaN values
            nan_match = re.search(r"(?i)(\+nan|\$nan|nan[σ%]|[\s\$\+\-\(]nan[\s\)\,\.\:σ]|\bnan\b)", text)
            assert not nan_match, f"Card {idx} contains NaN token in text: {text}"
            card_data.append(text)
            
        full_cards_text = "\n---\n".join(card_data)
        
        # 3. Assert all 8 required indicators
        required_indicators = [
            ("US 2s10s Spread", r"US 2s10s Spread", r"bps"),
            ("US 10Y Breakeven", r"US 10Y Breakeven", r"%"),
            ("Global Manufacturing PMI", r"Global Manufacturing PMI", None),
            ("Copper / Gold Ratio", r"Copper / Gold Ratio", None),
            ("HY Corporate Credit (HYG)", r"HY Corporate Credit \(HYG\)", r"\$"),
            ("US Dollar Index (DXY)", r"US Dollar Index \(DXY\)", None),
            ("CBOE VIX Index", r"CBOE VIX Index", None),
            ("Asian Basket", r"(SGD|THB|KRW|MYR|IDR|INR|PHP|CNH).*Forward Basket", None)
        ]
        
        for name, pattern, unit_pattern in required_indicators:
            match = re.search(pattern, full_cards_text, re.IGNORECASE)
            assert match, f"Required indicator '{name}' not found in rendered radar cards"
            
            if unit_pattern:
                card_for_ind = [c for c in card_data if re.search(pattern, c, re.IGNORECASE)]
                assert card_for_ind, f"Could not find card matching '{name}'"
                assert re.search(unit_pattern, card_for_ind[0]), f"Unit pattern '{unit_pattern}' not found for '{name}' in:\n{card_for_ind[0]}"
                
        # 4. Assert PMI diffusion value bounds [35, 65]
        pmi_card = [c for c in card_data if "Global Manufacturing PMI" in c][0]
        pmi_val_match = re.search(r"(\d+(\.\d+)?)", pmi_card)
        assert pmi_val_match, f"Could not parse PMI value from card: {pmi_card}"
        pmi_val = float(pmi_val_match.group(1))
        assert 35.0 <= pmi_val <= 65.0, f"PMI value {pmi_val} outside diffusion bounds [35, 65]"
        
        browser.close()


if __name__ == "__main__":
    test_macro_dislocation_radar_playwright()
    print("All Playwright checks PASSED successfully.")
