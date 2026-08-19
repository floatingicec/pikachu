@echo off
cd /d "\\192.168.8.113\Prive\PythonN"
"C:\Users\carso\anaconda3\envs\antig\python.exe" "\\192.168.8.113\Prive\PythonN\src\data\ingestion\citi_velocity_ingest.py" --period 1M >> "\\192.168.8.113\Prive\PythonN\outputs\logs\citi_ingest.log" 2>&1
