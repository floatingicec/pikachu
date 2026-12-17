import pytest
from dash.development.base_component import Component
from src.dash_app.components.restart_modal import (
    render_restart_button,
    render_restart_modal,
    trigger_detached_restart,
)

def test_render_restart_button():
    btn = render_restart_button()
    assert isinstance(btn, Component)
    assert getattr(btn, "id", None) == "btn-open-restart-modal"

def test_render_restart_modal():
    modal = render_restart_modal()
    assert isinstance(modal, Component)

def test_trigger_detached_restart_callable():
    assert callable(trigger_detached_restart)

def test_layout_contains_restart_components():
    from src.dash_app.layout import get_layout
    root = get_layout()
    assert "btn-open-restart-modal" in str(root)
    assert "restart-modal" in str(root)

def test_header_restart_button_has_isolated_scope():
    from src.dash_app.components.restart_modal import render_restart_button
    btn = render_restart_button()
    assert getattr(btn, "id", None) == "btn-open-restart-modal"
    # Ensure custom data attributes prevent accidental click targeting
    assert getattr(btn, "title", None) == "Restart Dashboard Process"
    assert getattr(btn, "data-scope", None) == "global-header-control"
    assert getattr(btn, "data-action", None) == "restart-server"


def test_health_payload_includes_pid_and_boot_id():
    import os
    from src.dash_app.health import SERVER_BOOT_ID, build_health_payload

    payload = build_health_payload()
    assert payload["pid"] == os.getpid()
    assert payload["boot_id"] == SERVER_BOOT_ID
    assert SERVER_BOOT_ID.startswith(f"{os.getpid()}-")


def test_handle_confirm_restart_returns_boot_id_and_resets_interval(monkeypatch):
    from dash import no_update
    from src.dash_app.components import restart_modal as rm
    from src.dash_app.health import SERVER_BOOT_ID

    calls = []
    monkeypatch.setattr(rm, "trigger_detached_restart", lambda delay_seconds=0.5: calls.append(delay_seconds))

    assert rm.handle_confirm_restart(None) == (no_update, no_update, no_update, no_update, no_update)
    assert calls == []

    confirm_style, loading_style, disabled, n_intervals, state = rm.handle_confirm_restart(1)
    assert confirm_style == {"display": "none"}
    assert loading_style == {"display": "block"}
    assert disabled is False
    assert n_intervals == 0
    assert state["status"] == "restarting"
    assert state["old_boot_id"] == SERVER_BOOT_ID
    assert isinstance(state["run_id"], int)
    assert len(calls) == 1


def test_restart_modal_has_status_ids_and_unbounded_interval():
    from pathlib import Path

    modal_str = str(render_restart_modal())
    assert "restart-status-heading" in modal_str
    assert "restart-status-message" in modal_str
    assert "max_intervals=-1" in modal_str

    src = (Path(__file__).resolve().parents[2] / "src" / "dash_app" / "components" / "restart_modal.py").read_text(encoding="utf-8")
    assert "/healthz?_=" in src
    assert "boot_id" in src
    assert "sawDown" in src
    assert "__pikaRestartTimer" in src


