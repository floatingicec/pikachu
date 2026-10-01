import os
from pathlib import Path


def test_import_core_analytics_engines():
    from src.analytics.engines.trade_idea_funnel_engine import TradeIdeaFunnelEngine
    from src.analytics.engines.bond_pricing_engine import BondPricingEngine
    from src.analytics.engines.cfets_engine import CFETSEngine
    from src.analytics.engines.relative_value_engine import RelativeValueEngine
    from src.analytics.curves.curve_cache_manager import load_registry
    from src.analytics.dao_views import close_history

    assert TradeIdeaFunnelEngine is not None
    assert BondPricingEngine is not None
    assert CFETSEngine is not None
    assert RelativeValueEngine is not None
    assert callable(load_registry)
    assert callable(close_history)


def test_import_curves_and_analytics_helpers():
    from src.analytics.curves.curve_hub_commodity_adapter import CommodityCurveHubAdapter
    from src.analytics.curves.curve_hub_fx_forwards_adapter import FxForwardsCurveHubAdapter
    from src.analytics.curves.curve_hub_rates_adapter import RatesCurveHubAdapter
    from src.analytics.curves.curve_hub_models import HubRecord, HubSnapshot
    from src.analytics.fxvol_correlation import compute_corr_matrix
    from src.analytics.macro_configs import MacroConfigs

    assert CommodityCurveHubAdapter is not None
    assert FxForwardsCurveHubAdapter is not None
    assert RatesCurveHubAdapter is not None
    assert HubRecord is not None
    assert HubSnapshot is not None
    assert callable(compute_corr_matrix)
    assert MacroConfigs is not None


def test_zero_src_dashboard_imports_in_analytics():
    analytics_dir = Path(__file__).resolve().parents[2] / "src" / "analytics"
    violations = []
    for py_file in analytics_dir.rglob("*.py"):
        content = py_file.read_text(encoding="utf-8", errors="ignore")
        for line_no, line in enumerate(content.splitlines(), start=1):
            if "src.dashboard" in line:
                violations.append(f"{py_file.name}:{line_no}: {line.strip()}")

    assert not violations, f"Found references to src.dashboard in src/analytics:\n" + "\n".join(violations)


def test_zero_streamlit_imports_in_analytics():
    import ast
    analytics_dir = Path(__file__).resolve().parents[2] / "src" / "analytics"
    violations = []
    for py_file in analytics_dir.rglob("*.py"):
        content = py_file.read_text(encoding="utf-8", errors="ignore")
        try:
            tree = ast.parse(content, filename=str(py_file))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        if "streamlit" in alias.name:
                            violations.append(f"{py_file.name}:{node.lineno}: import {alias.name}")
                elif isinstance(node, ast.ImportFrom):
                    if node.module and "streamlit" in node.module:
                        violations.append(f"{py_file.name}:{node.lineno}: from {node.module} import ...")
        except SyntaxError:
            pass

    assert not violations, f"Found streamlit imports in src/analytics:\n" + "\n".join(violations)
