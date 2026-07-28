import json
import os

file_path = "json/universes.json"
with open(file_path, "r") as f:
    data = json.load(f)

# Append the iTraxx ticker to Global Credit
if "Global Credit" in data:
    if "ITRX XOVER CDSI GEN 5Y Corp" not in data["Global Credit"]:
        data["Global Credit"].append("ITRX XOVER CDSI GEN 5Y Corp")
else:
    data["Global Credit"] = ["ITRX XOVER CDSI GEN 5Y Corp"]

with open(file_path, "w") as f:
    json.dump(data, f, indent=2)

print("Successfully added ITRX XOVER CDSI GEN 5Y Corp to universes.json")