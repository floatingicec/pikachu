import unittest
from src.data.access.circuit_breaker import CircuitBreaker
from src.data.access.types import DataResult, DataStatus

class TestCircuitBreaker(unittest.TestCase):
    def test_circuit_breaker_trips(self):
        breaker = CircuitBreaker(failure_threshold=2, recovery_timeout=1)
        
        # Mock a function that always fails
        @breaker
        def failing_func():
            raise Exception("Service failed")
        
        # First call: failure
        res1 = failing_func()
        self.assertEqual(res1.status, DataStatus.UNAVAILABLE)
        
        # Second call: failure -> trips
        res2 = failing_func()
        self.assertEqual(res2.status, DataStatus.UNAVAILABLE)
        self.assertTrue(breaker.is_open)
        
        # Third call: circuit is open
        res3 = failing_func()
        self.assertEqual(res3.status, DataStatus.UNAVAILABLE)
        self.assertEqual(res3.warnings[0].code, "CIRCUIT_OPEN")

if __name__ == '__main__':
    unittest.main()
