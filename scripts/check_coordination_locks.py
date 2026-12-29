# -*- coding: utf-8 -*-
"""Read-only coordination lock checker for multi-chat work in C:\\PythonN."""

from __future__ import annotations

import argparse
import fnmatch
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Tuple

REPO_ROOT = Path(r"C:\PythonN")
MIRROR_ROOT = Path(r"U:\PythonN")
LOCK_FILE = REPO_ROOT / ".coordination" / "ownership_lock.json"
BRANCH_STREAM_MAP: Dict[str, str] = {
    "feat/rates-pages-upgrade": "rates-pages",
    "feat/rates-quant-engines": "rates-quant",
    "feat/copilot-orchestration": "copilot",
    "feat/backtest-phase4-reconcile": "coordinator",
    "master": "coordinator",
}
RECONCILE_EXTRA_GLOBS: Tuple[str, ...] = (
    "src/backtest/**",
    "src/dash_app/components/backtest_robustness_panel.py",
    "pikachu_dash.py",
    "scripts/**",
    "tests/backtest/**",
    "tests/dash_app/test_single_instance_port_lock.py",
)


def load_locks(lock_path: Path = LOCK_FILE) -> dict:
    """Load and validate the ownership lock JSON registry."""
    if not lock_path.exists():
        raise FileNotFoundError(f"Lock file missing: {lock_path}")
    data = json.loads(lock_path.read_text(encoding="utf-8"))
    for key in ("streams", "frozen_shared_files", "canonical_repo"):
        if key not in data:
            raise ValueError(f"Lock file missing required key: {key}")
    return data


def normalize_path(raw: str) -> str:
    """Normalize an absolute or relative path to repo-relative POSIX form."""
    text = raw.strip().strip('"').replace("\\", "/")
    for prefix in ("c:/pythonn/", "u:/pythonn/", "C:/PythonN/", "U:/PythonN/"):
        if text.lower().startswith(prefix.lower()):
            text = text[len(prefix):]
            break
    while text.startswith("./"):
        text = text[2:]
    return text.lstrip("/")


def matches_pattern(path_str: str, pattern: str) -> bool:
    """Check whether a normalized path matches a literal path or glob pattern."""
    norm_p = normalize_path(path_str).rstrip("/")
    norm_pat = normalize_path(pattern)
    if norm_pat.endswith("/**"):
        base = norm_pat[:-3].rstrip("/")
        if norm_p == base or norm_p.startswith(base + "/"):
            return True
    if norm_pat.endswith("/"):
        base = norm_pat.rstrip("/")
        if norm_p == base or norm_p.startswith(base + "/"):
            return True
    return fnmatch.fnmatch(norm_p, norm_pat) or norm_p == norm_pat.rstrip("/")


def find_owning_streams(path_str: str, locks: dict) -> List[str]:
    """Return all stream names claiming a given file path."""
    owners: List[str] = []
    for name, info in locks["streams"].items():
        patterns = (
            list(info.get("current_dirty_files", []))
            + list(info.get("exclusive_globs", []))
        )
        if any(matches_pattern(path_str, pat) for pat in patterns):
            owners.append(name)
    return owners


