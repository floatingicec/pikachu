import pandas as pd
import pytest
from unittest.mock import patch, MagicMock

from src.core.trade_ideas_db import (
    save_candidates,
    load_active_candidates,
    archive_candidate,
    init_db,
    save_action_packs,
    load_action_audit,
    update_action_audit_status,
)
from src.dash_app.tabs.trade_idea_funnel_tab import CANDIDATE_COLUMNS

@pytest.fixture
def mock_duckdb_con():
    mock_con = MagicMock()
    mock_con.execute.return_value = mock_con
    # Default to returning an empty dataframe
    mock_con.df.return_value = pd.DataFrame(columns=[
        "id", "created_at", "candidate", "asset_class", "source", 
        "expression", "priority", "evidence", "status"
    ])
    return mock_con

def test_init_db(mock_duckdb_con):
    with patch("duckdb.connect", return_value=mock_duckdb_con) as mock_connect:
        init_db()
        mock_connect.assert_called_once()
        mock_duckdb_con.execute.assert_called()
        queries = "\n".join(call.args[0] for call in mock_duckdb_con.execute.call_args_list)
        assert "CREATE TABLE IF NOT EXISTS trade_idea_candidates" in queries
        assert "CREATE TABLE IF NOT EXISTS trade_idea_action_audit" in queries

def test_save_candidates_empty():
    with patch("duckdb.connect") as mock_connect:
        save_candidates(pd.DataFrame())
        mock_connect.assert_not_called()

def test_save_candidates_invalid_columns():
    with patch("duckdb.connect") as mock_connect:
        save_candidates(pd.DataFrame({"Wrong": [1]}))
        mock_connect.assert_not_called()

def test_save_candidates_valid(mock_duckdb_con):
    df = pd.DataFrame([{
        "Candidate": "EURUSD LONG",
        "Asset Class": "FX",
        "Source": "FX Carry",
        "Expression": "Forward",
        "Priority": "High",
        "Evidence": "Carry looks good"
    }])
    
    with patch("duckdb.connect", return_value=mock_duckdb_con) as mock_connect:
        save_candidates(df)
        mock_connect.assert_called_once()
        mock_duckdb_con.register.assert_called_once()
        mock_duckdb_con.execute.assert_called()
        
        query = mock_duckdb_con.execute.call_args[0][0]
        assert "INSERT INTO trade_idea_candidates" in query
        assert "ON CONFLICT (id) DO UPDATE" in query

def test_load_active_candidates_empty(mock_duckdb_con):
    with patch("src.core.trade_ideas_db.get_duckdb", return_value=mock_duckdb_con):
        df = load_active_candidates()
        assert df.empty
        assert list(df.columns) == CANDIDATE_COLUMNS

def test_load_active_candidates_with_data(mock_duckdb_con):
    # Mock data returned by DB
    mock_db_df = pd.DataFrame([{
        "id": "EURUSD_LONG_FX_Carry",
        "created_at": "2024-01-01",
        "candidate": "EURUSD LONG",
        "asset_class": "FX",
        "source": "FX Carry",
        "expression": "Forward",
        "priority": "High",
        "evidence": "Carry looks good",
        "status": "Active"
    }])
    mock_duckdb_con.df.return_value = mock_db_df
    
    with patch("src.core.trade_ideas_db.get_duckdb", return_value=mock_duckdb_con):
        df = load_active_candidates()
        assert not df.empty
        assert len(df) == 1
        assert list(df.columns) == CANDIDATE_COLUMNS
        assert df.iloc[0]["Candidate"] == "EURUSD LONG"

def test_archive_candidate(mock_duckdb_con):
    with patch("duckdb.connect", return_value=mock_duckdb_con) as mock_connect:
        archive_candidate("EURUSD_LONG_FX_Carry")
        mock_connect.assert_called_once()
        mock_duckdb_con.execute.assert_called_once_with(
            "UPDATE trade_idea_candidates SET status = 'Archived' WHERE id = ?", 
            ("EURUSD_LONG_FX_Carry",)
        )


