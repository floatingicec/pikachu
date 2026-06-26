import json
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.append(str(PROJECT_ROOT))

from scripts.populate_verified_curves import (
    load_audit,
    parse_curve_key,
    fetch_latest_snapshot,
    upsert_curve_object,
)


def _write_audit(path: Path) -> None:
    payload = {
        "_meta": {"generated_by": "test", "total_verified": 2},
        "curves": [
            {"region": "LATAM", "country": "BRL (Brazil)", "currency": "BRL",
             "IRS_Curve": "YCSW0234 Index", "FX_Pair": "USDBRL",
             "type": "OFFSHORE", "verified_at": "2026-06-24T00:00:00"},
            {"region": "CEEMEA", "country": "CZK (Czech Republic)", "currency": "CZK",
             "IRS_Curve": "YCSW0230 Index", "FX_Pair": "USDCZK",
             "type": "OFFSHORE", "verified_at": "2026-06-24T00:00:00"},
        ],
    }
    path.write_text(json.dumps(payload, indent=2))


def test_load_audit(tmp_path):
    audit = tmp_path / "verified.json"
    _write_audit(audit)
    records = load_audit(audit)
    assert len(records) == 2
    assert records[0]["currency"] == "BRL"


def test_parse_curve_key_known():
    assert parse_curve_key("BRL (Brazil)") == "BRL-OIS"
    assert parse_curve_key("CZK (Czech Republic)") == "CZK-OIS"


def test_parse_curve_key_unknown_returns_default():
    assert parse_curve_key("ZZZ (Zed)") == "ZZZ-OIS"


def test_fetch_latest_snapshot_returns_dict():
    mock_bw = MagicMock()
    mock_bw.bulkref.return_value = pd.DataFrame({
        "value": ["2Y", "5Y", "10Y", 5.0, 5.5, 6.0]
    })
    snap = fetch_latest_snapshot("YCSW0234 Index", con=mock_bw)
    assert snap == {"2Y": 5.0, "5Y": 5.5, "10Y": 6.0}


def test_fetch_latest_snapshot_empty():
    mock_bw = MagicMock()
    mock_bw.bulkref.return_value = pd.DataFrame()
    assert fetch_latest_snapshot("YCSW9999 Index", con=mock_bw) == {}


def test_upsert_curve_object_executes_parameterized_sql():
    mock_engine = MagicMock()
    mock_conn = MagicMock()
    mock_engine.begin.return_value.__enter__.return_value = mock_conn

    upsert_curve_object(
        engine=mock_engine,
        curve_id=999,
        curve_key="BRL-OIS",
        currency="BRL",
        curve_type="OFFSHORE",
        as_of_date="2026-06-24",
        source="bql_verified",
        bbg_ticker="YCSW0234 Index",
        tenor_rates={"2Y": 5.0, "5Y": 5.5, "10Y": 6.0},
    )

    assert mock_conn.execute.call_count >= 1
    call_args = mock_conn.execute.call_args
    sql_text = str(call_args[0][0])
    assert "INSERT INTO curve_objects" in sql_text
    assert "ON DUPLICATE KEY UPDATE" in sql_text
    params = call_args[0][1]
    assert params["bbg_ticker"] == "YCSW0234 Index"
    assert params["curve_id"] == 999