import logging
import os
from loguru import logger
import sys
from pathlib import Path

# Path for centralized logs
LOG_FILE = Path("outputs/system_audit.log")
LOG_FILE.parent.mkdir(exist_ok=True, parents=True)

STDERR_LOG_LEVEL = (os.environ.get("PIKACHU_STDERR_LOG_LEVEL", "INFO") or "INFO").strip().upper()
FILE_LOG_LEVEL = (os.environ.get("PIKACHU_LOG_LEVEL", "INFO") or "INFO").strip().upper()

NOISY_THIRD_PARTY_LOGGERS = (
    "matplotlib",
    "matplotlib.font_manager",
    "asyncio",
    "urllib3",
    "PIL",
    "httpcore",
    "httpx",
)

# Configure Loguru
logger.remove()
logger.add(sys.stderr, level=STDERR_LOG_LEVEL)
logger.add(LOG_FILE, level=FILE_LOG_LEVEL, rotation="10 MB")


# Interceptor for standard logging
class InterceptHandler(logging.Handler):
    def emit(self, record):
        try:
            level = logger.level(record.levelname).name
        except ValueError:
            level = record.levelno
        frame, depth = logging.currentframe(), 2
        while frame and frame.f_code.co_filename == logging.__file__:
            frame = frame.f_back
            depth += 1
        logger.opt(depth=depth, exception=record.exc_info).log(level, record.getMessage())


def configure_third_party_loggers(level: int = logging.WARNING) -> None:
    """Cap verbose third-party loggers so DEBUG/INFO chatter does not flood error logs."""
    for name in NOISY_THIRD_PARTY_LOGGERS:
        logging.getLogger(name).setLevel(level)


_root_level = logging.DEBUG if "DEBUG" in {STDERR_LOG_LEVEL, FILE_LOG_LEVEL} else logging.INFO
logging.basicConfig(handlers=[InterceptHandler()], level=_root_level, force=True)
configure_third_party_loggers(logging.WARNING)

# Route Python warnings (warnings.warn()) through the logging system so they
# are captured by the InterceptHandler → loguru pipeline.
logging.captureWarnings(True)


# Route Python warnings (warnings.warn()) through the logging system so they
# are captured by the InterceptHandler → loguru pipeline.
logging.captureWarnings(True)

def get_recent_logs(n=50):
    if not LOG_FILE.exists():
        return "No logs yet."
    with open(LOG_FILE, "r", encoding="utf-8", errors="replace") as f:
        return "".join(f.readlines()[-n:])