# -*- coding: utf-8 -*-
"""
restart_runner.py — Detached Dashboard Process Restarter (Pure Python / Zero-PowerShell)
"""
from __future__ import annotations

import argparse
import os
import socket
import subprocess
import sys
import time
import traceback
from typing import IO, Any, Iterable, List, Optional, Set, Tuple

import psutil

DEFAULT_PORT = 8050
DEFAULT_PY_CANDIDATE = r"C:\Users\carso\anaconda3\envs\antig\python.exe"
_WIN_CREATE_NO_WINDOW = 0x08000000
_WIN_CREATE_NEW_PROCESS_GROUP = 0x00000200
_WIN_CREATE_BREAKAWAY_FROM_JOB = 0x01000000
SHELL_EXECUTABLES = frozenset(
    {
        "powershell.exe",
        "powershell",
        "pwsh.exe",
        "pwsh",
        "cmd.exe",
        "cmd",
        "bash.exe",
        "bash",
        "sh",
        "windowsterminal.exe",
        "conhost.exe",
        "explorer.exe",
    }
)


def _is_python_executable(proc_name: str) -> bool:
    name = (proc_name or "").strip().lower()
    return name.startswith("python") or name.startswith("pypy")


def _is_shell_executable(proc_name: str) -> bool:
    return (proc_name or "").strip().lower() in SHELL_EXECUTABLES


def _is_restart_runner_cmdline(cmdline: str) -> bool:
    return "restart_runner.py" in (cmdline or "").lower()


def _collect_target_processes(
    current_pid: int,
    port: int = DEFAULT_PORT,
    log: Optional[IO[str]] = None,
    caller_pid: Optional[int] = None,
) -> List[Tuple[int, str, psutil.Process]]:
    """Return deduplicated list of (pid, reason, Process) to terminate.

    Note: ``pikachu_dash.py`` spawns this script directly, so ``parents()`` is
    intentionally NOT excluded — otherwise the running Dash process itself
    would survive. Instead, interactive shells and ``restart_runner.py`` itself
    are excluded.
    """
    seen_pids: Set[int] = {0, 4, current_pid}
    targets: List[Tuple[int, str, psutil.Process]] = []

    if caller_pid and int(caller_pid) not in seen_pids:
        try:
            cp = psutil.Process(int(caller_pid))
            cname = cp.name()
            ccmd = " ".join(cp.cmdline() or [])
            if not _is_restart_runner_cmdline(ccmd) and not _is_shell_executable(cname):
                seen_pids.add(int(caller_pid))
                targets.append((int(caller_pid), "caller dash process", cp))
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            pass
        except Exception:
            pass

    try:
        for proc in psutil.process_iter(["pid", "name", "cmdline"]):
            try:
                info = proc.info
                pid = int(info.get("pid") or proc.pid)
                if pid in seen_pids:
                    continue
                name = info.get("name") or ""
                cmdline_list = info.get("cmdline") or []
                cmdline = " ".join(str(part) for part in cmdline_list)
                if _is_restart_runner_cmdline(cmdline) or _is_shell_executable(name):
                    continue
                if "pikachu_dash" in cmdline.lower() and _is_python_executable(name):
                    seen_pids.add(pid)
                    targets.append((pid, "pikachu_dash", proc))
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                continue
            except Exception:
                continue
    except Exception as exc:
        if log is not None:
            log.write(f"process_iter note: {exc}\n")

    try:
        listen_status = getattr(psutil, "CONN_LISTEN", "LISTEN")
        for conn in psutil.net_connections(kind="inet"):
            laddr = getattr(conn, "laddr", None)
            pid = getattr(conn, "pid", None)
            status = getattr(conn, "status", None)
            if not laddr or laddr.port != port or not pid:
                continue
            if status not in (listen_status, "LISTEN"):
                continue
            pid_int = int(pid)
            if pid_int in seen_pids:
                continue
            try:
                proc = psutil.Process(pid_int)
                pname = proc.name()
                cmdline = " ".join(proc.cmdline() or [])
                if _is_restart_runner_cmdline(cmdline) or _is_shell_executable(pname):
                    continue
                seen_pids.add(pid_int)
                targets.append((pid_int, f"port {port} listener", proc))
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                continue
            except Exception:
                continue
    except Exception as exc:
        if log is not None:
            log.write(f"net_connections note: {exc}\n")

    return targets


