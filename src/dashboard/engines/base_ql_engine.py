from abc import ABC, abstractmethod
from typing import Any, List, Dict
import logging

logger = logging.getLogger(__name__)

class EngineNotReadyError(Exception):
    """Exception raised when an engine is asked to compute without sufficient data."""
    def __init__(self, missing_fields: List[str]):
        self.missing_fields = missing_fields
        super().__init__(f"Engine missing required data fields: {missing_fields}")

class BaseQuantLibEngine(ABC):
    """
    Base class for all QuantLib-powered pricing engines.
    Enforces a stateful data collection and validation lifecycle.
    """
    def __init__(self):
        self._data: Dict[str, Any] = {}
    
    @property
    @abstractmethod
    def required_fields(self) -> List[str]:
        """Subclasses must define a list of strictly required data keys."""
        pass
        
    def add_data(self, key: str, value: Any):
        """Feed data into the engine."""
        self._data[key] = value
        
    def add_data_dict(self, data_dict: Dict[str, Any]):
        """Feed multiple data points at once."""
        self._data.update(data_dict)
        
    def get_data(self, key: str, default: Any = None) -> Any:
        """Retrieve data from the engine."""
        return self._data.get(key, default)
        
    def get_missing_data(self) -> List[str]:
        """Returns a list of required fields that have not been provided yet."""
        return [f for f in self.required_fields if f not in self._data or self._data[f] is None]
        
    def is_ready(self) -> bool:
        """Returns True if all required data has been provided."""
        return len(self.get_missing_data()) == 0
        
    def _validate_ready(self):
        """Raises EngineNotReadyError if missing data."""
        missing = self.get_missing_data()
        if missing:
            raise EngineNotReadyError(missing)
            
    @abstractmethod
    def price(self) -> dict:
        """
        The main computation method. 
        Subclasses MUST call self._validate_ready() as their first instruction.
        """
        pass
