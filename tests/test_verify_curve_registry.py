import json
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.append(str(PROJECT_ROOT))

from scripts.verify_curve_registry import verify_curves, write_verified_curves


def _mock_bql_with_curves(curve_tickers):
    """Build a BQL mock that returns a populated DataFrame for each known curve."""
    mock = MagicMock()
    def side_effect(ticker, fields):
        if ticker in curve_tickers:
            return pd.DataFrame({"name": ["Tenor", "Mid Yield"], "value": ["2Y", 5.0]})
        return pd.DataFrame(columns=["name", "value"])
    mock.get.side_effect = side_effect
    return mock


def test_verify_curves_all_pass(tmp_path: Path) -> None:
    latam_file = tmp_path / "latam.json"
    latam_file.write_text(json.dumps({
        "LATAM_MACRO_CURVES": {
            "BRL (Brazil)": {"IRS_Curve": "YCSW0234 Index", "FX_Pair": "USDBRL"},
            "MXN (Mexico)": {"IRS_Curve": "YCSW0055 Index", "FX_Pair": "USDMXN"},
        }
    }))

    bql = _mock_bql_with_curves({"YCSW0234 Index", "YCSW0055 Index"})
    verified, failed = verify_curves([latam_file], bql=bql)

    assert len(verified) == 2
    assert len(failed) == 0


def test_verify_curves_one_fails(tmp_path: Path) -> None:
    latam_file = tmp_path / "latam.json"
    latam_file.write_text(json.dumps({
        "LATAM_MACRO_CURVES": {
            "BRL (Brazil)": {"IRS_Curve": "YCSW0234 Index", "FX_Pair": "USDBRL"},
            "MXN (Mexico)": {"IRS_Curve": "YCSW9999 Index", "FX_Pair": "USDMXN"},
        }
    }))

    bql = _mock_bql_with_curves({"YCSW0234 Index"})
    verified, failed = verify_curves([latam_file], bql=bql)

    assert len(verified) == 1
    assert len(failed) == 1
    assert failed[0][1] == "YCSW9999 Index"


def test_write_verified_curves_creates_audit_file(tmp_path: Path) -> None:
    audit = tmp_path / "verified.json"
    verified_records = [
        {"region": "LATAM", "country": "BRL (Brazil)", "currency": "BRL",
         "IRS_Curve": "YCSW0234 Index", "FX_Pair": "USDBRL",
         "type": "OFFSHORE", "verified_at": "2026-06-24T00:00:00"},
    ]
    write_verified_curves(verified_records, audit)
    on_disk = json.loads(audit.read_text())
    assert on_disk["curves"][0]["country"] == "BRL (Brazil)"


def test_verify_curves_offline_mode_skips_bql(tmp_path: Path) -> None:
    latam_file = tmp_path / "latam.json"
    latam_file.write_text(json.dumps({
        "LATAM_MACRO_CURVES": {
            "BRL (Brazil)": {"IRS_Curve": "YCSW0234 Index", "FX_Pair": "USDBRL"},
        }
    }))
    verified, failed = verify_curves([latam_file], bql=None)
    assert len(verified) == 0
    assert len(failed) == 1
