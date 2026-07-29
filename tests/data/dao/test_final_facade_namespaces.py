"""Tests that the unified DAO exposes all required namespaces: market, admin, reference, datasets, trading."""

from __future__ import annotations

from src.data import dao


def test_final_facade_exposes_every_approved_namespace():
    assert hasattr(dao, "market")
    assert hasattr(dao, "admin")
    assert hasattr(dao, "reference")
    assert hasattr(dao, "datasets")
    assert hasattr(dao, "trading")
    assert hasattr(dao.datasets, "publish_bfix_snapshot")


def test_admin_browse_never_exposes_engine():
    assert not hasattr(dao.admin, "_engine")
    assert not hasattr(dao, "_engine")
