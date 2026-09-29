import pytest
from src.strategies.event_playbook import get_event_playbook
from src.data.sync_freshness import ensure_fresh_catalog_dates, get_latest_market_date

def test_event_playbook_contains_2026_events():
    playbook = get_event_playbook()
    # Check FOMC dates in catalog
    fomc_events = playbook.get_event_history("FOMC Rate Decision")
    assert not fomc_events.empty, "FOMC events catalog empty"
    
    dates = fomc_events["date"].astype(str).tolist()
    has_2026 = any("2026" in d for d in dates)
    assert has_2026, f"Event catalog terminates before 2026. Latest: {max(dates)}"

def test_fresh_catalog_dates():
    catalog = ensure_fresh_catalog_dates()
    assert "FOMC" in catalog
    assert any("2026" in d for d in catalog["FOMC"])
    assert "2026" in str(get_latest_market_date())
