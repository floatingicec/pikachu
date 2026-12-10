"""Thread-safe circuit breaker decorator returning structured UNAVAILABLE DataResults."""

from functools import wraps
import logging
import threading
import time
from typing import Any, Callable

from src.data.access.types import DataResult, DataStatus, DataWarning

logger = logging.getLogger(__name__)


class CircuitBreaker:
    """Protect a callable against repeated failures using a thread-safe failure counter."""

    def __init__(self, failure_threshold: int = 3, recovery_timeout: int = 60, name: str = "default"):
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self.name = name
        self.failure_count = 0
        self.last_failure_time = 0.0
        self.is_open = False
        self._lock = threading.Lock()

    def reset(self) -> None:
        """Reset breaker state back to closed."""
        with self._lock:
            self.failure_count = 0
            self.last_failure_time = 0.0
            self.is_open = False

    def execute(self, func: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        """Execute ``func(*args, **kwargs)`` guarded by this circuit breaker."""
        now = time.time()
        with self._lock:
            if self.is_open:
                if now - self.last_failure_time > self.recovery_timeout:
                    self.is_open = False
                    self.failure_count = 0
                else:
                    return DataResult(
                        status=DataStatus.UNAVAILABLE,
                        data=None,
                        warnings=(
                            DataWarning(
                                code="CIRCUIT_OPEN",
                                message=f"Circuit breaker open ({self.name}): service unavailable",
                                severity="critical",
                            ),
                        ),
                    )

        try:
            result = func(*args, **kwargs)
            with self._lock:
                self.failure_count = 0
                self.is_open = False
            return result
        except Exception as e:
            with self._lock:
                self.failure_count += 1
                self.last_failure_time = time.time()
                if self.failure_count >= self.failure_threshold:
                    self.is_open = True
                    logger.error(
                        "Circuit breaker tripped for %s (%s) after %d failures.",
                        getattr(func, "__name__", repr(func)),
                        self.name,
                        self.failure_count,
                    )
            return DataResult(
                status=DataStatus.UNAVAILABLE,
                data=None,
                warnings=(
                    DataWarning(
                        code="SERVICE_FAILURE",
                        message=str(e),
                        severity="critical",
                    ),
                ),
            )

    def __call__(self, func: Callable) -> Callable:
        @wraps(func)
        def wrapper(*args, **kwargs) -> Any:
            return self.execute(func, *args, **kwargs)

        return wrapper


def circuit_breaker(failure_threshold: int = 3, recovery_timeout: int = 60, name: str = "default"):
    return CircuitBreaker(
        failure_threshold=failure_threshold,
        recovery_timeout=recovery_timeout,
        name=name,
    )
