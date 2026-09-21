import sys
from pathlib import Path
import importlib
import pytest

root_dir = str(Path(__file__).resolve().parents[2])
if root_dir not in sys.path:
    sys.path.insert(0, root_dir)

MODULES = [
    "src.dashboard.pikachu",
    "src.dashboard.quantlib_tab",
    "src.dashboard.engines.data_analysis_engine",
    "src.dashboard.engines.roll_monitor_engine",
    "src.data.analytics",
    "src.pricing.models",
    "src.strategies.signal_engine",
    "src.data.s_data_analysis",
    "src.pricing.mc_options_pricer"
]

@pytest.mark.parametrize("mod", MODULES)
def test_module_import(mod):
    importlib.import_module(mod)