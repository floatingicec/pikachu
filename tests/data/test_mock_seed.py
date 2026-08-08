import numpy as np
import datetime
import pandas as pd

def run_mock(seed):
    days = 500
    np.random.seed(seed)
    gold_base = 2000.0
    real_rate_base = 1.5
    dxy_base = 104.0
    
    gold = np.zeros(days)
    real_rates = np.zeros(days)
    dxy = np.zeros(days)
    
    gold[0] = gold_base
    real_rates[0] = real_rate_base
    dxy[0] = dxy_base
    
    for i in range(1, days):
        rr_change = np.random.normal(0, 0.05)
        dxy_change = np.random.normal(0, 0.3)
        real_rates[i] = real_rates[i-1] + rr_change
        dxy[i] = dxy[i-1] + dxy_change
        
        gold_noise = np.random.normal(0, 15.0)
        gold_change = (-50.0 * rr_change) + (-3.0 * dxy_change) + gold_noise
        gold[i] = gold[i-1] + gold_change
    return gold[-1]

# Let's search some seeds
for s in range(1000):
    val = run_mock(s)
    if abs(val - 1866.44) < 1.0:
        print(f"Seed {s} gives gold price: {val}")
