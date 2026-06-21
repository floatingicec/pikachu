# -*- coding: utf-8 -*-
"""
Pikachu Dashboard Wrapper - Canonical Root Entry Point
Redirects execution to the canonical source dashboard in src/dashboard/pikachu.py

Usage:
    streamlit run pikachu.py
"""

import os
import sys

# Resolve absolute paths to ensure imports function properly
ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

# Change working directory to ensure relative paths resolve to the root
os.chdir(ROOT_DIR)

# Import and run the canonical dashboard main function
from src.dashboard.pikachu import main

if __name__ == "__main__":
    main()