def check_file_for_stream(path_str: str, stream: str, locks: dict) -> Tuple[str, str]:
    """Return (verdict, reason) where verdict is OK, WARN, or BLOCKED."""
    raw_lower = path_str.strip().strip('"').replace("\\", "/").lower()
    if raw_lower.startswith("u:/pythonn"):
        return "BLOCKED", "U:\\PythonN is archived read-only; edit C:\\PythonN instead"
    norm = normalize_path(path_str)
    streams = locks["streams"]
    if stream not in streams:
        return "BLOCKED", f"unknown stream '{stream}'"
    frozen = locks.get("frozen_shared_files", {})
    if norm in frozen:
        entry = frozen[norm]
        st = entry.get("status", "")
        if st == "WAVE_2_ACTIVE" and entry.get("wave2_owner"):
            if entry.get("wave2_owner") == stream:
                return "OK", f"wave2_owner ({entry.get('rule', '')})"
            return "BLOCKED", f"wave2 locked by {entry.get('wave2_owner')} ({entry.get('rule', '')})"
        if entry.get("wave1_owner") == stream and st != "FROZEN":
            return "OK", f"wave1_owner ({entry.get('rule', '')})"
        if stream in entry.get("joint_owners", []):
            return "WARN", f"joint-owned ({entry.get('rule', '')})"
        return "BLOCKED", f"frozen/owned ({entry.get('rule', '')})"
    info = streams[stream]
    if any(matches_pattern(norm, pat) for pat in info.get("do_not_touch", [])):
        return "BLOCKED", f"listed in {stream}.do_not_touch"
    if info.get("status") == "HOLD_UNTIL_WAVE_1_MERGE":
        return "WARN", f"stream '{stream}' is HOLD_UNTIL_WAVE_1_MERGE"
    my_pats = list(info.get("current_dirty_files", [])) + list(info.get("exclusive_globs", []))
    if any(matches_pattern(norm, pat) for pat in my_pats):
        return "OK", f"owned by {stream}"
    others = [s for s in find_owning_streams(norm, locks) if s != stream]
    if others:
        return "BLOCKED", f"owned by {', '.join(others)}"
    return "WARN", "unassigned path; confirm with coordinator before editing"


def git_cmd(repo: Path, args: List[str], strip: bool = True) -> str:
    """Run a read-only git command and return stdout."""
    res = subprocess.run(
        ["git", *args], cwd=str(repo), capture_output=True, text=True, check=False
    )
    if res.returncode != 0:
        return f"ERROR: {res.stderr.strip()}"
    return res.stdout.strip() if strip else res.stdout.rstrip("\r\n")


def check_port_8050() -> str:
    """Check whether port 8050 is currently listening."""
    cmd = (
        "(Get-NetTCPConnection -LocalPort 8050 -State Listen "
        "-ErrorAction SilentlyContinue | Select-Object -ExpandProperty OwningProcess "
        "-Unique) -join ','"
    )
    res = subprocess.run(
        ["powershell", "-NoProfile", "-Command", cmd],
        capture_output=True,
        text=True,
        check=False,
    )
    out = res.stdout.strip()
    return f"LISTENING (PID {out})" if out else "NOT LISTENING"


def parse_dirty_files(repo: Path) -> List[Tuple[str, str]]:
    """Return list of (status_code, path) from git status --porcelain."""
    out = git_cmd(repo, ["status", "--porcelain"], strip=False)
    if not out or out.startswith("ERROR:"):
        return []
    items: List[Tuple[str, str]] = []
    for line in out.splitlines():
        if len(line) < 4:
            continue
        code = line[:2].strip() or "??"
        path_part = line[3:].strip()
        if " -> " in path_part:
            path_part = path_part.split(" -> ", 1)[1].strip()
        items.append((code, path_part))
    return items


def run_audit_all(locks: dict) -> int:
    """Audit all dirty files in C:\\PythonN plus repo divergence and port 8050."""
    c_branch = git_cmd(REPO_ROOT, ["rev-parse", "--abbrev-ref", "HEAD"])
    c_head = git_cmd(REPO_ROOT, ["log", "-n", "1", "--format=%h %s"])
    u_branch = git_cmd(MIRROR_ROOT, ["rev-parse", "--abbrev-ref", "HEAD"])
    u_head = git_cmd(MIRROR_ROOT, ["log", "-n", "1", "--format=%h %s"])
    print(f"C:\\PythonN : {c_branch} | {c_head}")
    print(f"U:\\PythonN : {u_branch} | {u_head}")
    print(f"Port 8050  : {check_port_8050()}")
    dirty = parse_dirty_files(REPO_ROOT)
    print(f"\nDirty entries in C:\\PythonN ({len(dirty)}):")
    unowned: List[str] = []
    contested: Dict[str, List[str]] = {}
    for code, rel in dirty:
        owners = find_owning_streams(rel, locks)
        label = ", ".join(owners) if owners else "UNOWNED"
        print(f"  [{code:2s}] {rel} -> {label}")
        if not owners:
            unowned.append(rel)
        elif len(owners) > 1:
            contested[rel] = owners
    if contested:
        print(f"\nCONTESTED ({len(contested)}):")
        for rel, owners in contested.items():
            print(f"  ! {rel}: {owners}")
    if unowned:
        print(f"\nUNOWNED ({len(unowned)}):")
        for rel in unowned:
            print(f"  ? {rel}")
        return 1
    if contested:
        print("\nAUDIT RESULT: CONTESTED OVERLAPS DETECTED")
        return 1
    print("\nAUDIT RESULT: OK (every dirty file mapped to a single owner)")
    return 0


