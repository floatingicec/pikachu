import logging
import sys

logger = logging.getLogger(__name__)

# Core dependency indicators
AKSHARE_AVAILABLE = False
QUANTLIB_AVAILABLE = False
QLIB_AVAILABLE = False

# Try importing dependencies and log failure
try:
    import akshare
    AKSHARE_AVAILABLE = True
except ImportError:
    logger.warning("AkShare is not installed.")

try:
    import QuantLib
    QUANTLIB_AVAILABLE = True
except ImportError:
    logger.warning("QuantLib is not installed.")

try:
    import qlib
    QLIB_AVAILABLE = True
except ImportError:
    logger.warning("Qlib is not installed.")

def ensure_dependencies(required_deps: list[str]):
    """
    Check if requested dependencies are available. 
    Fails the application if a core dependency is missing.
    """
    missing = []
    if "akshare" in required_deps and not AKSHARE_AVAILABLE:
        missing.append("akshare")
    if "quantlib" in required_deps and not QUANTLIB_AVAILABLE:
        missing.append("QuantLib")
    if "qlib" in required_deps and not QLIB_AVAILABLE:
        missing.append("qlib")
    
    if missing:
        msg = f"Missing core dependencies: {', '.join(missing)}. Please install them."
        logger.error(msg)
        sys.exit(1)
