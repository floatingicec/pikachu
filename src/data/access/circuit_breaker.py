from functools import wraps
import time
import logging
from typing import Callable, Any
from src.data.access.types import DataResult, DataStatus, DataWarning

logger = logging.getLogger(__name__)

class CircuitBreaker:
    def __init__(self, failure_threshold: int = 3, recovery_timeout: int = 60):
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self.failure_count = 0
        self.last_failure_time = 0
        self.is_open = False

    def __call__(self, func: Callable) -> Callable:
        @wraps(func)
        def wrapper(*args, **kwargs) -> Any:
            if self.is_open:
                if time.time() - self.last_failure_time > self.recovery_timeout:
                    self.is_open = False
                    self.failure_count = 0
                else:
                    return DataResult(
                        status=DataStatus.UNAVAILABLE, 
                        data=None, 
                        warnings=(DataWarning(code="CIRCUIT_OPEN", message="Circuit breaker open: service unavailable", severity="critical"),)
                    )

            try:
                result = func(*args, **kwargs)
                self.failure_count = 0
                return result
            except Exception as e:
                self.failure_count += 1
                self.last_failure_time = time.time()
                if self.failure_count >= self.failure_threshold:
                    self.is_open = True
                    logger.error(f"Circuit breaker tripped for {func.__name__} after {self.failure_count} failures.")
                return DataResult(
                    status=DataStatus.UNAVAILABLE, 
                    data=None, 
                    warnings=(DataWarning(code="SERVICE_FAILURE", message=str(e), severity="critical"),)
                )
        return wrapper


def circuit_breaker(failure_threshold: int = 3, recovery_timeout: int = 60):
    return CircuitBreaker(failure_threshold=failure_threshold, recovery_timeout=recovery_timeout)
