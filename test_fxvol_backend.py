import sys
import pandas as pd
import traceback
import logging

sys.path.insert(0, 'U:/PythonN')
logging.basicConfig(level=logging.ERROR)

from src.risk.vol_analyzer import get_vol_analyzer

def test_fx_vol():
    analyzer = get_vol_analyzer()
    sel_pairs = ["USDCNH", "EURUSD", "USDJPY"]
    lookback = 100

    print("\n--- 1. Vol Monitor ---")
    try:
        df_mon = analyzer.compute_vol_monitor(sel_pairs, lookback)
        print("Success, shape:", df_mon.shape)
    except Exception as e:
        print("Failed:", e)
        traceback.print_exc()

    print("\n--- 2. Curve Structure ---")
    try:
        df_curve = analyzer.compute_curve_structure(sel_pairs, [1, 3, 6], lookback)
        print("Success, shape:", df_curve.shape)
    except Exception as e:
        print("Failed:", e)
        traceback.print_exc()

    print("\n--- 3. Vol Carry ---")
    try:
        df_carry = analyzer.compute_vol_carry(sel_pairs, 3, lookback)
        print("Success, shape:", df_carry.shape)
    except Exception as e:
        print("Failed:", e)
        traceback.print_exc()

    print("\n--- 4. Correlation ---")
    try:
        df_corr, corr_pivot = analyzer.compute_correlation(sel_pairs, lookback)
        print("Success. df_corr shape:", df_corr.shape if df_corr is not None else None)
    except Exception as e:
        print("Failed:", e)
        traceback.print_exc()

    print("\n--- 5. Vanilla Scanner ---")
    try:
        from src.pricing.options_scanner import get_vanilla_options_scanner
        scanner = get_vanilla_options_scanner()
        df_cp = scanner.calculate_scanner_metrics(sel_pairs)
        print("Success. Calls shape:", df_cp.get('CALL', pd.DataFrame()).shape)
    except Exception as e:
        print("Failed:", e)
        traceback.print_exc()

    print("\n--- 6. Macro Carry Model ---")
    try:
        from src.pricing.fx_carry_model import run_all_regressions, results_to_dataframe
        results = run_all_regressions(sel_pairs)
        df_macro = results_to_dataframe(results)
        print("Success. Macro shape:", df_macro.shape if df_macro is not None else None)
    except Exception as e:
        print("Failed:", e)
        traceback.print_exc()

if __name__ == "__main__":
    test_fx_vol()