def test_save_action_packs_flattens_workflow_handoffs(mock_duckdb_con):
    packs = [
        {
            "candidate": "USDJPY LONG",
            "priority": "High",
            "evidence": "Carry +125 bps",
            "actions": [
                {
                    "label": "Backtest",
                    "route": "/backtest",
                    "href": "/backtest?prefill=abc",
                    "summary": "momentum on USDJPY Curncy",
                    "payload": {"bt_symbol": "USDJPY Curncy"},
                }
            ],
        }
    ]

    with patch("duckdb.connect", return_value=mock_duckdb_con) as mock_connect:
        save_action_packs(packs)

    mock_connect.assert_called_once()
    mock_duckdb_con.register.assert_called_once()
    query = "\n".join(call.args[0] for call in mock_duckdb_con.execute.call_args_list)
    assert "INSERT INTO trade_idea_action_audit" in query
    registered_df = mock_duckdb_con.register.call_args.args[1]
    assert registered_df.iloc[0]["candidate"] == "USDJPY LONG"
    assert registered_df.iloc[0]["action_label"] == "Backtest"
    assert registered_df.iloc[0]["payload_json"] == '{"bt_symbol":"USDJPY Curncy"}'


def test_save_action_packs_preserves_existing_pm_lifecycle_status(mock_duckdb_con):
    packs = [
        {
            "candidate": "USDJPY LONG",
            "priority": "High",
            "evidence": "Carry +125 bps",
            "actions": [
                {
                    "label": "Backtest",
                    "route": "/backtest",
                    "href": "/backtest?prefill=abc",
                    "summary": "momentum on USDJPY Curncy",
                    "payload": {"bt_symbol": "USDJPY Curncy"},
                }
            ],
        }
    ]

    with patch("duckdb.connect", return_value=mock_duckdb_con):
        save_action_packs(packs)

    query = "\n".join(call.args[0] for call in mock_duckdb_con.execute.call_args_list)
    assert "status = 'Staged'" not in query
    assert "status = EXCLUDED.status" not in query


def test_load_action_audit_maps_database_rows_to_pm_table(mock_duckdb_con):
    mock_duckdb_con.df.return_value = pd.DataFrame(
        [
            {
                "created_at": "2026-07-20",
                "id": "USDJPY_LONG_Backtest",
                "candidate": "USDJPY LONG",
                "priority": "High",
                "action_label": "Backtest",
                "route": "/backtest",
                "href": "/backtest?prefill=abc",
                "summary": "momentum on USDJPY Curncy",
                "review_note": "Validated after walk-forward check.",
                "status": "Staged",
            }
        ]
    )

    with patch("src.core.trade_ideas_db.get_duckdb", return_value=mock_duckdb_con):
        df = load_action_audit()

    assert list(df.columns) == ["Action ID", "Created At", "Candidate", "Priority", "Action", "Route", "Open", "Summary", "Status", "Review Note"]
    assert df.iloc[0]["Action ID"] == "USDJPY_LONG_Backtest"
    assert df.iloc[0]["Candidate"] == "USDJPY LONG"
    assert df.iloc[0]["Action"] == "Backtest"
    assert df.iloc[0]["Open"] == "[Open](/backtest?prefill=abc)"
    assert df.iloc[0]["Review Note"] == "Validated after walk-forward check."


def test_update_action_audit_status_allows_pm_lifecycle_states(mock_duckdb_con):
    with patch("duckdb.connect", return_value=mock_duckdb_con) as mock_connect:
        update_action_audit_status("USDJPY_LONG_Backtest", "Validated", "Walk-forward was acceptable.")

    mock_connect.assert_called_once()
    mock_duckdb_con.execute.assert_called_once_with(
        "UPDATE trade_idea_action_audit SET status = ?, review_note = ? WHERE id = ?",
        ("Validated", "Walk-forward was acceptable.", "USDJPY_LONG_Backtest"),
    )


def test_update_action_audit_status_rejects_unknown_states(mock_duckdb_con):
    with patch("duckdb.connect", return_value=mock_duckdb_con) as mock_connect:
        update_action_audit_status("USDJPY_LONG_Backtest", "YOLO", "bad state")

    mock_connect.assert_not_called()
