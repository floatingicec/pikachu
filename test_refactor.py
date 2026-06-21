import sys
import logging

logging.basicConfig(level=logging.INFO, format='%(levelname)s: %(message)s')
logger = logging.getLogger("test")

def test_imports():
    logger.info("Testing Bloomberg API (blpapi, xbbg)...")
    try:
        import blpapi
        from xbbg import blp
        logger.info("✅ Bloomberg API successfully imported.")
    except Exception as e:
        logger.error(f"❌ Bloomberg API import failed: {e}")

    logger.info("Testing Wind API (WindPy)...")
    try:
        from WindPy import w
        # Just check import to avoid hanging if Wind isn't logged in
        logger.info("✅ Wind API successfully imported.")
    except Exception as e:
        logger.error(f"❌ Wind API import failed: {e}")

def test_signal_engine():
    logger.info("Testing Signal Engine Refactoring...")
    try:
        from src.strategies.signal_engine import SignalEngine
        
        engine = SignalEngine(min_confidence=0.5)
        logger.info(f"✅ Loaded {len(engine.strategies)} strategies dynamically from the registry.")
        
        # Test on a single highly-liquid asset to check BBG data flow
        test_universe = {"Test FX": ["EURUSD"]}
        
        logger.info("Running strategies on EURUSD...")
        signals = engine.run_all_strategies(universes=test_universe)
        
        logger.info(f"✅ Generated {len(signals)} signals.")
        df = engine.get_signals_df(signals)
        if not df.empty:
            logger.info("\n" + df[['strategy', 'direction', 'confidence', 'entry_price']].to_string())
            
        logger.info("✅ Signal Engine test passed!")
        
    except Exception as e:
        logger.error(f"❌ Signal Engine test failed: {e}", exc_info=True)

if __name__ == "__main__":
    test_imports()
    test_signal_engine()
