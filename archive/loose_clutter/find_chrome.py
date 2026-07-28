import subprocess

try:
    output = subprocess.check_output('wmic process where "ProcessId=29352" get CommandLine,ExecutablePath', shell=True).decode(errors='ignore')
    print(output)
except Exception as e:
    print("Error:", e)
