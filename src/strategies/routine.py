# -*- coding: utf-8 -*-
"""
Created on Wed Jun 10 23:32:18 2020

@author: carso
"""
import os
import sys
import importlib.util

import src.core.api_gmail
import src.pricing.Vol_curve_structure
import src.pricing.Vol_heatmap

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(SCRIPT_DIR)  # U:\PythonN


def _run_script(script_name: str) -> None:
    """Execute a script file from the project root using importlib."""
    script_path = os.path.join(PROJECT_ROOT, script_name)
    if not os.path.exists(script_path):
        logger.warning(f"[routine] Script not found: {script_path}")
        return
    spec = importlib.util.spec_from_file_location(script_name, script_path)
    if spec and spec.loader:
        module = importlib.util.module_from_spec(spec)
        sys.modules[script_name] = module
        spec.loader.exec_module(module)


_run_script('CBBC_plt1.py')
_run_script('CBBC_sql.py')
_run_script('FX_vol.py')
Vol_curve_structure.vol_curve_structure()
Vol_heatmap.vol_heatmap()
_run_script('Vol_carry.py')
_run_script('c_ws.py')
_run_script('c_core.py')

# Demark Indicators
_run_script('demark_runner.py')

# Dashboard Precomputations & Parquet Cache Dumps
_run_script('../data/precompute_dashboard.py')

#bloomberg read
#exec(open('bbg_data_bdbars_t.py').read())
#exec(open('bbg_data_bdh.py').read())


#create intraplot png
#import intra_plot
#intra_plot.intra_plot(sep_vol_chart=True)

api_gmail.send_gmail(1)



#intra_plot.intra_plot(f_input='csv/EUR.csv',f_output='png/EUR.png',sep_vol_chart=True)
