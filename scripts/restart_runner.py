# -*- coding: utf-8 -*-
"""
restart_runner.py — Detached Dashboard Process Restarter (Pure Python / Zero-PowerShell)
"""
import os
import sys
import time
import subprocess
import psutil

time.sleep(1.0)

project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
log_path = os.path.join(project_root, "restart.log")

with open(log_path, "a", encoding="utf-8") as log:
    log.write(f"\n[RESTART INITIATED] {time.ctime()}\n")
    log.flush()

    # Step 1: Cleanly terminate any processes occupying port 8050 or running pikachu_dash
    killed_count = 0
    current_pid = os.getpid()

    try:
        for proc in psutil.process_iter():
            try:
                pid = proc.pid
                if pid == current_pid:
                    continue

                cmdline = " ".join(proc.cmdline() or [])
                if "pikachu_dash" in cmdline:
                    proc.kill()
                    killed_count += 1
                    log.write(f"Killed pikachu_dash PID: {pid}\n")
            except Exception:
                pass
    except Exception as exc:
        log.write(f"process_iter note: {exc}\n")

    # Target any process holding port 8050
    try:
        for conn in psutil.net_connections(kind='inet'):
            if conn.laddr and conn.laddr.port == 8050 and conn.pid:
                if conn.pid != current_pid:
                    try:
                        p = psutil.Process(conn.pid)
                        p.kill()
                        killed_count += 1
                        log.write(f"Killed port 8050 listener PID: {conn.pid}\n")
                    except Exception:
                        pass
    except Exception as exc:
        log.write(f"net_connections note: {exc}\n")

    log.write(f"Total terminated processes: {killed_count}\n")
    log.flush()

    # Clean pid file
    pid_file = os.path.join(project_root, ".pika.pid")
    if os.path.exists(pid_file):
        try:
            os.remove(pid_file)
        except Exception:
            pass

    time.sleep(1.5)

    # Step 2: Select python interpreter and launch pikachu_dash.py
    py_candidate = r"C:\Users\carso\anaconda3\envs\antig\python.exe"
    py_exe = py_candidate if os.path.exists(py_candidate) else sys.executable

    out_file = open(os.path.join(project_root, "dash_out.log"), "w", encoding="utf-8")
    err_file = open(os.path.join(project_root, "dash_err.log"), "w", encoding="utf-8")

    cmd = [py_exe, "-u", "pikachu_dash.py"]
    spawn_flags = 0x08000000 | 0x00000200 if os.name == "nt" else 0

    proc = subprocess.Popen(
        cmd,
        cwd=project_root,
        creationflags=spawn_flags,
        close_fds=True,
        stdout=out_file,
        stderr=err_file,
    )

    with open(pid_file, "w", encoding="utf-8") as pf:
        pf.write(str(proc.pid))

    log.write(f"[RESTART SUCCESS] Spawned new Dash process (PID: {proc.pid})\n")
    log.flush()
