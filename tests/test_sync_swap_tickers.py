from unittest.mock import MagicMock
import pandas as pd
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.append(str(PROJECT_ROOT))

from scripts.sync_swap_tickers import resolve_tickers, FALLBACK_MAPPINGS

def test_resolve_tickers_offline():
    # When Bloomberg is offline/unreachable, it should return the fallback mapping
    res = resolve_tickers(use_live=False)
    assert res["SGD-OIS"]["2Y"] == "SDSOA2 Curncy"
    assert res["CNY-3m"]["5Y"] == "CCSWNI5 Curncy"
    assert res["HKD-3m"]["10Y"] == "HDSW10 Curncy"

def test_resolve_tickers_mock_live():
    mock_con = MagicMock()
    
    def side_effect(bbg_curve, field):
        tickers_map = {
            "YCSW0195 Index": ["JYSOA2 Curncy", "JYSOA5 Curncy", "JYSOA10 Curncy"],
            "YCSW0181 Index": ["CCSWNI2 Curncy", "CCSWNI5 Curncy", "CCSWNI10 Curncy"],
            "YCSW0057 Index": ["KWSW2 Curncy", "KWSW5 Curncy", "KWSW10 Curncy"],
            "YCSW0527 Index": ["SDSOA2 Curncy", "SDSOA5 Curncy", "SDSOA10 Curncy"],
            "YCSW0010 Index": ["HDSW2 Curncy", "HDSW5 Curncy", "HDSW10 Curncy"],
            "YCSW0146 Index": ["THBOS2 Curncy", "THBOS5 Curncy", "THBOS10 Curncy"]
        }
        tickers = tickers_map.get(bbg_curve, [])
        return pd.DataFrame({"value": tickers})
        
    mock_con.bulkref.side_effect = side_effect
    
    res = resolve_tickers(use_live=True, con=mock_con)
    
    # Assert curve-specific matches
    assert res["JPY-OIS"]["2Y"] == "JYSOA2 Curncy"
    assert res["CNY-3m"]["5Y"] == "CCSWNI5 Curncy"
    assert res["SGD-OIS"]["10Y"] == "SDSOA10 Curncy"
    assert res == FALLBACK_MAPPINGS

def test_resolve_tickers_exception():
    mock_con = MagicMock()
    mock_con.bulkref.side_effect = Exception("Bloomberg Offline")
    res = resolve_tickers(use_live=True, con=mock_con)
    # It should fallback to FALLBACK_MAPPINGS
    assert res == FALLBACK_MAPPINGS

def test_update_config_files(tmp_path):
    from scripts.sync_swap_tickers import update_config_files
    import json
    # Mock universes.json
    univ_file = tmp_path / "universes.json"
    univ_content = {
        "Asia 2 year rates": ["CCNYS2 Curncy", "SDYS2 Curncy"],
        "Asia 5 year rates": ["CCNYS5 Curncy", "SDYS5 Curncy"]
    }
    univ_file.write_text(json.dumps(univ_content, indent=2))
    
    # Mock signal_base.py
    sb_file = tmp_path / "signal_base.py"
    sb_content = '    "Asia 2 year rates": [\n        "CCNYS2", "SDYS2"\n    ],\n    "CCNYS2": "CCNYS2 Curncy",\n    "SDYS2": "SDYS2 Curncy",'
    sb_file.write_text(sb_content)

    # Mock extract_swap_rates.py
    ex_file = tmp_path / "extract_swap_rates.py"
    ex_content = '    curve_mappings = {\n        "CNY-3m": "CCNYS",\n        "SGD-OIS": "SDYS"\n    }'
    ex_file.write_text(ex_content)
    
    mappings = {
        "CNY-3m": {"2Y": "CCSWNI2 Curncy", "5Y": "CCSWNI5 Curncy"},
        "SGD-OIS": {"2Y": "SDSOA2 Curncy", "5Y": "SDSOA5 Curncy"}
    }
    
    update_config_files(mappings, universes_path=univ_file, signal_base_path=sb_file, extract_path=ex_file)
    
    # Assert universes.json updated
    updated_univ = json.loads(univ_file.read_text())
    assert "CCSWNI2 Curncy" in updated_univ["Asia 2 year rates"]
    assert "SDSOA2 Curncy" in updated_univ["Asia 2 year rates"]
    assert "CCNYS2 Curncy" not in updated_univ["Asia 2 year rates"]
    
    # Assert signal_base.py updated
    updated_sb = sb_file.read_text()
    assert '"CCSWNI2"' in updated_sb
    assert '"SDSOA2"' in updated_sb
    assert '"CCNYS2"' not in updated_sb

    # Assert extract_swap_rates.py updated
    updated_ex = ex_file.read_text()
    assert '"CNY-3m": "CCSWNI"' in updated_ex
    assert '"SGD-OIS": "SDSOA"' in updated_ex

def test_resolve_tickers_with_non_string_values():
    import numpy as np
    mock_con = MagicMock()
    
    def side_effect(bbg_curve, field):
        if bbg_curve == "YCSW0195 Index":
            tickers = ["JYSOA2 Curncy", None, np.nan, "JYSOA5 Curncy", 12345]
        else:
            tickers = []
        return pd.DataFrame({"value": tickers})
        
    mock_con.bulkref.side_effect = side_effect
    
    res = resolve_tickers(use_live=True, con=mock_con)
    assert res["JPY-OIS"]["2Y"] == "JYSOA2 Curncy"
    assert res["JPY-OIS"]["5Y"] == "JYSOA5 Curncy"

def test_update_database_tables():
    from scripts.sync_swap_tickers import update_database_tables
    mock_engine = MagicMock()
    mock_conn = MagicMock()
    mock_engine.begin.return_value.__enter__.return_value = mock_conn
    
    mappings = {
        "CNY-3m": {"2Y": "CCSWNI2 Curncy", "5Y": "CCSWNI5 Curncy"},
        "SGD-OIS": {"2Y": "SDSOA2 Curncy", "5Y": "SDSOA5 Curncy"}
    }
    
    update_database_tables(mappings, mock_engine)
    
    # Check that update queries were executed
    assert mock_conn.execute.call_count >= 4

def test_main_success(monkeypatch):
    from scripts.sync_swap_tickers import main
    import sys
    
    mock_resolve = MagicMock(return_value={})
    mock_update_config = MagicMock()
    mock_update_db = MagicMock()
    mock_engine = MagicMock()
    mock_run = MagicMock()
    
    monkeypatch.setattr("scripts.sync_swap_tickers.resolve_tickers", mock_resolve)
    monkeypatch.setattr("scripts.sync_swap_tickers.update_config_files", mock_update_config)
    monkeypatch.setattr("scripts.sync_swap_tickers.update_database_tables", mock_update_db)
    monkeypatch.setattr("sqlalchemy.create_engine", lambda url: mock_engine)
    monkeypatch.setattr("subprocess.run", mock_run)
    
    # Mock sys.argv to emulate calling script with --force-live
    monkeypatch.setattr("sys.argv", ["sync_swap_tickers.py", "--force-live"])
    
    # Mock Bloomberg connection module
    mock_bw = MagicMock()
    mock_bw.get_connection.return_value = MagicMock()
    sys.modules["src.core.api_bloomberg"] = mock_bw
    
    main()
    
    assert mock_resolve.called
    assert mock_update_config.called
    assert mock_update_db.called
    assert mock_run.called