def _terminate_targets(
    targets: Iterable[Tuple[int, str, psutil.Process]],
    log: Optional[IO[str]] = None,
    grace_timeout: float = 3.0,
    kill_timeout: float = 4.0,
) -> int:
    """Gracefully terminate targets, force-kill any survivors, and wait for exit."""
    procs: List[psutil.Process] = []
    for pid, reason, proc in targets:
        try:
            proc.terminate()
            procs.append(proc)
            if log is not None:
                log.write(f"Terminating {reason} PID: {pid}\n")
        except psutil.NoSuchProcess:
            continue
        except Exception as exc:
            if log is not None:
                log.write(f"Failed to terminate {reason} PID {pid}: {exc}\n")

    if not procs:
        return 0

    _, alive = psutil.wait_procs(procs, timeout=grace_timeout)
    for proc in alive:
        try:
            proc.kill()
            if log is not None:
                log.write(f"Force-killed lingering PID: {proc.pid}\n")
        except psutil.NoSuchProcess:
            continue
        except Exception as exc:
            if log is not None:
                log.write(f"Failed to kill PID {proc.pid}: {exc}\n")

    if alive:
        _, still_alive = psutil.wait_procs(alive, timeout=kill_timeout)
        if still_alive and log is not None:
            remaining = [p.pid for p in still_alive]
            log.write(f"WARNING: Processes still alive after kill timeout: {remaining}\n")

    return len(procs)


def _is_port_listening(port: int = DEFAULT_PORT, host: str = "127.0.0.1") -> bool:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.settimeout(0.35)
        return sock.connect_ex((host, port)) == 0
    except OSError:
        return False
    finally:
        try:
            sock.close()
        except OSError:
            pass


