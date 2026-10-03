import sys
from pathlib import Path
root = Path('.').resolve()
sys.path.insert(0, str(root))

from src.data import unified_dao
from src.dash_app.tabs.database_tab import layout, switch_database_server_callback, ping_database

def test_database_tab_layout_render():
    comp_layout = layout()
    assert comp_layout is not None

def test_database_server_switch_callback():
    alert, trigger = switch_database_server_callback(1, "nas-cy:3307")
    assert trigger is True
    assert alert.color == "success"

    # Reset back to 192.168.8.113:3307
    alert_reset, trigger_reset = switch_database_server_callback(2, "192.168.8.113:3307")
    assert trigger_reset is True
    assert alert_reset.color == "success"

def test_ping_database_after_switch():
    out = ping_database(0, 0, True)
    assert out is not None

