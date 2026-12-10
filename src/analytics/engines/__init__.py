"""
Engine Registry — Central discovery point for all dashboard engines.
"""
from .base_ql_engine import BaseQuantLibEngine, EngineNotReadyError

# Lazy imports to avoid pulling QuantLib at module load
_ENGINE_CLASSES = {
    'option_pricing': 'src.analytics.engines.option_pricing_engine.OptionPricingEngine',
    'bond_pricing': 'src.analytics.engines.bond_pricing_engine.BondPricingEngine',
    'rates_curve': 'src.analytics.engines.rates_curve_engine.RatesCurveEngine',
    'fx_points': 'src.analytics.engines.fx_points_engine.FXPointsEngine',
    'relative_value': 'src.analytics.engines.relative_value_engine.RelativeValueEngine',
}


def get_engine(name: str):
    """Factory: returns a fresh engine instance by name."""
    fqn = _ENGINE_CLASSES.get(name)
    if fqn is None:
        raise KeyError(f"Unknown engine: {name}. Available: {list(_ENGINE_CLASSES.keys())}")
    module_path, cls_name = fqn.rsplit('.', 1)
    import importlib
    mod = importlib.import_module(module_path)
    cls = getattr(mod, cls_name)
    return cls()


def list_engines() -> list:
    """Return a list of registered engine names."""
    return list(_ENGINE_CLASSES.keys())


def register_engine(name: str, fqn: str):
    """Register a new engine class by fully-qualified name.
    
    Args:
        name: Short name for the engine (e.g. 'ta')
        fqn: Fully qualified class path (e.g. 'src.analytics.engines.ta_engine.TechnicalAnalysisEngine')
    """
    _ENGINE_CLASSES[name] = fqn
