from __future__ import annotations

import inspect

import numpy as np
import pytest

from src.pricing import mc_forecast


def test_mc_forecast_has_no_sql_engine_dependency():
    source = inspect.getsource(mc_forecast)

    assert "sqlalchemy" not in source
    assert "create_engine" not in source


def test_bootstrap_rejects_missing_returns_instead_of_fabricating_history():
    with pytest.raises(ValueError, match="historical returns"):
        mc_forecast.run_bootstrap_simulation(
            S0=100.0,
            returns=np.array([], dtype=float),
            T_days=21,
        )
