# -*- coding: utf-8 -*-
"""Unit tests for the detached UI Restart modal + restart_runner flow."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from plotly.utils import PlotlyJSONEncoder

from scripts import restart_runner
from src.dash_app.components import restart_modal


def test_restart_modal_components_strict_json():
    btn = restart_modal.render_restart_button()
    modal = restart_modal.render_restart_modal()
    btn_json = json.dumps(btn, cls=PlotlyJSONEncoder, allow_nan=False)
    modal_json = json.dumps(modal, cls=PlotlyJSONEncoder, allow_nan=False)
    assert "btn-open-restart-modal" in btn_json
    assert "btn-confirm-restart" in modal_json
    assert "restart-modal" in modal_json


def test_spawn_detached_runner_uses_breakaway_and_file_stderr(monkeypatch, tmp_path):
    monkeypatch.setattr(restart_modal.os, "name", "nt")
    captured = {}

    class _FakeProc:
        pid = 54321

    def _fake_popen(cmd, **kwargs):
        captured["cmd"] = cmd
        captured["kwargs"] = kwargs
        return _FakeProc()

    monkeypatch.setattr(restart_modal.subprocess, "Popen", _fake_popen)
    res = restart_modal._spawn_detached_runner(
        [sys.executable, "scripts/restart_runner.py"],
        cwd=str(tmp_path),
        log_dir=str(tmp_path),
    )

    assert res == {"method": "breakaway", "pid": 54321}
    expected_flags = (
        restart_modal._WIN_CREATE_NO_WINDOW
        | restart_modal._WIN_CREATE_NEW_PROCESS_GROUP
        | restart_modal._WIN_CREATE_BREAKAWAY_FROM_JOB
    )
    assert captured["kwargs"]["creationflags"] == expected_flags
    assert captured["kwargs"]["stdin"] == subprocess.DEVNULL
    assert captured["kwargs"]["stdout"] == subprocess.DEVNULL
    # Never swallow runner stderr to DEVNULL
    assert captured["kwargs"]["stderr"] != subprocess.DEVNULL
    assert (tmp_path / "restart_runner_err.log").exists()
    # Parent handle must be closed after Popen
    assert captured["kwargs"]["stderr"].closed


def test_spawn_detached_runner_falls_back_to_wmi_on_access_denied(monkeypatch, tmp_path):
    monkeypatch.setattr(restart_modal.os, "name", "nt")
    popen_calls = []

    def _deny_breakaway(cmd, **kwargs):
        popen_calls.append(kwargs.get("creationflags"))
        raise PermissionError(5, "Access is denied")

    wmi_calls = []

    def _fake_wmi(cmd, cwd):
        wmi_calls.append((cmd, cwd))
        return {"method": "wmi", "pid": 67890}

    monkeypatch.setattr(restart_modal.subprocess, "Popen", _deny_breakaway)
    monkeypatch.setattr(restart_modal, "_spawn_via_wmi", _fake_wmi)

    res = restart_modal._spawn_detached_runner(
        [sys.executable, "scripts/restart_runner.py"],
        cwd=str(tmp_path),
        log_dir=str(tmp_path),
    )
    assert res == {"method": "wmi", "pid": 67890}
    assert len(popen_calls) == 1
    assert popen_calls[0] & restart_modal._WIN_CREATE_BREAKAWAY_FROM_JOB
    assert len(wmi_calls) == 1


def test_spawn_detached_runner_falls_back_to_process_group_if_wmi_fails(monkeypatch, tmp_path):
    monkeypatch.setattr(restart_modal.os, "name", "nt")
    seen_flags = []

    class _FakeProc:
        pid = 22222

    def _fake_popen(cmd, **kwargs):
        flags = kwargs.get("creationflags", 0)
        seen_flags.append(flags)
        if flags & restart_modal._WIN_CREATE_BREAKAWAY_FROM_JOB:
            raise PermissionError(5, "Access is denied")
        return _FakeProc()

    monkeypatch.setattr(restart_modal.subprocess, "Popen", _fake_popen)
    monkeypatch.setattr(
        restart_modal,
        "_spawn_via_wmi",
        lambda cmd, cwd: (_ for _ in ()).throw(OSError("WMI offline")),
    )

    res = restart_modal._spawn_detached_runner(
        [sys.executable, "scripts/restart_runner.py"],
        cwd=str(tmp_path),
        log_dir=str(tmp_path),
    )
    assert res == {"method": "process_group_fallback", "pid": 22222}
    assert len(seen_flags) == 2
    assert seen_flags[0] & restart_modal._WIN_CREATE_BREAKAWAY_FROM_JOB
    assert not (seen_flags[1] & restart_modal._WIN_CREATE_BREAKAWAY_FROM_JOB)


def test_spawn_via_wmi_passes_cmd_and_cwd_via_env(monkeypatch, tmp_path):
    captured = {}

    def _fake_run(args, **kwargs):
        captured["args"] = args
        captured["env"] = kwargs.get("env", {})
        return SimpleNamespace(returncode=0, stdout="44444\n", stderr="")

    monkeypatch.setattr(restart_modal.subprocess, "run", _fake_run)
    res = restart_modal._spawn_via_wmi(
        [r"C:\Python\python.exe", r"C:\PythonN\scripts\restart_runner.py", "--caller-pid", "99"],
        cwd=str(tmp_path),
    )
    assert res == {"method": "wmi", "pid": 44444}
    assert captured["args"][0] == "powershell.exe"
    assert "Win32_Process" in captured["args"][-1]
    assert captured["env"]["PIKA_WMI_CWD"] == str(tmp_path)
    assert "--caller-pid 99" in captured["env"]["PIKA_WMI_CMD"]


def test_restart_runner_happy_path_logs_milestones_and_writes_pid(monkeypatch, tmp_path):
    (tmp_path / "pikachu_dash.py").write_text("# dummy\n", encoding="utf-8")

    class _AliveProc:
        pid = 91919

        def poll(self):
            return None

    monkeypatch.setattr(restart_runner, "_collect_target_processes", lambda **kw: [])
    monkeypatch.setattr(restart_runner, "_terminate_targets", lambda targets, log=None: 1)
    monkeypatch.setattr(restart_runner, "_wait_for_port_release", lambda port, timeout=10.0: True)
    monkeypatch.setattr(restart_runner.time, "sleep", lambda _s: None)
    monkeypatch.setattr(restart_runner, "_spawn_detached_dash", lambda **kw: _AliveProc())

    rc = restart_runner.run_restart(
        project_root=str(tmp_path),
        port=8050,
        preferred_python=sys.executable,
        initial_delay=0.0,
        caller_pid=12345,
        verify_wait=0.0,
    )
    assert rc == 0
    assert (tmp_path / ".pika.pid").read_text(encoding="utf-8").strip() == "91919"
    log_text = (tmp_path / "restart.log").read_text(encoding="utf-8")
    assert "[RESTART INITIATED]" in log_text
    assert "caller_pid=12345" in log_text
    assert "Total terminated processes: 1" in log_text
    assert "Port 8050 released cleanly." in log_text
    assert "[RESTART SUCCESS] Spawned new Dash process (PID: 91919)" in log_text


def test_restart_runner_detects_early_child_exit_and_logs_err_tail(monkeypatch, tmp_path):
    (tmp_path / "pikachu_dash.py").write_text("# dummy\n", encoding="utf-8")

    class _CrashedProc:
        pid = 81818

        def poll(self):
            return 2

    def _fake_spawn(**kw):
        (tmp_path / "dash_err.log").write_text("Traceback: boom\nImportError: bad mod\n", encoding="utf-8")
        return _CrashedProc()

    monkeypatch.setattr(restart_runner, "_collect_target_processes", lambda **kw: [])
    monkeypatch.setattr(restart_runner, "_terminate_targets", lambda targets, log=None: 0)
    monkeypatch.setattr(restart_runner, "_wait_for_port_release", lambda port, timeout=10.0: True)
    monkeypatch.setattr(restart_runner.time, "sleep", lambda _s: None)
    monkeypatch.setattr(restart_runner, "_spawn_detached_dash", _fake_spawn)

    rc = restart_runner.run_restart(
        project_root=str(tmp_path),
        port=8050,
        preferred_python=sys.executable,
        initial_delay=0.0,
        caller_pid=12345,
        verify_wait=0.0,
    )
    assert rc == 1
    assert not (tmp_path / ".pika.pid").exists()
    log_text = (tmp_path / "restart.log").read_text(encoding="utf-8")
    assert "[RESTART FAILED] New Dash process (PID: 81818) exited immediately with exit code 2." in log_text
    assert "ImportError: bad mod" in log_text


def test_restart_runner_catches_unhandled_exception_and_logs_traceback(monkeypatch, tmp_path):
    monkeypatch.setattr(
        restart_runner,
        "_collect_target_processes",
        lambda **kw: (_ for _ in ()).throw(RuntimeError("psutil exploded")),
    )

    rc = restart_runner.run_restart(
        project_root=str(tmp_path),
        port=8050,
        preferred_python=sys.executable,
        initial_delay=0.0,
        caller_pid=12345,
        verify_wait=0.0,
    )
    assert rc == 1
    log_text = (tmp_path / "restart.log").read_text(encoding="utf-8")
    assert "[RESTART FAILED] Unhandled exception:" in log_text
    assert "RuntimeError: psutil exploded" in log_text


def test_spawn_detached_dash_breakaway_and_fallback(monkeypatch, tmp_path):
    monkeypatch.setattr(restart_runner.os, "name", "nt")
    seen_flags = []
    seen_stdin = []

    class _FakeProc:
        pid = 77777

    def _fake_popen(cmd, **kwargs):
        flags = kwargs.get("creationflags", 0)
        seen_flags.append(flags)
        seen_stdin.append(kwargs.get("stdin"))
        if flags & restart_runner._WIN_CREATE_BREAKAWAY_FROM_JOB:
            raise PermissionError(5, "Access is denied")
        return _FakeProc()

    monkeypatch.setattr(restart_runner.subprocess, "Popen", _fake_popen)
    proc = restart_runner._spawn_detached_dash(
        cmd=[sys.executable, "-u", "pikachu_dash.py"],
        cwd=str(tmp_path),
        env={},
        out_stream=subprocess.DEVNULL,
        err_stream=subprocess.DEVNULL,
    )
    assert proc.pid == 77777
    assert len(seen_flags) == 2
    assert seen_flags[0] & restart_runner._WIN_CREATE_BREAKAWAY_FROM_JOB
    assert not (seen_flags[1] & restart_runner._WIN_CREATE_BREAKAWAY_FROM_JOB)
    assert all(s == subprocess.DEVNULL for s in seen_stdin)
