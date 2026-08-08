
import sys
import subprocess
from pathlib import Path

python_executable = sys.executable
worker_path = Path(__file__).parents[2] / "data" / "windpy_worker.py"
worker_path2 = Path("U:\\PythonN\\src\\data\\windpy_worker.py")
print("worker_path1:", worker_path.resolve())
print("worker_path2:", worker_path2.resolve())
print("exists 1:", worker_path.exists())
print("exists 2:", worker_path2.exists())
