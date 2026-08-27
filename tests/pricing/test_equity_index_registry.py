import json
from pathlib import Path
import pytest


def test_hsi_registry_schema():
    path = Path("config/indices/hsi.json")
    assert path.is_file(), "config/indices/hsi.json must exist"
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    assert data["index_code"] == "HSI"
    assert data["index_name"] == "Hang Seng Index"
    
    constituents = data["constituents"]
    assert 60 <= len(constituents) <= 85, f"Expected 60-85 constituents, got {len(constituents)}"
    
    total_weight = sum(c["weight_pct"] for c in constituents)
    assert 99.0 <= total_weight <= 101.0, f"Total weight {total_weight} must sum to ~100%"
    
    sectors = set()
    for c in constituents:
        assert "symbol" in c and isinstance(c["symbol"], str) and len(c["symbol"]) > 0
        assert "name" in c and isinstance(c["name"], str) and len(c["name"]) > 0
        assert "sector" in c and isinstance(c["sector"], str) and len(c["sector"]) > 0
        assert "weight_pct" in c and isinstance(c["weight_pct"], (int, float)) and c["weight_pct"] > 0
        assert "category_tags" in c and isinstance(c["category_tags"], list) and len(c["category_tags"]) > 0
        sectors.add(c["sector"])
        
    expected_major_sectors = {
        "Financials",
        "Information Technology",
        "Consumer Discretionary",
        "Energy",
        "Telecommunications",
        "Healthcare",
        "Properties & Construction",
        "Utilities",
        "Industrials",
        "Materials",
    }
    for sec in expected_major_sectors:
        assert sec in sectors, f"Expected major sector '{sec}' in HSI constituents"


def test_kospi200_registry_schema():
    path = Path("config/indices/kospi200.json")
    assert path.is_file(), "config/indices/kospi200.json must exist"
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    assert data["index_code"] in ("KOSPI200", "KOSPI 200")
    assert "KOSPI" in data["index_name"]
    
    constituents = data["constituents"]
    assert len(constituents) >= 100, f"Expected >=100 constituents, got {len(constituents)}"
    
    total_weight = sum(c["weight_pct"] for c in constituents)
    assert 99.0 <= total_weight <= 101.0, f"Total weight {total_weight} must sum to ~100%"
    
    for c in constituents:
        assert "symbol" in c and isinstance(c["symbol"], str) and len(c["symbol"]) > 0
        assert "name" in c and isinstance(c["name"], str) and len(c["name"]) > 0
        assert "sector" in c and isinstance(c["sector"], str) and len(c["sector"]) > 0
        assert "weight_pct" in c and isinstance(c["weight_pct"], (int, float)) and c["weight_pct"] > 0
        assert "category_tags" in c and isinstance(c["category_tags"], list)


def test_ftse_a50_registry_schema():
    path = Path("config/indices/ftse_a50.json")
    assert path.is_file(), "config/indices/ftse_a50.json must exist"
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    assert data["index_code"] in ("FTSE_A50", "A50", "FTSE China A50")
    assert "A50" in data["index_name"] or "FTSE" in data["index_name"]
    
    constituents = data["constituents"]
    assert len(constituents) >= 45, f"Expected >=45 constituents, got {len(constituents)}"
    
    total_weight = sum(c["weight_pct"] for c in constituents)
    assert 99.0 <= total_weight <= 101.0, f"Total weight {total_weight} must sum to ~100%"
    
    for c in constituents:
        assert "symbol" in c and isinstance(c["symbol"], str) and len(c["symbol"]) > 0
        assert "name" in c and isinstance(c["name"], str) and len(c["name"]) > 0
        assert "sector" in c and isinstance(c["sector"], str) and len(c["sector"]) > 0
        assert "weight_pct" in c and isinstance(c["weight_pct"], (int, float)) and c["weight_pct"] > 0
        assert "category_tags" in c and isinstance(c["category_tags"], list)
