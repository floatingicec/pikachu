# -*- coding: utf-8 -*-
"""Tests for single-instance per-port locking in pikachu_dash.py."""

from __future__ import annotations

import socket
from pathlib import Path

import pytest

import pikachu_dash


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_single_instance_lock_blocks_duplicate_same_port(tmp_path: Path):
    port = _free_port()
    h1 = pikachu_dash._acquire_port_lock(port, lock_dir=tmp_path)
    try:
        with pytest.raises(RuntimeError, match=f"Port {port}"):
            pikachu_dash._acquire_port_lock(port, lock_dir=tmp_path)
    finally:
        pikachu_dash._release_port_lock(h1)


def test_single_instance_lock_allows_distinct_ports(tmp_path: Path):
    p1 = _free_port()
    p2 = _free_port()
    h1 = pikachu_dash._acquire_port_lock(p1, lock_dir=tmp_path)
    h2 = pikachu_dash._acquire_port_lock(p2, lock_dir=tmp_path)
    try:
        assert (tmp_path / f"pikachu_dash_{p1}.lock").exists()
        assert (tmp_path / f"pikachu_dash_{p2}.lock").exists()
    finally:
        pikachu_dash._release_port_lock(h1)
        pikachu_dash._release_port_lock(h2)


def test_single_instance_lock_reacquirable_after_release(tmp_path: Path):
    import os

    port = _free_port()
    lock_path = tmp_path / f"pikachu_dash_{port}.lock"
    h1 = pikachu_dash._acquire_port_lock(port, lock_dir=tmp_path)
    pikachu_dash._release_port_lock(h1)
    lock_path.write_text("99999".ljust(1024), encoding="utf-8")
    h2 = pikachu_dash._acquire_port_lock(port, lock_dir=tmp_path)
    try:
        with open(lock_path, "rb", buffering=0) as fh:
            header = fh.read(1024).decode("utf-8", errors="replace").strip()
        assert header == str(os.getpid())
    finally:
        pikachu_dash._release_port_lock(h2)
