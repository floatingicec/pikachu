"""Windows Service & Process Manager MCP Server.

Allows checking process status, starting executables, and monitoring ports.
"""
import os
import socket
import subprocess
import logging
from mcp.server import FastMCP

# Setup logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
logger = logging.getLogger("process_mcp")

mcp = FastMCP("Process Manager")

@mcp.tool()
def check_process(name: str) -> str:
    """Check if a process is running on Windows by its executable name (e.g., 'bbcomm.exe')."""
    try:
        # Run tasklist to search for process
        res = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {name}"], capture_output=True, text=True, check=True)
        if name.lower() in res.stdout.lower():
            return f"Process '{name}' is RUNNING."
        else:
            return f"Process '{name}' is NOT running."
    except Exception as e:
        logger.error("Error checking process %s: %s", name, e)
        return f"Error checking process: {e}"

@mcp.tool()
def start_process(path: str, cwd: str = "") -> str:
    """Start an executable on Windows by its absolute path. Optionally specify cwd."""
    try:
        # Clean path quotes
        path = path.strip('"\'')
        if not os.path.exists(path):
            return f"Error: Executable path does not exist: {path}"
        
        # Start the process in background detached console
        kwargs = {}
        if cwd and os.path.exists(cwd):
            kwargs["cwd"] = cwd
            
        subprocess.Popen(
            [path],
            creationflags=subprocess.CREATE_NEW_CONSOLE | subprocess.DETACHED_PROCESS,
            **kwargs
        )
        return f"Successfully initiated process '{path}'."
    except Exception as e:
        logger.error("Failed to start process %s: %s", path, e)
        return f"Failed to start process: {e}"

@mcp.tool()
def check_port_listening(port: int) -> str:
    """Check if a specific TCP port is listening on localhost (e.g., 8194 for Bloomberg, 8523 for Streamlit)."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(1.0)
    try:
        result = sock.connect_ex(('127.0.0.1', port))
        if result == 0:
            return f"Port {port} is LISTENING."
        else:
            return f"Port {port} is NOT listening."
    except Exception as e:
        logger.error("Error checking port %d: %s", port, e)
        return f"Error checking port: {e}"
    finally:
        sock.close()

if __name__ == "__main__":
    logger.info("Starting Process Manager MCP Server...")
    mcp.run()
