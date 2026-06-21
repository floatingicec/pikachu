import json
import os

file_path = "json/universes.json"
with open(file_path, "r") as f:
    data = json.load(f)

# Append to existing categories
data["Cross-Asset Volatility"].extend([
    "EURUSDV1M Curncy", 
    "EURUSD25R1M Curncy"  # The corrected Risk Reversal ticker
])
data["Global Credit"].extend([
    "IBOXUMAE Index", 
    "IBOXHYAE Index"
])
data["Global Sovereign Rates"].extend([
    "ESTRON Index", 
    "SONIO/N Index", 
    "MUTKCALM Index"
])

# Create new categories for the remaining indicators
data["Economic Surprise Indices"] = [
    "CESIUSD Index",
    "CESIEUR Index",
    "CESICNY Index"
]

data["Cryptocurrency"] = [
    "XBT Curncy",
    "XET Curncy",
    "BTCUSD Curncy"
]

# Deduplicate items across all lists just in case
for k in data:
    data[k] = list(dict.fromkeys(data[k]))

with open(file_path, "w") as f:
    json.dump(data, f, indent=2)

print("Successfully updated universes.json with the missing 13 tickers.")