def test_restart_runner_collect_targets_dedups_and_excludes_shells(monkeypatch):
    import importlib.util
    from pathlib import Path
    from types import SimpleNamespace

    runner_path = Path(__file__).resolve().parents[2] / "scripts" / "restart_runner.py"
    spec = importlib.util.spec_from_file_location("restart_runner_mod", runner_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    class _FakeProc:
        def __init__(self, pid, name, cmdline):
            self.pid = pid
            self._name = name
            self._cmdline = cmdline
            self.info = {"pid": pid, "name": name, "cmdline": cmdline}

        def name(self):
            return self._name

        def cmdline(self):
            return self._cmdline

    dash_proc = _FakeProc(2001, "python.exe", ["python.exe", "-u", "pikachu_dash.py"])
    shell_proc = _FakeProc(2002, "powershell.exe", ["powershell.exe", "-c", "python pikachu_dash.py"])
    self_runner = _FakeProc(2003, "python.exe", ["python.exe", "scripts/restart_runner.py"])
    other_listener = _FakeProc(2004, "python.exe", ["python.exe", "alt_server.py"])
    established_client = _FakeProc(2005, "chrome.exe", ["chrome.exe"])

    procs_by_pid = {p.pid: p for p in (dash_proc, shell_proc, self_runner, other_listener, established_client)}
    monkeypatch.setattr(mod.psutil, "process_iter", lambda attrs=None: list(procs_by_pid.values()))
    monkeypatch.setattr(mod.psutil, "Process", lambda pid: procs_by_pid[pid])

    fake_conns = [
        SimpleNamespace(laddr=SimpleNamespace(port=8050), pid=2001, status="LISTEN"),
        SimpleNamespace(laddr=SimpleNamespace(port=8050), pid=2001, status="LISTEN"),
        SimpleNamespace(laddr=SimpleNamespace(port=8050), pid=2004, status="LISTEN"),
        SimpleNamespace(laddr=SimpleNamespace(port=8050), pid=2005, status="ESTABLISHED"),
    ]
    monkeypatch.setattr(mod.psutil, "net_connections", lambda kind="inet": fake_conns)

    targets = mod._collect_target_processes(current_pid=9999, port=8050)
    target_pids = [pid for pid, _, _ in targets]
    assert target_pids == [2001, 2004]


def test_restart_runner_open_log_stream_fallbacks(tmp_path, monkeypatch):
    import builtins
    import importlib.util
    import io
    import subprocess
    from pathlib import Path

    runner_path = Path(__file__).resolve().parents[2] / "scripts" / "restart_runner.py"
    spec = importlib.util.spec_from_file_location("restart_runner_mod_logs", runner_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    real_open = builtins.open
    primary = str(tmp_path / "dash_out.log")

    def _fail_primary(path, *args, **kwargs):
        if str(path) == primary:
            raise PermissionError("locked over SMB")
        return real_open(path, *args, **kwargs)

    log_buf = io.StringIO()
    monkeypatch.setattr(builtins, "open", _fail_primary)
    stream, should_close = mod._open_log_stream(str(tmp_path), "dash_out.log", log=log_buf, retries=1, retry_delay=0)
    assert should_close is True
    assert stream is not subprocess.DEVNULL
    stream.close()
    assert "Log lock fallback: dash_out.log" in log_buf.getvalue()

    def _fail_all(path, *args, **kwargs):
        raise PermissionError("disk locked")

    log_buf2 = io.StringIO()
    monkeypatch.setattr(builtins, "open", _fail_all)
    stream2, should_close2 = mod._open_log_stream(str(tmp_path), "dash_err.log", log=log_buf2, retries=1, retry_delay=0)
    assert should_close2 is False
    assert stream2 is subprocess.DEVNULL
    assert "DEVNULL" in log_buf2.getvalue()


def test_harvester_actions_ignores_remount_none_clicks(monkeypatch):
    from types import SimpleNamespace
    from dash import no_update
    from src.dash_app.components import rag_harvester_view as hv

    monkeypatch.setattr(
        hv,
        "ctx",
        SimpleNamespace(
            triggered=[
                {"prop_id": "btn-login-jpmm.n_clicks", "value": None},
                {"prop_id": "btn-harvest-gs.n_clicks", "value": 0},
            ],
            triggered_id="btn-login-jpmm",
        ),
    )
    res = hv.handle_harvester_actions(None, None, None, 0, None, None, None, 1, "chrome", True)
    assert res == (no_update, no_update, no_update, no_update, no_update)


def test_harvester_refresh_survives_section_render_error(monkeypatch):
    from types import SimpleNamespace
    from src.dash_app.components import rag_harvester_view as hv

    monkeypatch.setattr(
        hv,
        "ctx",
        SimpleNamespace(
            triggered=[{"prop_id": "btn-refresh-harvester-status.n_clicks", "value": 2}],
            triggered_id="btn-refresh-harvester-status",
        ),
    )
    monkeypatch.setattr(hv, "render_portal_health_cards", lambda browser_label="Chrome": "cards-ok")
    monkeypatch.setattr(hv, "render_waterfall_explorer", lambda: (_ for _ in ()).throw(RuntimeError("duckdb lock")))
    monkeypatch.setattr(hv, "render_manifest_blotter", lambda: "manifest-ok")
    monkeypatch.setattr(hv, "render_audit_console", lambda: "audit-ok")

    banner, cards, waterfall, manifest, audit = hv.handle_harvester_actions(
        None, None, None, None, None, None, None, 2, "chrome", True
    )
    assert "refreshed at" in str(banner).lower()
    assert cards == "cards-ok"
    assert "Unable to refresh execution waterfall" in str(waterfall)
    assert manifest == "manifest-ok"
    assert audit == "audit-ok"


def test_ribbon_refresh_contract_and_router_store():
    from pathlib import Path
    from src.dash_app.layout import get_layout
    from src.dash_app.router import display_page

    js = (Path(__file__).resolve().parents[2] / "assets" / "doc_banner_toggle.js").read_text(encoding="utf-8")
    assert "run 4-stage" not in js
    assert "PopStateEvent" not in js
    assert "page-refresh-store" in js
    assert "window.location.reload()" in js
    assert "isVisibleEnabledButton" in js

    root_str = str(get_layout())
    assert "page-refresh-host" in root_str
    assert "page-refresh-store" in root_str

    res1 = display_page("/non-existent-refresh-test")
    res2 = display_page("/non-existent-refresh-test", 1733530000000)
    assert "404" in str(res1)
    assert "404" in str(res2)


def test_render_harvester_fleet_view_constructs_valid_dbc_components():
    from src.dash_app.components.rag_harvester_view import (
        render_harvester_fleet_view,
        update_login_button_labels,
    )

    view = render_harvester_fleet_view()
    assert isinstance(view, Component)
    view_str = str(view)
    assert "btn-refresh-harvester-status" in view_str
    for pid in ("jpmm", "citi", "gs", "bnp", "db", "ms"):
        assert f"btn-login-{pid}" in view_str
        assert f"btn-harvest-{pid}" in view_str
        assert f"btn-import-cookies-{pid}" in view_str
        assert f"btn-teach-{pid}" in view_str
        assert f"btn-recipe-{pid}" in view_str
    assert "harvester-recipe-modal" in view_str
    assert "harvester-fleet-summary-card" in view_str
    labels = update_login_button_labels("msedge")
    assert len(labels) == 6
    assert all("Edge" in str(lbl) for lbl in labels)


def test_fleet_summary_strip_and_banner_show_fetched_counts(monkeypatch):
    from src.dash_app.components import rag_harvester_view as hv

    fake_metrics = {
        "last_sync": {},
        "last_by_portal": {},
        "last_fleet": None,
        "stored_by_portal": {"jpmm": 21, "citi": 5, "gs": 9, "bnp": 1, "db": 0, "ms": 4},
        "total_stored": 40,
    }
    fake_fleet_result = {
        "trace_id": "fleet-trace-123",
        "status": "PARTIAL",
        "total_discovered": 100,
        "total_downloaded": 7,
        "total_ingested": 6,
        "portals": {
            "jpmm": {"status": "SUCCESS", "discovered_count": 25, "downloaded_count": 3, "ingested_count": 3},
            "citi": {"status": "SUCCESS", "discovered_count": 25, "downloaded_count": 1, "ingested_count": 1},
            "gs": {"status": "SUCCESS", "discovered_count": 25, "downloaded_count": 2, "ingested_count": 1},
            "bnp": {"status": "SUCCESS", "discovered_count": 25, "downloaded_count": 1, "ingested_count": 1},
            "db": {"status": "ABSTAIN", "discovered_count": 0, "downloaded_count": 0, "ingested_count": 0},
        },
    }

    strip = hv.render_fleet_summary_strip(fake_metrics, last_fleet_result=fake_fleet_result)
    strip_str = str(strip)
    assert "7 reports fetched" in strip_str
    assert "100 discovered" in strip_str
    assert "6 ingested" in strip_str
    assert "JPMM: 3 fetched" in strip_str
    assert "DB: skipped (auth)" in strip_str
    assert "40 PDFs" in strip_str

    class _FakeMgr:
        def run_all(self, auto_ingest=True, browser_choice="chrome"):
            return fake_fleet_result

    monkeypatch.setattr(hv, "HarvestManager", _FakeMgr)
    monkeypatch.setattr(hv, "_get_harvest_metrics", lambda: fake_metrics)
    monkeypatch.setattr(hv, "render_waterfall_explorer", lambda: "wf")
    monkeypatch.setattr(hv, "render_manifest_blotter", lambda: "mf")
    monkeypatch.setattr(hv, "render_audit_console", lambda: "au")
    monkeypatch.setattr(
        hv,
        "ctx",
        type("Ctx", (), {"triggered": [{"prop_id": "btn-run-harvester-fleet.n_clicks", "value": 1}], "triggered_id": "btn-run-harvester-fleet"})(),
    )

    banner, cards, wf, mf, au = hv.handle_harvester_actions(1, "chrome", True)
    banner_str = str(banner)
    cards_str = str(cards)
    assert "Fetched 7 reports" in banner_str
    assert "discovered 100, ingested 6 into RAG" in banner_str
    assert "JPMM: 3" in banner_str
    assert "DB: skipped" in banner_str
    assert "7 reports fetched" in cards_str
    assert "Last run: 3 fetched (25 found) | Stored: 21 PDFs" in cards_str






