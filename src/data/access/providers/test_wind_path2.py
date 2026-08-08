
import sys
import subprocess
from pathlib import Path

python_executable = sys.executable
worker_path = Path(__file__).parents[2] / "windpy_worker.py"
print("worker_path:", worker_path.resolve())
print("exists:", worker_path.exists())

try:
    process = subprocess.Popen([python_executable, "-u", str(worker_path), "wsd", "SPX Index", "2023-01-01", "2023-01-05", "close"], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    stdout, stderr = process.communicate()
    print("Return code:", process.returncode)
    if stderr: print("Stderr:", stderr.decode('utf-8'))
except Exception as e:
    print("Exception:", str(e))
