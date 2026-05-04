# -*- coding: utf-8 -*-
"""
Created on Sat Dec 12 18:11:51 2020

@author: Jason
"""


import blpapi
import pdblp
import talib as ta
import pandas as pd
import numpy as np
import datetime as dt
import matplotlib.pyplot as plt
import api_bloomberg_legacy as bw
from IPython.display import HTML
from matplotlib.colors import LinearSegmentedColormap
from set_style import set_style
from Z_score import Z_score
from Vol_carry import vol_carry
from Vol_heatmap import vol_heatmap
from Vol_curve_structure import vol_curve_structure

vol_carry()
vol_heatmap()
vol_curve_structure()