def run_stream_check(locks: dict, stream: str, files: List[str]) -> int:
    """Check a list of files for the given stream."""
    if not files:
        print("No files supplied.")
        return 1
    blocked = False
    for raw in files:
        verdict, reason = check_file_for_stream(raw, stream, locks)
        print(f"[{verdict:7s}] {normalize_path(raw)} :: {reason}")
        if verdict == "BLOCKED":
            blocked = True
    return 2 if blocked else 0


def run_check_staged(locks: dict) -> int:
    """Enforce stream ownership rules on git staged files (for pre-commit hook)."""
    if os.environ.get("PIKACHU_COORDINATOR_OVERRIDE") == "1":
        print("[OVERRIDE] PIKACHU_COORDINATOR_OVERRIDE=1; bypassing pre-commit lock check.")
        return 0
    cwd = Path.cwd()
    branch = git_cmd(cwd, ["rev-parse", "--abbrev-ref", "HEAD"])
    staged_out = git_cmd(cwd, ["diff", "--cached", "--name-only"])
    staged = [s.strip() for s in staged_out.splitlines() if s.strip() and not s.startswith("ERROR:")]
    if not staged:
        return 0
    stream = BRANCH_STREAM_MAP.get(branch)
    if stream is None:
        print(f"[BLOCKED] Branch '{branch}' has no mapped coordination stream; set PIKACHU_COORDINATOR_OVERRIDE=1 if coordinator.")
        return 2
    blocked = False
    for raw in staged:
        norm = normalize_path(raw)
        if branch in ("feat/backtest-phase4-reconcile", "master") and any(
            matches_pattern(norm, pat) for pat in RECONCILE_EXTRA_GLOBS
        ):
            print(f"[OK     ] {norm} :: coordinator reconciliation/guardrail allowlist")
            continue
        verdict, reason = check_file_for_stream(norm, stream, locks)
        print(f"[{verdict:7s}] {norm} (branch={branch}, stream={stream}) :: {reason}")
        if verdict == "BLOCKED":
            blocked = True
        elif branch == "master" and verdict != "OK":
            print(f"[BLOCKED] {norm} :: direct commit to 'master' rejected; use a feature worktree or PIKACHU_COORDINATOR_OVERRIDE=1.")
            blocked = True
    return 2 if blocked else 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Check C:\\PythonN multi-chat file locks.")
    parser.add_argument("--audit-all", action="store_true", help="Audit all dirty files.")
    parser.add_argument("--check-staged", action="store_true", help="Validate git staged files for pre-commit hook.")
    parser.add_argument("--stream", type=str, help="Stream name to check files against.")
    parser.add_argument("files", nargs="*", help="File paths to verify.")
    args = parser.parse_args()
    try:
        locks = load_locks()
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"ERROR loading locks: {exc}", file=sys.stderr)
        return 1
    if args.audit_all:
        return run_audit_all(locks)
    if args.check_staged:
        return run_check_staged(locks)
    if args.stream:
        return run_stream_check(locks, args.stream, args.files)
    parser.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
