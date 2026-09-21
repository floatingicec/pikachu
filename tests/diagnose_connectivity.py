import socket
import os

print(f"Checking environment: {os.environ.get('CONDA_PREFIX', 'unknown')}")

endpoints = {
    "Bloomberg": ('127.0.0.1', 8194),
    "Wind": ('127.0.0.1', 18059)
}

for name, addr in endpoints.items():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(1.0)
        res = s.connect_ex(addr)
        s.close()
        status = 'ONLINE' if res == 0 else 'OFFLINE'
        print(f"{name} at {addr}: {status}")
    except Exception as e:
        print(f"{name} at {addr}: ERROR - {e}")