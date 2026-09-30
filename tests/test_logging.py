import pytest
import uuid
import sys
import io
from src.core.logging_setup import setup_logging, trace_id_var, get_logger

@pytest.fixture
def log_sink():
    sink = io.StringIO()
    setup_logging(sink=sink)
    return sink

def test_logging_contains_trace_id(log_sink):
    trace_id = str(uuid.uuid4())
    trace_id_var.set(trace_id)
    
    logger_inst = get_logger()
    logger_inst.info("Test engine execution")
    
    output = log_sink.getvalue()
    assert trace_id in output
    assert "Test engine execution" in output
