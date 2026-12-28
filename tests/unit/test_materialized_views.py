"""Fast offline unit tests for Pillar B Materialized Analytics Store."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import create_engine

from src.data.access.materialized_views import (
    MaterializedViewStore,
    VIEW_CB_POLICY,
    df_to_payload,
    hydrate_cb_policy_monitor,
    pack_cb_policy_monitor,
    payload_to_df,
    sanitize_json_value,
)
from src.risk.cb_policy_monitor import CBPolicyMonitor

UTC = timezone.utc


def test_sanitize_json_value_canonicalizes_nan_inf_and_neg_zero():
    raw = {
        "neg_zero": -0.0,
        "nan": float("nan"),
        "inf": float("inf"),
        "np_val": np.float64(3.25),
        "dt": date(2026, 12, 28),
        "nested": [-0.0, np.int64(7)],
    }
    clean = sanitize_json_value(raw)
    assert clean["neg_zero"] == 0.0 and not np.signbit(clean["neg_zero"])
    assert clean["nan"] is None and clean["inf"] is None
    assert clean["np_val"] == pytest.approx(3.25)
    assert clean["dt"] == "2026-12-28"
    assert clean["nested"] == [0.0, 7]
    encoded = json.dumps(clean, allow_nan=False)
    assert "-0.0" not in encoded


def test_df_payload_roundtrip_preserves_datetime_index():
    idx = pd.to_datetime(["2026-12-22", "2026-12-23"])
    df = pd.DataFrame({"USD SOFR": [4.18, np.nan], "GBP SONIA": [3.99, -0.0]}, index=idx)
    df.index.name = "trade_date"
    payload = df_to_payload(df)
    json.dumps(payload, allow_nan=False)
    out = payload_to_df(payload)
    assert isinstance(out.index, pd.DatetimeIndex)
    assert out.index.name == "trade_date"
    assert list(out.columns) == ["USD SOFR", "GBP SONIA"]
    assert float(out.iloc[0, 0]) == pytest.approx(4.18)
    assert pd.isna(out.iloc[1, 0])
    assert float(out.iloc[1, 1]) == 0.0 and not np.signbit(float(out.iloc[1, 1]))


def test_materialized_view_store_ttl_schema_version_and_kill_switch(tmp_path: Path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path / 'mat_views.sqlite'}")
    now_box = [datetime(2026, 12, 28, 10, 0, tzinfo=UTC)]
    store = MaterializedViewStore(eng, clock=lambda: now_box[0])

    store.save_view("test.view", {"x": 1.5, "neg": -0.0}, as_of_date=date(2026, 12, 28), ttl_seconds=3600)
    hit = store.load_latest_view("test.view")
    assert hit is not None and hit.payload == {"x": 1.5, "neg": 0.0}

    # Schema version mismatch -> cache miss
    assert store.load_latest_view("test.view", schema_version=2) is None

    # Expired TTL -> cache miss
    now_box[0] += timedelta(seconds=3601)
    assert store.load_latest_view("test.view") is None

    # Kill switch -> always returns None
    now_box[0] -= timedelta(seconds=3000)
    assert store.load_latest_view("test.view") is not None
    monkeypatch.setenv("PIKACHU_MATERIALIZED_VIEWS_ENABLED", "0")
    assert store.load_latest_view("test.view") is None


def test_cb_policy_monitor_pack_and_hydrate_parity(tmp_path: Path):
    eng = create_engine(f"sqlite:///{tmp_path / 'cb_view.sqlite'}")
    store = MaterializedViewStore(eng)

    mon = CBPolicyMonitor()
    mon._cache = {
        "fed_snapshot": {"current_rate": 4.14, "current_range": "4.00% - 4.25%", "data_status": "VALID"},
        "global_cb_snapshots": pd.DataFrame([{"central_bank": "RBA", "currency": "AUD", "ois_1y": 4.734}]),
        "global_ois_curves": {"RBA": {"currency": "AUD", "curve_label": "AONIA OIS", "tenors": {"3M": 4.875, "1Y": 4.734}}},
        "policy_market_rates": pd.DataFrame({"USD SOFR": [4.18]}, index=pd.to_datetime(["2026-12-24"])),
        "fomc_path": pd.DataFrame([{"meeting_date": "2027-01-27", "implied_post_rate": 4.35}]),
        "ff_curve": {"FF1 Comdty": 95.86},
        "ff_curve_snapshots": {"NOW": {"as_of_date": "2026-12-24", "ff_curve": {"FF1 Comdty": 95.86}}},
        "ois_curve": pd.DataFrame({"1Y": [4.74]}, index=pd.to_datetime(["2026-12-24"])),
        "govt_yields": pd.DataFrame({"USD_2Y": [4.81]}, index=pd.to_datetime(["2026-12-24"])),
        "breakeven": pd.DataFrame({"10Y": [2.35]}, index=pd.to_datetime(["2026-12-24"])),
        "real_yields": pd.DataFrame({"10Y": [2.15]}, index=pd.to_datetime(["2026-12-24"])),
        "yield_comparison": pd.DataFrame([{"ccy": "USD", "yield_2Y_pct": 4.81, "code": "FOMC"}]),
        "divergence": pd.DataFrame({"divergence_2Y": [1.12]}, index=pd.to_datetime(["2026-12-24"])),
    }

    store.save_view(VIEW_CB_POLICY, pack_cb_policy_monitor(mon), ttl_seconds=3600)
    loaded = store.load_latest_view(VIEW_CB_POLICY)
    assert loaded is not None
    hydrated = hydrate_cb_policy_monitor(loaded.payload)
    assert hydrated.get_fed_snapshot()["current_rate"] == pytest.approx(4.14)
    assert float(hydrated.get_global_cb_snapshots().iloc[0]["ois_1y"]) == pytest.approx(4.734)
    assert hydrated.get_global_ois_curves()["RBA"]["curve_label"] == "AONIA OIS"
    assert isinstance(hydrated.get_policy_market_rates().index, pd.DatetimeIndex)
