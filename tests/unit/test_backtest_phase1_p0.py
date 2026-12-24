# -*- coding: utf-8 -*-
"""Phase 1 (P0 Stabilization) regression tests for Pikachu backtesting."""
from __future__ import annotations

from datetime import date
import math
import numpy as np
import pandas as pd
import pytest

from src.data.access.types import AccessPolicy, DataStatus


def test_p0_1_strenum_str_and_backtest_policy_fail_closed():
    assert str(AccessPolicy.BACKTEST) == "BACKTEST"
    assert str(DataStatus.VALID) == "VALID"

    from types import SimpleNamespace
    from src.data.access.contracts import DatasetRegistry
    from src.data.access.query import QueryCoordinator
    from src.data.access.requests import HistoryRequest

    class _FailStore:
        def read_history(self, req):
            raise AssertionError("Should never reach live canonical store without snapshot/cutoff")

    class _NoopAlerts:
        def record(self, *a, **kw):
            return None

        def record_issue(self, *a, **kw):
            return None

    qc = QueryCoordinator(
        registry=DatasetRegistry.from_directory("config/data_contracts"),
        providers={},
        canonical_store=_FailStore(),
        raw_store=SimpleNamespace(),
        quality_engine=SimpleNamespace(),
        alerts=_NoopAlerts(),
        calendar=lambda req, contract: (),
    )
    req = HistoryRequest(
        symbols=("EURUSD Curncy",),
        start=date(2026, 1, 1),
        end=date(2026, 2, 1),
        fields=("close_price",),
        policy=AccessPolicy.BACKTEST,
        snapshot_id=None,
        knowledge_cutoff=None,
    )
    res = qc.history(req)
    assert res.status == DataStatus.UNAVAILABLE
    assert any(w.code == "BACKTEST_SNAPSHOT_REQUIRED" for w in res.warnings)
