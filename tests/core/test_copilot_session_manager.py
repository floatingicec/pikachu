import json
from pathlib import Path
import pytest
from src.core.copilot_session_manager import CopilotSessionManager


@pytest.fixture
def session_mgr(tmp_path):
    return CopilotSessionManager(storage_dir=tmp_path / "copilot_sessions")


def test_create_and_load_session(session_mgr):
    session_id = session_mgr.create_session(initial_title="Test Session", context={"route": "/dashboard"})
    assert session_id.startswith("copilot-")
    assert (session_mgr.storage_dir / f"{session_id}.json").exists()

    session = session_mgr.load_session(session_id)
    assert session is not None
    assert session["session_id"] == session_id
    assert session["title"] == "Test Session"
    assert session["context"] == {"route": "/dashboard"}
    assert session["messages"] == []
    assert "created_at" in session
    assert "updated_at" in session


def test_save_session_and_auto_title(session_mgr):
    session_id = session_mgr.create_session()
    messages = [
        {"role": "user", "content": "Backtest USDKRW Carry with 4-hour hedge", "timestamp": 100.0},
        {"role": "assistant", "content": "Backtest completed with Sharpe 1.45", "timestamp": 102.0},
    ]
    session_mgr.save_session(session_id, messages)

    loaded = session_mgr.load_session(session_id)
    assert loaded is not None
    assert len(loaded["messages"]) == 2
    assert "Backtest USDKRW Carry" in loaded["title"]

    # Verify index is also updated
    indexed = session_mgr.list_sessions()
    target = next((item for item in indexed if item["session_id"] == session_id), None)
    assert target is not None
    assert target["message_count"] == 2
    assert "Backtest USDKRW Carry" in target["title"]

    # Verify clear_session
    cleared = session_mgr.clear_session(session_id)
    assert cleared is True
    reloaded = session_mgr.load_session(session_id)
    assert reloaded["messages"] == []
    assert reloaded["title"] == "New Chat"


def test_list_and_delete_sessions(session_mgr):
    s1 = session_mgr.create_session("First")
    s2 = session_mgr.create_session("Second")

    sessions = session_mgr.list_sessions()
    assert len(sessions) == 2
    assert any(s["session_id"] == s1 for s in sessions)
    assert any(s["session_id"] == s2 for s in sessions)

    file_s1 = session_mgr.storage_dir / f"{s1}.json"
    assert file_s1.exists()

    deleted = session_mgr.delete_session(s1)
    assert deleted is True
    assert session_mgr.load_session(s1) is None
    assert not file_s1.exists()
    assert len(session_mgr.list_sessions()) == 1


def test_derive_title_from_prompt(session_mgr):
    prompt_long = "  What   is   the\ncurrent 2s5s10s butterfly spread?  "
    title_long = session_mgr.derive_title_from_prompt(prompt_long)
    assert title_long == "What is the current 2s5s10s butt..."
    assert len(title_long) == 35  # 32 chars + 3 dots

    title_custom = session_mgr.derive_title_from_prompt(prompt_long, max_chars=27)
    assert title_custom == "What is the current 2s5s10s..."

    short_prompt = "Quick check"
    assert session_mgr.derive_title_from_prompt(short_prompt) == "Quick check"
    assert session_mgr.derive_title_from_prompt("") == "New Chat"
    assert session_mgr.derive_title_from_prompt("   ") == "New Chat"