def _wait_for_port_release(port: int = DEFAULT_PORT, timeout: float = 10.0) -> bool:
    """Wait until no TCP listener answers on *port*. Returns True if released."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not _is_port_listening(port=port):
            return True
        time.sleep(0.35)
    return not _is_port_listening(port=port)


def _open_log_stream(
    project_root: str,
    filename: str,
    log: Optional[IO[str]] = None,
    retries: int = 3,
    retry_delay: float = 0.5,
) -> Tuple[Any, bool]:
    """Open *filename* for write with lock-resilient fallback to timestamped file or DEVNULL.

    Returns ``(stream_or_devnull, should_close_after_popen)``.
    """
    primary_path = os.path.join(project_root, filename)
    last_exc: Optional[Exception] = None
    for attempt in range(max(1, retries)):
        try:
            return open(primary_path, "w", encoding="utf-8"), True
        except OSError as exc:
            last_exc = exc
            if attempt + 1 < retries:
                time.sleep(retry_delay)

    stem, ext = os.path.splitext(filename)
    fallback_name = f"{stem}_{time.strftime('%Y%m%d_%H%M%S')}{ext}"
    fallback_path = os.path.join(project_root, fallback_name)
    try:
        fh = open(fallback_path, "w", encoding="utf-8")
        if log is not None:
            log.write(f"Log lock fallback: {filename} ({last_exc}) -> {fallback_name}\n")
        return fh, True
    except OSError as exc2:
        if log is not None:
            log.write(
                f"Log lock fallback to DEVNULL for {filename}: primary={last_exc}; fallback={exc2}\n"
            )
        return subprocess.DEVNULL, False


def _select_python_executable(preferred: Optional[str] = None) -> str:
    for candidate in (preferred, DEFAULT_PY_CANDIDATE, sys.executable):
        if candidate and os.path.exists(candidate):
            return candidate
    return sys.executable


def _tail_file(path: str, max_lines: int = 25) -> str:
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            lines = fh.readlines()
        return "".join(lines[-max_lines:]).strip()
    except OSError:
        return ""


def _spawn_detached_dash(
    cmd: List[str],
    cwd: str,
    env: dict[str, str],
    out_stream: Any,
    err_stream: Any,
    log: Optional[IO[str]] = None,
) -> subprocess.Popen[Any]:
    """Spawn *pikachu_dash.py* detached from any Job Object or console."""
    if os.name != "nt":
        return subprocess.Popen(
            cmd,
            cwd=cwd,
            env=env,
            start_new_session=True,
            close_fds=True,
            stdin=subprocess.DEVNULL,
            stdout=out_stream,
            stderr=err_stream,
        )

    breakaway_flags = (
        _WIN_CREATE_NO_WINDOW | _WIN_CREATE_NEW_PROCESS_GROUP | _WIN_CREATE_BREAKAWAY_FROM_JOB
    )
    try:
        return subprocess.Popen(
            cmd,
            cwd=cwd,
            env=env,
            creationflags=breakaway_flags,
            close_fds=True,
            stdin=subprocess.DEVNULL,
            stdout=out_stream,
            stderr=err_stream,
        )
    except OSError as exc:
        if log is not None:
            log.write(
                f"Job breakaway unavailable when spawning Dash ({exc}); using process group flags.\n"
            )
            log.flush()
        fallback_flags = _WIN_CREATE_NO_WINDOW | _WIN_CREATE_NEW_PROCESS_GROUP
        return subprocess.Popen(
            cmd,
            cwd=cwd,
            env=env,
            creationflags=fallback_flags,
            close_fds=True,
            stdin=subprocess.DEVNULL,
            stdout=out_stream,
            stderr=err_stream,
        )


def run_restart(
    project_root: Optional[str] = None,
    port: int = DEFAULT_PORT,
    preferred_python: Optional[str] = None,
    initial_delay: float = 1.0,
    caller_pid: Optional[int] = None,
    verify_wait: float = 1.5,
) -> int:
    """Terminate existing Dash instances and spawn a fresh detached instance."""
    if initial_delay > 0:
        time.sleep(initial_delay)

    root = os.path.abspath(
        project_root or os.path.join(os.path.dirname(__file__), "..")
    )
    if str(root).startswith("\\\\") and os.path.exists(r"U:\PythonN\pikachu_dash.py"):
        root = r"U:\PythonN"
    log_path = os.path.join(root, "restart.log")
    pid_file = os.path.join(root, ".pika.pid")

    with open(log_path, "a", encoding="utf-8") as log:
        current_pid = os.getpid()
        log.write(
            f"\n[RESTART INITIATED] {time.ctime()} (runner_pid={current_pid}, caller_pid={caller_pid})\n"
        )
        log.flush()

        try:
            targets = _collect_target_processes(
                current_pid=current_pid,
                port=port,
                log=log,
                caller_pid=caller_pid,
            )
            terminated_count = _terminate_targets(targets, log=log)
            log.write(f"Total terminated processes: {terminated_count}\n")
            log.flush()

            if os.path.exists(pid_file):
                try:
                    os.remove(pid_file)
                except OSError as exc:
                    log.write(f"Could not remove stale .pika.pid: {exc}\n")

            released = _wait_for_port_release(port=port, timeout=10.0)
            if not released:
                log.write(
                    f"WARNING: Port {port} still responded after 10s wait; proceeding with spawn.\n"
                )
            else:
                log.write(f"Port {port} released cleanly.\n")
                # Brief settle for Windows/SMB file handles to release cleanly
                time.sleep(0.5)
            log.flush()

            py_exe = _select_python_executable(preferred=preferred_python)
            entry_script = os.path.join(root, "pikachu_dash.py")
            cmd = [py_exe, "-u", entry_script]
            child_env = os.environ.copy()
            child_env["PYTHONPATH"] = root

            log.write(f"Opening log streams and spawning Dash: {cmd}\n")
            log.flush()
            out_stream, close_out = _open_log_stream(root, "dash_out.log", log=log)
            err_stream, close_err = _open_log_stream(root, "dash_err.log", log=log)
            try:
                proc = _spawn_detached_dash(
                    cmd=cmd,
                    cwd=root,
                    env=child_env,
                    out_stream=out_stream,
                    err_stream=err_stream,
                    log=log,
                )
            except Exception:
                log.write(f"[RESTART FAILED] Spawn error for {cmd}:\n{traceback.format_exc()}\n")
                log.flush()
                return 1
            finally:
                if close_out:
                    try:
                        out_stream.close()
                    except OSError:
                        pass
                if close_err:
                    try:
                        err_stream.close()
                    except OSError:
                        pass

            if verify_wait > 0:
                time.sleep(verify_wait)
            exit_code = proc.poll()
            if exit_code is not None:
                err_tail = _tail_file(os.path.join(root, "dash_err.log"), max_lines=25)
                log.write(
                    f"[RESTART FAILED] New Dash process (PID: {proc.pid}) exited immediately "
                    f"with exit code {exit_code}.\n"
                )
                if err_tail:
                    log.write(f"--- dash_err.log tail ---\n{err_tail}\n--- end tail ---\n")
                log.flush()
                return 1

            try:
                with open(pid_file, "w", encoding="utf-8") as pf:
                    pf.write(str(proc.pid))
            except OSError as exc:
                log.write(f"WARNING: Could not write .pika.pid: {exc}\n")

            log.write(f"[RESTART SUCCESS] Spawned new Dash process (PID: {proc.pid}) via {py_exe}\n")
            log.flush()
            return 0
        except Exception:
            log.write(f"[RESTART FAILED] Unhandled exception:\n{traceback.format_exc()}\n")
            log.flush()
            return 1


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Detached Pikachu Dash restarter.")
    parser.add_argument("--python", dest="preferred_python", default=None)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--delay", type=float, default=1.0)
    parser.add_argument("--root", dest="project_root", default=None)
    parser.add_argument("--caller-pid", dest="caller_pid", type=int, default=None)
    args = parser.parse_args(argv)
    return run_restart(
        project_root=args.project_root,
        port=args.port,
        preferred_python=args.preferred_python,
        initial_delay=args.delay,
        caller_pid=args.caller_pid,
    )


if __name__ == "__main__":
    raise SystemExit(main())
