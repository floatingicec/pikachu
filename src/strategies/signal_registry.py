import importlib
import pkgutil
import inspect
import logging
from typing import List, Type

import src.strategies.implementations as implementations
from src.strategies.signal_base import BaseStrategy

logger = logging.getLogger(__name__)

def get_all_strategies() -> List[BaseStrategy]:
    """
    Dynamically load all strategy classes from the implementations folder.
    """
    strategies = []
    
    # Iterate through all modules in the implementations package
    for _, module_name, is_pkg in pkgutil.iter_modules(implementations.__path__, implementations.__name__ + '.'):
        if not is_pkg:
            try:
                module = importlib.import_module(module_name)
                # Find classes in the module that inherit from BaseStrategy
                for name, obj in inspect.getmembers(module, inspect.isclass):
                    # Check if it inherits from BaseStrategy, is not BaseStrategy itself, and has a generate method
                    if issubclass(obj, BaseStrategy) and obj is not BaseStrategy and obj.__module__ == module.__name__:
                        strategies.append(obj())
            except Exception as e:
                logger.error(f"Failed to load strategy module {module_name}: {e}")
                
    return strategies
