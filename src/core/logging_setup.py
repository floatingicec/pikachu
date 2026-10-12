import logging
from loguru import logger
import sys
from pathlib import Path

# Path for centralized logs
LOG_FILE = Path("outputs/system_audit.log")
LOG_FILE.parent.mkdir(exist_ok=True, parents=True)

# Configure Loguru
logger.remove()
logger.add(sys.stderr, level="DEBUG")
logger.add(LOG_FILE, level="DEBUG", rotation="10 MB")

# Interceptor for standard logging
class InterceptHandler(logging.Handler):
    def emit(self, record):
        try:
            level = logger.level(record.levelname).name
        except ValueError:
            level = record.levelno
        frame, depth = logging.currentframe(), 2
        while frame.f_code.co_filename == logging.__file__:
            frame = frame.f_back
            depth += 1
        logger.opt(depth=depth, exception=record.exc_info).log(level, record.getMessage())

logging.basicConfig(handlers=[InterceptHandler()], level=0, force=True)

# Route Python warnings (warnings.warn()) through the logging system so they
# are captured by the InterceptHandler → loguru pipeline.
logging.captureWarnings(True)

def get_recent_logs(n=50):
    if not LOG_FILE.exists():
        return "No logs yet."
    with open(LOG_FILE, "r") as f:
        return "".join(f.readlines()[-n:])